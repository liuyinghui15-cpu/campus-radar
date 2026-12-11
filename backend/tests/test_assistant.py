"""Assistant orchestration: candidate scope, citation checks, capability gating."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.assistant_adapter import AssistantInvalid, reset_assistant, set_assistant
from app.config import load_settings
from app.db import connect
from app.fixtures import seed
from app.main import create_app

ITEM_ID = "item_legacy_fixture-event-001"
SOURCE_ID = "fixture-mail-001"


@pytest.fixture(autouse=True)
def _clean_assistant():
    reset_assistant()
    yield
    reset_assistant()


@pytest.fixture
def assistant_client(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    settings = replace(load_settings(tmp_path / "assistant.db"), assistant_enabled=True)
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        seed(conn)
        conn.close()
        yield client


def _recommend(*_args):
    return {
        "suggestions": [
            {
                "item_id": ITEM_ID,
                "reason": "与查询词匹配。使用本地规则，非模型结论。",
                "proposed_start_at": "2026-12-02T19:00:00+08:00",
                "proposed_end_at": "2026-12-02T20:30:00+08:00",
                "review_reasons": ["个人资格尚未得到可验证确认"],
            },
            {
                "item_id": "item_invented_by_model",
                "reason": "不存在的候选",
                "proposed_start_at": None,
                "proposed_end_at": None,
                "review_reasons": [],
            },
        ],
        "warnings": ["使用可解释的本地规则排序；未调用模型，也未保存安排。"],
    }


def _answer(*_args):
    return {
        "answer": "讲座在示例教学楼101举行。",
        "citations": [
            {"source_id": SOURCE_ID, "quote": "合成开发数据"},
            {"source_id": SOURCE_ID, "quote": "这段引文不在正文里"},
            {"source_id": "src_not_a_candidate", "quote": "合成开发数据"},
        ],
        "suggestions": [],
        "warnings": [],
    }


def test_assistant_is_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    monkeypatch.delenv("CAMPUS_RADAR_ASSISTANT", raising=False)
    settings = load_settings(tmp_path / "off.db")
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/assistant/recommend", json={"query": "讲座"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ASSISTANT_DISABLED"
        features = client.get("/api/capabilities").json()["features"]
        assert features["recommend"] == "not_implemented"
        assert features["chat"] == "not_implemented"


def test_recommend_returns_only_real_candidates_and_never_writes(assistant_client):
    conn = connect(assistant_client.app.state.settings.db_path)
    before = (
        conn.execute("SELECT count(*) FROM items").fetchone()[0],
        conn.execute("SELECT count(*) FROM events").fetchone()[0],
    )
    conn.close()
    set_assistant(_recommend, _answer)

    response = assistant_client.post(
        "/api/assistant/recommend", json={"query": "讲座", "max_results": 5}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["data_mode"] == "fixture"
    assert [row["item_id"] for row in payload["suggestions"]] == [ITEM_ID]
    assert any("未通过服务端核对" in warning for warning in payload["warnings"])
    assert payload["suggestions"][0]["review_reasons"] == ["个人资格尚未得到可验证确认"]

    conn = connect(assistant_client.app.state.settings.db_path)
    after = (
        conn.execute("SELECT count(*) FROM items").fetchone()[0],
        conn.execute("SELECT count(*) FROM events").fetchone()[0],
    )
    conn.close()
    assert after == before


def test_chat_keeps_only_citations_verifiable_against_the_source(assistant_client):
    set_assistant(_recommend, _answer)
    response = assistant_client.post("/api/assistant/chat", json={"message": "讲座在哪"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"].startswith("讲座在示例教学楼101")
    assert payload["citations"] == [{"source_id": SOURCE_ID, "quote": "合成开发数据"}]
    assert payload["data_mode"] == "fixture"
    assert any("引文未通过服务端核对" in warning for warning in payload["warnings"])


def test_assistant_capabilities_follow_the_flag(assistant_client):
    set_assistant(_recommend, _answer)
    features = assistant_client.get("/api/capabilities").json()["features"]
    assert features["recommend"] == "ready"
    assert features["chat"] == "ready"


def test_invalid_requests_are_422_and_do_not_call_c(assistant_client):
    called: list[int] = []

    def recommend(request, items, context):
        called.append(1)
        return {"suggestions": [], "warnings": []}

    set_assistant(recommend, _answer)
    assert assistant_client.post("/api/assistant/recommend", json={"query": 5}).status_code == 422
    assert assistant_client.post(
        "/api/assistant/recommend", json={"query": "x", "window_start": "not-a-date"}
    ).status_code == 422
    assert assistant_client.post(
        "/api/assistant/recommend", json={"query": "x", "max_results": 99}
    ).status_code == 422
    assert assistant_client.post(
        "/api/assistant/recommend", json={"query": "x", "unknown": 1}
    ).status_code == 422
    assert assistant_client.post("/api/assistant/chat", json={"message": ""}).status_code == 422
    assert assistant_client.post(
        "/api/assistant/chat", json={"message": "hi", "extra": 1}
    ).status_code == 422
    assert called == []


def test_assistant_validation_error_becomes_422(assistant_client):
    def broken(_request, _items, _context):
        raise AssistantInvalid("window_start must be before window_end")

    set_assistant(broken, _answer)
    response = assistant_client.post("/api/assistant/recommend", json={"query": "x"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ASSISTANT_INVALID_REQUEST"


def test_enabled_without_c_module_reports_unavailable(tmp_path, monkeypatch):
    """The flag alone is not enough: a missing module must fail closed."""
    import app.api as api_module
    from app import assistant_adapter

    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    settings = replace(load_settings(tmp_path / "missing-module.db"), assistant_enabled=True)
    monkeypatch.setattr(assistant_adapter, "available", lambda: False)
    monkeypatch.setattr(api_module, "assistant_available", lambda: False)
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/assistant/chat", json={"message": "你好"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
        features = client.get("/api/capabilities").json()["features"]
        assert features["recommend"] == "unavailable"
        assert features["chat"] == "unavailable"


def test_real_c_module_serves_a_grounded_answer(assistant_client):
    """Enabled flag plus C's real module: B assembles candidates/sources and re-checks."""
    response = assistant_client.post("/api/assistant/chat", json={"message": "讲座在哪举行"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["data_mode"] == "fixture"
    assert isinstance(payload["answer"], str) and payload["answer"].strip()
    for citation in payload["citations"]:
        assert citation["source_id"] == SOURCE_ID
    assert isinstance(payload["warnings"], list)
