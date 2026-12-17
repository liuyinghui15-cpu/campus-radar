"""Sync pipeline: dedupe, multi-event, failure and retry, IMAP errors."""

from __future__ import annotations

from app.extraction_adapter import (
    ExtractionFailed,
    ExtractionUnavailable,
    reset_extractor,
    set_extractor,
)
from app.mail.reader import MailMessage, MailReadError
from app.db import connect
from app.store import upsert_source_message

from .conftest import EVENT_ONE, EVENT_TWO, SAMPLE_MAIL, wait_for_sync


class FakeReader:
    messages: list[MailMessage] = []
    error: Exception | None = None

    def __init__(self, settings):
        self.settings = settings

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def fetch_recent(self):
        if FakeReader.error is not None:
            raise FakeReader.error
        return list(FakeReader.messages)


V02_BODY = (
    "校园创意讲座将于2026年12月2日19:00在示例教学楼101举行。"
    "课程论文请于2026年12月9日23:59前提交。"
)


def _message(uid: int = 1, subject: str = "校园创意讲座", body: str | None = None) -> MailMessage:
    return MailMessage(
        uid=uid,
        uidvalidity=100,
        subject=subject,
        sent_at="2026-11-30T10:00:00+08:00",
        received_at="2026-11-30T10:01:00+08:00",
        body_text=SAMPLE_MAIL["body_text"] if body is None else body,
        links=list(SAMPLE_MAIL["links"]),
    )


def _install_reader(monkeypatch):
    import app.sync as sync_module

    monkeypatch.setattr(sync_module, "ImapReader", FakeReader)


def test_email_sync_finishes_its_batch_ahead_of_other_source_backlog(real_client, monkeypatch):
    _install_reader(monkeypatch)
    conn = connect(real_client.app.state.settings.db_path)
    for index in range(205):
        upsert_source_message(
            conn, source_type="wechat", account="synthetic", folder="test@chatroom",
            external_id=str(index), channel_label="合成群", subject="", sent_at=None,
            received_at=None, body_text="合成待处理群消息", links=[],
        )
    conn.close()
    FakeReader.messages = [_message(uid=1000 + index) for index in range(205)]
    FakeReader.error = None
    seen = []

    def extract(mail):
        seen.append(mail["source_type"])
        return {"schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": []}

    set_extractor(extract)
    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "succeeded"
    assert seen == ["email"] * 205
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM sources WHERE source_type='email' AND extract_status='pending'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sources WHERE source_type='wechat' AND extract_status='pending'").fetchone()[0] == 205
    conn.close()
    coverage = real_client.get("/api/connections").json()["items"][0]["coverage_note"]
    assert "已保存 205 封" in coverage
    assert "205 封未提取出事项" in coverage


def test_empty_email_read_does_not_claim_other_source_extraction(real_client, monkeypatch):
    _install_reader(monkeypatch)
    FakeReader.messages = []
    FakeReader.error = None
    conn = connect(real_client.app.state.settings.db_path)
    upsert_source_message(
        conn, source_type="website", account="synthetic", folder="example.invalid",
        external_id="https://example.invalid/notice", channel_label="合成网站", subject="通知",
        sent_at=None, received_at=None, body_text="合成来源", links=[],
    )
    conn.close()
    set_extractor(lambda mail: (_ for _ in ()).throw(AssertionError("Unexpected model call")))
    real_client.post("/api/sync")
    assert wait_for_sync(real_client)["status"] == "succeeded"
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute("SELECT extract_status FROM sources").fetchone()[0] == "pending"
    conn.close()


def _one_event(mail):
    return {"schema_version": "0.1", "source_id": mail["source_id"],
            "is_activity": True, "events": [EVENT_ONE], "warnings": []}


def _v02_items(mail):
    """C-shaped v0.2 response: one activity plus one learning task."""
    source_id = mail["source_id"]
    return {
        "schema_version": "0.2",
        "source_id": source_id,
        "items": [
            {
                "kind": "activity",
                "relevance": "opportunity",
                "title": "校园创意讲座",
                "summary": "周五晚上的讲座",
                "category": "讲座",
                "start_at": "2026-12-02T19:00:00+08:00",
                "end_at": "2026-12-02T20:30:00+08:00",
                "due_at": None,
                "venue": "示例教学楼101",
                "eligibility_text": None,
                "action_url": None,
                "review_status": "ready",
                "review_reasons": [],
                "evidence": [
                    {"source_id": source_id, "field": "start_at", "quote": "2026年12月2日19:00"},
                    {"source_id": source_id, "field": "venue", "quote": "示例教学楼101"},
                ],
                "change_info": None,
            },
            {
                "kind": "learning_task",
                "relevance": "action_required",
                "title": "提交课程论文",
                "summary": "",
                "category": "课程",
                "start_at": None,
                "end_at": None,
                "due_at": "2026-12-09T23:59:00+08:00",
                "venue": None,
                "eligibility_text": None,
                "action_url": None,
                "review_status": "ready",
                "review_reasons": [],
                "evidence": [
                    {"source_id": source_id, "field": "due_at", "quote": "2026年12月9日23:59"},
                ],
                "change_info": None,
            },
        ],
        "warnings": [],
    }


def test_v02_items_enter_items_and_only_activity_reaches_legacy_events(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message(body=V02_BODY)]
    FakeReader.error = None
    set_extractor(_v02_items)

    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "succeeded"
    assert status["pending_count"] == 0

    items = real_client.get("/api/items").json()
    assert items["total"] == 2
    assert {item["kind"] for item in items["items"]} == {"activity", "learning_task"}
    task = next(item for item in items["items"] if item["kind"] == "learning_task")
    assert task["due_at"] == "2026-12-09T23:59:00+08:00"
    # The stored task evidence must cite the deadline text, not the lecture time.
    detail = real_client.get(f"/api/items/{task['id']}").json()
    assert detail["evidence"] == [{
        "source_id": task["source_ids"][0],
        "field": "due_at",
        "quote": "2026年12月9日23:59",
    }]
    assert "2026年12月9日23:59" in real_client.get(
        f"/api/sources/{task['source_ids'][0]}"
    ).json()["body_text"]

    # Legacy endpoint still exposes the activity projection only.
    # An explicit window bypasses the real-clock "upcoming" filter.
    events = real_client.get(
        "/api/events", params={"from": "2026-12-01T00:00:00+08:00"}
    ).json()
    assert events["total"] == 1
    assert events["items"][0]["title"] == "校园创意讲座"
    assert events["items"][0]["id"] == next(
        item["id"] for item in items["items"] if item["kind"] == "activity"
    )


def test_v02_empty_items_is_not_marked_as_having_content(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message(subject="放假通知")]
    FakeReader.error = None
    set_extractor(
        lambda mail: {"schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": []}
    )

    real_client.post("/api/sync")
    assert wait_for_sync(real_client)["status"] == "succeeded"
    assert real_client.get("/api/items").json()["total"] == 0
    assert real_client.get("/api/events").json()["total"] == 0


def test_same_source_is_not_imported_twice(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message()]
    FakeReader.error = None
    set_extractor(_one_event)

    first = real_client.post("/api/sync")
    assert first.status_code == 202
    assert wait_for_sync(real_client)["status"] == "succeeded"

    second = real_client.post("/api/sync")
    assert second.status_code == 202
    payload = wait_for_sync(real_client)
    assert payload["status"] == "succeeded"
    assert payload["pending_count"] == 0

    events = real_client.get(
        "/api/events", params={"from": "2026-12-01T00:00:00+08:00"}
    ).json()
    assert events["total"] == 1
    assert len(events["items"][0]["source_ids"]) == 1


def test_one_source_can_produce_several_events(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message()]
    FakeReader.error = None
    set_extractor(
        lambda mail: {
            "schema_version": "0.1",
            "is_activity": True,
            "events": [EVENT_ONE, EVENT_TWO],
            "warnings": [],
        }
    )

    real_client.post("/api/sync")
    assert wait_for_sync(real_client)["status"] == "succeeded"
    events = real_client.get(
        "/api/events", params={"from": "2026-12-01T00:00:00+08:00"}
    ).json()
    assert events["total"] == 2
    assert all(len(item["source_ids"]) == 1 for item in events["items"])


def test_extraction_unavailable_is_reported_and_retry_recovers(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message()]
    FakeReader.error = None

    def boom(mail):
        raise ExtractionUnavailable("no model configured")

    set_extractor(boom)
    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "failed"
    assert status["pending_count"] == 1
    assert status["error"]["code"] == "PARTIAL_EXTRACTION_FAILED"
    assert real_client.get("/api/events").json()["total"] == 0

    set_extractor(_one_event)
    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "succeeded"
    assert status["pending_count"] == 0
    assert real_client.get(
        "/api/events", params={"from": "2026-12-01T00:00:00+08:00"}
    ).json()["total"] == 1


def test_invalid_extraction_result_is_a_failure(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message()]
    FakeReader.error = None
    set_extractor(lambda mail: {"is_activity": True, "events": []})

    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "failed"
    assert status["pending_count"] == 1


def test_imap_error_sets_failed_status(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = []
    FakeReader.error = MailReadError("IMAP login failed")

    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "failed", status
    assert status["error"], status
    assert status["error"]["code"] == "IMAP_ERROR", status
    assert "app-password" not in str(status)


def test_failed_run_without_recorded_reason_still_reports_an_error(real_client):
    """`failed` must never come back with `error: null`."""
    from app.db import connect
    from app.store import create_run, finish_run

    conn = connect(real_client.app.state.settings.db_path)
    job = create_run(conn, "real")
    finish_run(conn, job, status="failed")
    conn.close()

    payload = real_client.get("/api/sync/status").json()
    assert payload["status"] == "failed"
    assert payload["error"] == {
        "code": "SYNC_FAILED",
        "message": "sync failed without a recorded reason",
    }


def test_status_reads_are_consistent_when_the_worker_commits_between_queries(real_client, monkeypatch):
    """A finish commit must not be read as "failed without a recorded reason".

    The status payload used to read the latest run and "is anything running" in
    two separate queries. If the worker committed in between, the snapshot still
    said running while no active row existed, so a just-finished run (here one
    that would fail with MAIL_CONFIG_MISSING) was reported as failed +
    SYNC_FAILED. One row decides both now.
    """
    import app.api as api_module

    stale_running = {
        "id": "job_committing",
        "status": "running",
        "error_code": None,
        "error_message": None,
    }
    monkeypatch.setattr(api_module, "latest_run", lambda conn: stale_running)
    # The old payload also asked this separately; keep the patch working there.
    monkeypatch.setattr(api_module, "active_run", lambda conn: None, raising=False)

    payload = real_client.get("/api/sync/status").json()
    assert payload["status"] == "running"
    assert payload["job_id"] == "job_committing"
    assert payload["error"] is None


def test_missing_mail_config_is_reported(tmp_path, monkeypatch):
    from app.config import load_settings
    from app.main import create_app
    from fastapi.testclient import TestClient

    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    for name in ("MAIL_ADDRESS", "MAIL_PASSWORD", "MAIL_LOOKBACK_DAYS", "MAIL_MAX_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    settings = load_settings(tmp_path / "noconfig.db")
    with TestClient(create_app(settings)) as client:
        client.post("/api/sync")
        status = wait_for_sync(client)
        assert status["status"] == "failed"
        assert status["error"]["code"] == "MAIL_CONFIG_MISSING"


def test_not_activity_source_is_marked_without_events(real_client, monkeypatch):
    reset_extractor()
    _install_reader(monkeypatch)
    FakeReader.messages = [_message(subject="放假通知")]
    FakeReader.error = None
    set_extractor(
        lambda mail: {"schema_version": "0.1", "is_activity": False, "events": [], "warnings": []}
    )

    real_client.post("/api/sync")
    status = wait_for_sync(real_client)
    assert status["status"] == "succeeded"
    assert status["pending_count"] == 0
    assert real_client.get("/api/events").json()["total"] == 0
