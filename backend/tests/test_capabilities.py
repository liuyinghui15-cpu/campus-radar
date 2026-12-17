"""B2 first increment: capabilities, connection honesty, legacy compatibility."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.db import connect
from app.fixtures import seed
from app.main import create_app
from app.store import create_run, finish_run


FEATURES = (
    "items", "schedule", "recommend", "chat", "notifications",
    "email_push", "web_push", "wechat",
)


def test_fixture_capabilities_and_connections_do_not_claim_live_mail(client):
    seed_conn = connect(client.app.state.settings.db_path)
    seed(seed_conn)
    seed_conn.close()
    cap = client.get("/api/capabilities")
    assert cap.status_code == 200
    payload = cap.json()
    assert payload["schema_version"] == "0.2"
    assert payload["data_mode"] == "fixture"
    assert payload["features"]["items"] == "ready"
    assert payload["features"]["schedule"] == "ready"
    assert payload["features"]["notifications"] == "ready"
    assert all(
        payload["features"][name] == "not_implemented"
        for name in FEATURES if name not in {"items", "schedule", "notifications", "email_push", "web_push"}
    )
    assert payload["features"]["email_push"] == "unavailable"
    assert payload["features"]["web_push"] == "unavailable"
    assert payload["features"]["legacy_events"] == "ready"
    status = client.get("/api/connections").json()
    assert status["data_mode"] == "fixture"
    connection = status["items"][0]
    assert connection["source_type"] == "email"
    assert connection["status"] == "disconnected"
    assert connection["last_success_at"] is None
    assert "Synthetic" in connection["coverage_note"]
    assert client.get("/api/events").json()["total"] == 1
    assert "合成开发数据" in client.get("/api/sources/fixture-mail-001").json()["body_text"]


@pytest.mark.parametrize("mode", ["real", "fixture"])
@pytest.mark.parametrize("missing_field", [None, "smtp_host", "smtp_user", "smtp_password", "smtp_to"])
def test_email_capability_matches_sender_configuration(tmp_path, mode, missing_field):
    smtp = {
        "smtp_host": "smtp.example.invalid",
        "smtp_user": "private@example.invalid",
        "smtp_password": "PASSWORD_SENTINEL",
        "smtp_from": None,
        "smtp_to": "recipient@example.invalid",
    }
    if missing_field is not None:
        smtp[missing_field] = None
    settings = replace(
        load_settings(tmp_path / "smtp-capability.db"),
        mode=mode,
        assistant_enabled=False,
        dispatch_seconds=0,
        sync_seconds=0,
        **smtp,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/capabilities")
        assert response.status_code == 200
        expected = "ready" if missing_field is None else "unavailable"
        assert response.json()["features"]["email_push"] == expected
        for private_value in ("smtp.example.invalid", "private@example.invalid", "PASSWORD_SENTINEL", "recipient@example.invalid"):
            assert private_value not in response.text


def test_real_without_credentials_is_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    for key in ("MAIL_ADDRESS", "MAIL_PASSWORD", "CAMPUS_RADAR_DB"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(create_app(load_settings(tmp_path / "empty.db"))) as client:
        item = client.get("/api/connections").json()["items"][0]
        assert item["status"] == "not_configured"
        assert item["last_success_at"] is None


def test_configured_credentials_alone_are_not_proof_of_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    settings = replace(
        load_settings(tmp_path / "not-connected.db"),
        mail_address="private@example.invalid", mail_password="PASSWORD_SENTINEL",
        lookback_days=7, max_messages=20,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/connections")
        assert response.status_code == 200
        item = response.json()["items"][0]
        assert item["status"] == "disconnected"
        assert item["last_success_at"] is None
        assert "last 7 days" in item["coverage_note"]
        assert "private@example.invalid" not in response.text
        assert "PASSWORD_SENTINEL" not in response.text
        # items ingestion is implemented even without a verified mailbox.
        assert client.get("/api/capabilities").json()["features"]["items"] == "ready"


def test_running_failed_and_successful_limited_sync_are_distinct(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    settings = replace(
        load_settings(tmp_path / "states.db"),
        mail_address="private@example.invalid", mail_password="PASSWORD_SENTINEL",
        lookback_days=7, max_messages=20,
    )
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        job = create_run(conn, "real")
        assert client.get("/api/connections").json()["items"][0]["status"] == "syncing"
        finish_run(conn, job, status="failed", error_code="IMAP_ERROR",
                   error_message="sanitized message")
        failed = client.get("/api/connections").json()["items"][0]
        assert failed["status"] == "error"
        assert failed["last_success_at"] is None
        job = create_run(conn, "real")
        finish_run(conn, job, status="succeeded", sources_seen=0)
        success = client.get("/api/connections").json()["items"][0]
        assert success["status"] == "connected"
        assert success["last_success_at"] is not None
        assert "No messages were found" in success["coverage_note"]
        conn.close()
