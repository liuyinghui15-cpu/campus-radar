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
from app.assistant_service import GREETING_ANSWER

ITEM_ID = "item_legacy_fixture-event-001"
SOURCE_ID = "fixture-mail-001"


@pytest.mark.parametrize("message", ["你好", " 你好！ ", "您好", "Hi!", "hello", "晚上好～"])
def test_greeting_is_fixed_and_does_not_call_model(assistant_client, message):
    def unexpected(*args):
        raise AssertionError("Greetings must not call the answer model")

    set_assistant(unexpected, unexpected)
    payload = assistant_client.post("/api/assistant/chat", json={"message": message}).json()
    assert payload == {
        "data_mode": "fixture", "response_kind": "greeting", "answer": GREETING_ANSWER,
        "citations": [], "suggestions": [], "warnings": [],
    }


def test_greeting_followed_by_question_keeps_evidence_checks(assistant_client):
    set_assistant(_recommend, _answer)
    hello = assistant_client.post("/api/assistant/chat", json={"message": "你好"}).json()
    assert hello["response_kind"] == "greeting"
    reply = assistant_client.post("/api/assistant/chat", json={"message": "你好，讲座在哪"}).json()
    assert "response_kind" not in reply
    assert reply["citations"] == [{"source_id": SOURCE_ID, "quote": "合成开发数据"}]


@pytest.fixture(autouse=True)
def _clean_assistant():
    reset_assistant()
    yield
    reset_assistant()


@pytest.fixture
def assistant_client(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    # A local backend/.env may configure a real answer model; these orchestration
    # tests inject their own C responses and must not depend on that network.
    for name in ("CAMPUS_RADAR_LLM_BASE_URL", "CAMPUS_RADAR_LLM_MODEL", "CAMPUS_RADAR_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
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


def test_chat_answers_from_manually_entered_schedule_without_model(assistant_client):
    response = assistant_client.post(
        "/api/schedule",
        json={
            "entry_type": "course",
            "title": "[合成] 数据结构课",
            "start_at": "2026-12-29T17:00:00+08:00",
            "end_at": "2026-12-29T18:30:00+08:00",
            "reminders": [],
        },
    )
    assert response.status_code == 201, response.text

    def unexpected(*_args):
        raise AssertionError("Schedule answers should not call the model")

    set_assistant(unexpected, unexpected)
    response = assistant_client.post("/api/assistant/chat", json={"message": "数据结构课是啥时候"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["data_mode"] == "fixture"
    assert payload["answer"] == "数据结构课安排在 2026年12月29日 17:00–18:30。"
    assert payload["citations"] == []
    assert payload["schedule_citations"][0]["quote"] == "数据结构课 · 2026-12-29 17:00–18:30"
    assert any("用户手动录入日程" in warning for warning in payload["warnings"])


def _chat_with(assistant_client, answer):
    set_assistant(_recommend, lambda *_: answer)
    response = assistant_client.post("/api/assistant/chat", json={"message": "讲座在哪"})
    assert response.status_code == 200, response.text
    return response.json()


def test_chat_keeps_verbatim_citation_from_source_subject(assistant_client):
    payload = _chat_with(assistant_client, {
        "answer": "标题提到合成开发样例。",
        "citations": [{"source_id": SOURCE_ID, "quote": "合成开发样例"}],
        "suggestions": [],
        "warnings": [],
    })
    assert payload["citations"] == [{"source_id": SOURCE_ID, "quote": "合成开发样例"}]
    assert payload["answer"].startswith("标题提到")
    assert payload["warnings"] == []


def test_chat_downgrades_when_every_citation_fails_verification(assistant_client):
    payload = _chat_with(assistant_client, {
        "answer": "讲座在第二教学楼302，请提前十分钟到场。",
        "citations": [
            {"source_id": SOURCE_ID, "quote": "这段引文并不在正文里"},
            {"source_id": "src_not_a_candidate", "quote": "合成开发数据"},
        ],
        "suggestions": [{
            "item_id": ITEM_ID,
            "reason": "建议提前到场",
            "proposed_start_at": None,
            "proposed_end_at": None,
            "review_reasons": [],
        }],
        "warnings": [],
    })

    assert payload["answer"] == (
        "现有来源证据未能通过服务端核对，无法给出可核查的答案；请打开相关原文核对。"
    )
    assert "第二教学楼302" not in payload["answer"]
    assert payload["citations"] == []
    assert payload["suggestions"] == []
    assert any("均未通过服务端核对" in warning for warning in payload["warnings"])


def test_chat_keeps_answer_when_some_citations_verify(assistant_client):
    payload = _chat_with(assistant_client, {
        "answer": "讲座在示例教学楼101举行。",
        "citations": [
            {"source_id": SOURCE_ID, "quote": "在示例教学楼101举行"},
            {"source_id": SOURCE_ID, "quote": "这段引文并不在正文里"},
        ],
        "suggestions": [],
        "warnings": [],
    })

    assert payload["answer"].startswith("讲座在示例教学楼101")
    assert payload["citations"] == [{"source_id": SOURCE_ID, "quote": "在示例教学楼101举行"}]
    assert any("引文未通过服务端核对" in warning for warning in payload["warnings"])


def test_chat_keeps_a_fully_grounded_answer(assistant_client):
    payload = _chat_with(assistant_client, {
        "answer": "讲座在示例教学楼101举行。",
        "citations": [{"source_id": SOURCE_ID, "quote": "在示例教学楼101举行"}],
        "suggestions": [],
        "warnings": [],
    })

    assert payload["answer"].startswith("讲座在示例教学楼101")
    assert payload["citations"] == [{"source_id": SOURCE_ID, "quote": "在示例教学楼101举行"}]
    assert not any("未通过服务端核对" in warning for warning in payload["warnings"])


def test_chat_keeps_c_own_insufficient_evidence_reply(assistant_client):
    refusal = "现有候选事项和来源证据不足以可靠回答这个问题；请打开相关原文核对。"
    payload = _chat_with(assistant_client, {
        "answer": refusal,
        "citations": [],
        "suggestions": [],
        "warnings": ["未找到唯一且明确匹配的问题候选，未拼接多个事项来回答。"],
    })

    assert payload["answer"] == refusal
    assert payload["citations"] == []
    assert payload["suggestions"] == []
    assert payload["warnings"] == ["未找到唯一且明确匹配的问题候选，未拼接多个事项来回答。"]
