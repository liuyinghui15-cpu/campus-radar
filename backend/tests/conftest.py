"""Shared test fixtures. No real mailbox, model or credential is used."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import load_settings  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from app.extraction_adapter import reset_extractor  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_extractor():
    reset_extractor()
    yield
    reset_extractor()


@pytest.fixture(autouse=True)
def _clean_smtp_env(monkeypatch):
    # Local mailbox configuration must not enable a real sender in tests.
    for name in (
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "SMTP_TO",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture(autouse=True)
def _clean_web_push_env(monkeypatch):
    # Local VAPID configuration must not make capability tests depend on .env.
    for name in (
        "CAMPUS_RADAR_VAPID_PUBLIC_KEY",
        "CAMPUS_RADAR_VAPID_PRIVATE_KEY",
        "CAMPUS_RADAR_VAPID_SUBJECT",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str = "fixture") -> TestClient:
    monkeypatch.setenv("CAMPUS_RADAR_MODE", mode)
    settings = load_settings(tmp_path / "test.db")
    app = create_app(settings)
    return TestClient(app)


@pytest.fixture
def client(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as test_client:
        yield test_client


@pytest.fixture
def real_client(tmp_path, monkeypatch):
    monkeypatch.setenv("MAIL_ADDRESS", "demo@example.com")
    monkeypatch.setenv("MAIL_PASSWORD", "app-password-not-real")
    monkeypatch.setenv("MAIL_LOOKBACK_DAYS", "7")
    monkeypatch.setenv("MAIL_MAX_MESSAGES", "20")
    with make_client(tmp_path, monkeypatch, mode="real") as test_client:
        yield test_client


@pytest.fixture
def db_conn(tmp_path):
    conn = connect(tmp_path / "store.db")
    init_db(conn)
    yield conn
    conn.close()


def wait_for_sync(client: TestClient, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    payload: dict = {}
    while time.time() < deadline:
        payload = client.get("/api/sync/status").json()
        if payload["status"] != "running":
            return payload
        time.sleep(0.05)
    return payload


SAMPLE_MAIL = {
    "source_id": "src_demo",
    "subject": "校园创意讲座",
    "sent_at": "2026-11-30T10:00:00+08:00",
    "received_at": "2026-11-30T10:01:00+08:00",
    "body_text": "讲座将于2026年12月2日19:00举行。报名：https://example.invalid/a",
    "links": ["https://example.invalid/a"],
}

EVENT_ONE = {
    "title": "校园创意讲座",
    "category": "讲座",
    "start_at": "2026-12-02T19:00:00+08:00",
    "end_at": "2026-12-02T20:30:00+08:00",
    "registration_deadline": "2026-12-01T18:00:00+08:00",
    "venue": "示例教学楼101",
    "eligibility_text": "面向全校学生",
    "registration_url": "https://example.invalid/a",
    "review_status": "ready",
    "review_reasons": [],
    "evidence": [{"field": "start_at", "quote": "2026年12月2日19:00"}],
}

EVENT_TWO = {
    "title": "校园歌手赛",
    "category": "比赛",
    "start_at": "2026-12-05T18:00:00+08:00",
    "venue": "大礼堂",
    "review_status": "ready",
    "review_reasons": [],
    "evidence": [],
}
