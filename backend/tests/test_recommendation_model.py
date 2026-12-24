"""Offline recommendation reranking and read-only API regression checks."""

import copy
import json
from dataclasses import replace
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient

from app.assistant import recommend_items
from app.config import load_settings
from app.db import connect
from app.extraction.client import create_configured_client
from app.extraction.errors import ExtractionTimeoutError, ExtractionUnavailableError
from app.fixtures import seed
from app.main import create_app
from app.recommendation_model import rerank, set_recommend_model_client

CONTEXT = {"now": "2026-12-01T00:00:00+08:00", "preferences": {}, "schedule_entries": []}
REQUEST = {"query": "合成", "max_results": 2}
ITEMS = [{
    "id": f"item-{index}", "title": f"合成讲座{index}", "lifecycle_status": "active",
    "start_at": "2026-12-02T19:00:00+08:00", "end_at": "2026-12-02T20:00:00+08:00",
    "review_status": "needs_review", "review_reasons": ["待核对"],
    "match_info": {"eligibility_status": "unknown"}, "source_ids": [f"source-{index}"],
    "evidence": [{"source_id": f"source-{index}", "field": "title", "quote": f"合成讲座{index}"}],
} for index in range(2)]
SOURCES = [{"source_id": f"source-{index}", "subject": f"合成讲座{index}", "body_text": "合成正文"} for index in range(2)]


@pytest.fixture(autouse=True)
def isolated_model(monkeypatch):
    set_recommend_model_client(None)
    for key in ("CAMPUS_RADAR_LLM_BASE_URL", "CAMPUS_RADAR_LLM_MODEL", "CAMPUS_RADAR_LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    yield
    set_recommend_model_client(None)


def response_for_prompt(prompt):
    data = json.loads(prompt.split("\n", 1)[1])
    return {"suggestions": [{
        "item_id": candidate["item_id"], "reason": candidate["citations"][0]["quote"],
        "citations": candidate["citations"],
    } for candidate in reversed(data["candidates"])]}


def rule_baseline(items=None, request=None):
    return recommend_items(request or REQUEST, ITEMS if items is None else items, CONTEXT)


def test_model_can_only_reorder_complete_rule_result_and_preserves_constraints():
    baseline = rule_baseline()
    before = copy.deepcopy((baseline, ITEMS, SOURCES))
    prompts = []

    def model(prompt):
        prompts.append(prompt)
        return response_for_prompt(prompt)

    set_recommend_model_client(model)
    result = rerank(REQUEST, baseline, ITEMS, SOURCES)
    assert result["ranking"]["status"] == "model"
    assert [row["item_id"] for row in result["suggestions"]] == ["item-1", "item-0"]
    for row in result["suggestions"]:
        original = next(entry for entry in baseline["suggestions"] if entry["item_id"] == row["item_id"])
        for field in ("proposed_start_at", "proposed_end_at", "review_reasons"):
            assert row[field] == original[field]
        assert row["reason"] == row["citations"][0]["quote"]
    assert (baseline, ITEMS, SOURCES) == before
    assert len(prompts) == 1
    assert not any("未调用模型" in warning for warning in result["warnings"])


def test_cancelled_ended_unknown_and_out_of_window_items_never_reach_model():
    items = ITEMS + [
        {**ITEMS[0], "id": "cancelled", "lifecycle_status": "cancelled"},
        {**ITEMS[0], "id": "ended", "lifecycle_status": "ended"},
        {**ITEMS[0], "id": "unknown", "start_at": None, "end_at": None},
        {**ITEMS[0], "id": "late", "start_at": "2027-01-01T19:00:00+08:00", "end_at": None},
    ]
    request = {**REQUEST, "max_results": 1, "window_start": "2026-12-02T00:00:00+08:00", "window_end": "2026-12-03T00:00:00+08:00"}
    baseline = rule_baseline(items, request)

    def model(prompt):
        assert [row["item_id"] for row in json.loads(prompt.split("\n", 1)[1])["candidates"]] == ["item-0"]
        return response_for_prompt(prompt)

    set_recommend_model_client(model)
    result = rerank(request, baseline, items, SOURCES)
    assert result["ranking"]["status"] == "model"
    assert len(result["suggestions"]) == 1


def test_model_keeps_time_conflict_and_eligibility_review_reasons():
    context = {**CONTEXT, "schedule_entries": [{"start_at": ITEMS[0]["start_at"], "end_at": ITEMS[0]["end_at"], "status": "confirmed"}]}
    baseline = recommend_items(REQUEST, ITEMS, context)
    set_recommend_model_client(response_for_prompt)
    result = rerank(REQUEST, baseline, ITEMS, SOURCES)
    for row in result["suggestions"]:
        assert any("重叠" in reason for reason in row["review_reasons"])
        assert any("资格" in reason for reason in row["review_reasons"])


def test_prompt_contains_only_selected_candidates_and_verified_evidence():
    request = {**REQUEST, "max_results": 1}
    sources = [{**source, "body_text": "UNRELATED_BODY_MUST_STAY_LOCAL"} for source in SOURCES]

    def model(prompt):
        assert "UNRELATED_BODY_MUST_STAY_LOCAL" not in prompt
        data = json.loads(prompt.split("\n", 1)[1])
        assert [row["item_id"] for row in data["candidates"]] == ["item-0"]
        assert data["candidates"][0]["citations"] == [{"source_id": "source-0", "quote": "合成讲座0"}]
        return response_for_prompt(prompt)

    set_recommend_model_client(model)
    result = rerank(request, rule_baseline(request=request), ITEMS, sources)
    assert result["ranking"]["status"] == "model"


@pytest.mark.parametrize("change", [
    lambda data: data.update(extra="unexpected"),
    lambda data: data.update(suggestions=[]),
    lambda data: data["suggestions"].pop(),
    lambda data: data["suggestions"].append(data["suggestions"][0]),
    lambda data: data["suggestions"][0].update(item_id="unauthorized"),
    lambda data: data["suggestions"][0].update(item_id=["item-0"]),
    lambda data: data["suggestions"][0].update(item_id="item-0"),
    lambda data: data["suggestions"][0].update(reason=""),
    lambda data: data["suggestions"][0].update(reason="x" * 601),
    lambda data: data["suggestions"][0].update(reason="可以报名且无冲突"),
    lambda data: data["suggestions"][0].update(citations=[]),
    lambda data: data["suggestions"][0].update(citations=None),
    lambda data: data["suggestions"][0].update(citations=[{"source_id": "source-0", "quote": "合成讲座0"}]),
    lambda data: data["suggestions"][0].update(citations=[{"source_id": "source-1", "quote": "不存在的引文"}]),
    lambda data: data["suggestions"][0].update(proposed_start_at="2027-01-01T00:00:00+08:00"),
    lambda data: data["suggestions"][0].update(review_reasons=[]),
    lambda data: data["suggestions"][0].update(actions=[{"type": "schedule"}]),
])
def test_invalid_or_unauthorized_output_falls_back_without_dropping_candidates(change):
    def model(prompt):
        data = response_for_prompt(prompt)
        change(data)
        return data

    baseline = rule_baseline()
    set_recommend_model_client(model)
    result = rerank(REQUEST, baseline, ITEMS, SOURCES)
    assert result["ranking"]["status"] == "fallback_invalid_response"
    assert result["suggestions"] == baseline["suggestions"]


@pytest.mark.parametrize("raw", ["not JSON", "[]", "{" + "x" * 65536, {"suggestions": "wrong"}, None])
def test_malformed_response_falls_back(raw):
    set_recommend_model_client(lambda _: raw)
    result = rerank(REQUEST, rule_baseline(), ITEMS, SOURCES)
    assert result["ranking"]["status"] == "fallback_invalid_response"


@pytest.mark.parametrize("error,status", [
    (TimeoutError("private data"), "fallback_timeout"),
    (ExtractionTimeoutError("private data"), "fallback_timeout"),
    (ExtractionUnavailableError("secret key"), "fallback_unavailable"),
    (RuntimeError("secret key"), "fallback_unavailable"),
])
def test_model_errors_are_safe_rule_fallbacks(error, status):
    def model(_):
        raise error

    set_recommend_model_client(model)
    baseline = rule_baseline()
    result = rerank(REQUEST, baseline, ITEMS, SOURCES)
    assert result["ranking"]["status"] == status
    assert result["suggestions"] == baseline["suggestions"]
    assert "secret" not in json.dumps(result)
    assert "private" not in json.dumps(result)


def test_missing_configuration_falls_back():
    result = rerank(REQUEST, rule_baseline(), ITEMS, SOURCES)
    assert result["ranking"]["status"] == "fallback_unavailable"


@pytest.mark.parametrize("case", ["empty", "missing_source", "missing_evidence", "stale_quote", "prompt_budget"])
def test_insufficient_evidence_does_not_call_model(case):
    items, sources = copy.deepcopy(ITEMS), copy.deepcopy(SOURCES)
    request = dict(REQUEST)
    if case == "empty":
        items = []
    elif case == "missing_source":
        sources = []
    elif case == "missing_evidence":
        items[0]["evidence"] = []
    elif case == "stale_quote":
        sources[0]["subject"] = "来源已改变"
    else:
        items[0]["review_reasons"] = ["x" * 32001]

    def unexpected(_):
        pytest.fail("insufficient evidence must not call the model")

    set_recommend_model_client(unexpected)
    baseline = rule_baseline(items, request)
    result = rerank(request, baseline, items, sources)
    assert result["ranking"]["status"] == "fallback_insufficient_evidence"
    assert result["suggestions"] == baseline["suggestions"]


@pytest.fixture
def recommendation_client(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    settings = replace(load_settings(tmp_path / "recommend.db"), assistant_enabled=True, dispatch_seconds=0, sync_seconds=0)
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        seed(conn)
        conn.close()
        yield client


def database_snapshot(client):
    conn = connect(client.app.state.settings.db_path)
    snapshot = list(conn.iterdump())
    conn.close()
    return snapshot


def test_default_api_uses_rule_even_with_a_model(recommendation_client):
    def unexpected(_):
        pytest.fail("default recommendation must remain deterministic")

    set_recommend_model_client(unexpected)
    before = database_snapshot(recommendation_client)
    response = recommendation_client.post("/api/assistant/recommend", json={"query": "讲座"})
    assert response.status_code == 200
    assert response.json()["ranking"] == {"requested_mode": "rule", "used_mode": "rule", "status": "rule"}
    assert any("未调用模型" in warning for warning in response.json()["warnings"])
    assert database_snapshot(recommendation_client) == before


@pytest.mark.parametrize("mode", ["success", "invalid", "unavailable", "timeout", "no_evidence"])
def test_actual_api_model_and_fallback_paths_never_write_schedules_reminders_or_items(recommendation_client, mode):
    if mode == "no_evidence":
        conn = connect(recommendation_client.app.state.settings.db_path)
        conn.execute("UPDATE items SET evidence_json='[]'")
        conn.commit()
        conn.close()

    def model(prompt):
        if mode == "timeout":
            raise TimeoutError()
        if mode == "unavailable":
            raise ExtractionUnavailableError()
        if mode == "no_evidence":
            pytest.fail("no evidence should not call model")
        return response_for_prompt(prompt) if mode == "success" else {"suggestions": []}

    set_recommend_model_client(model)
    before = database_snapshot(recommendation_client)
    response = recommendation_client.post("/api/assistant/recommend", json={"query": "讲座", "ranking_mode": "model"})
    assert response.status_code == 200, response.text
    expected = {"success": "model", "invalid": "fallback_invalid_response", "unavailable": "fallback_unavailable", "timeout": "fallback_timeout", "no_evidence": "fallback_insufficient_evidence"}
    payload = response.json()
    assert payload["ranking"]["status"] == expected[mode]
    assert payload["suggestions"]
    assert database_snapshot(recommendation_client) == before


@pytest.mark.parametrize("body", [{"ranking_mode": "auto"}, {"ranking_mode": []}, {"ranking_mode": None}, {"query": "x" * 501}])
def test_invalid_model_requests_are_rejected_before_call(recommendation_client, body):
    def unexpected(_):
        pytest.fail("invalid request must not call model")

    set_recommend_model_client(unexpected)
    response = recommendation_client.post("/api/assistant/recommend", json=body)
    assert response.status_code == 422


def test_existing_http_client_supports_recommendation_timeout_and_response_budget(monkeypatch):
    import app.extraction.client as transport

    for key in ("CAMPUS_RADAR_LLM_BASE_URL", "CAMPUS_RADAR_LLM_MODEL", "CAMPUS_RADAR_LLM_API_KEY"):
        monkeypatch.setenv(key, "https://example.invalid" if key.endswith("BASE_URL") else "synthetic")
    observed = []
    timeouts = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, size=None):
            observed.append(size)
            if size is None:
                return b'{"choices":[{"message":{"content":"synthetic"}}]}'
            return b"x" * size

    def open_response(request, timeout):
        timeouts.append(timeout)
        return Response()

    monkeypatch.setattr(transport, "urlopen", open_response)
    assert create_configured_client()("synthetic") == "synthetic"
    with pytest.raises(ExtractionUnavailableError):
        create_configured_client(timeout_seconds=10, max_response_bytes=64)("synthetic")
    assert observed == [None, 65]
    assert timeouts == [30, 10]

    def timed_out(*_, **__):
        raise URLError(TimeoutError())

    monkeypatch.setattr(transport, "urlopen", timed_out)
    with pytest.raises(ExtractionTimeoutError):
        create_configured_client(timeout_seconds=10)("synthetic")
