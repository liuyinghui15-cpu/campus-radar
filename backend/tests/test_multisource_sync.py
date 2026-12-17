"""Multi-source sync connections, website worker and sync-status scoping."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.db import connect
from app.main import create_app
from app.source_migration import backup_before_sync_connection_upgrade
from app.store import create_run, finish_run
from app.sync import SyncDisabled


WEBSITE_MESSAGE = {
    "source_type": "website",
    "account": "website-public",
    "folder": "example.invalid",
    "external_id": "https://example.invalid/page",
    "channel_label": "example.invalid",
    "subject": "开放日",
    "sent_at": None,
    "received_at": None,
    "body_text": "开放日页面正文。",
    "links": ["https://example.invalid/page"],
    "coverage_note": "Public page visible text only.",
}


def _real_settings(tmp_path, monkeypatch, urls=()):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    monkeypatch.delenv("CAMPUS_RADAR_WEBSITE_URLS", raising=False)
    return replace(
        load_settings(tmp_path / "real.db"),
        mail_address="private@example.invalid",
        mail_password="PASSWORD_SENTINEL",
        lookback_days=7,
        max_messages=20,
        website_urls=tuple(urls),
    )


def _wait_status(client, connection_id, timeout=5.0):
    deadline = time.time() + timeout
    payload = {}
    while time.time() < deadline:
        payload = client.get("/api/sync/status", params={"connection_id": connection_id}).json()
        if payload.get("status") != "running":
            return payload
        time.sleep(0.05)
    return payload


def test_connections_filter_runs_by_connection(tmp_path, monkeypatch):
    settings = _real_settings(tmp_path, monkeypatch, ["https://example.invalid/page"])
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        run_id = create_run(conn, "real", "website-public")
        finish_run(conn, run_id, status="succeeded", sources_seen=1)
        conn.close()

        payload = client.get("/api/connections").json()
        email = next(item for item in payload["items"] if item["id"] == "email-primary")
        website = next(item for item in payload["items"] if item["id"] == "website-public")
        assert email["status"] == "disconnected"
        assert email["last_success_at"] is None
        assert website["status"] == "connected"
        assert website["last_success_at"] is not None
        assert "Configured pages: 1" in website["coverage_note"]
        assert "private@example.invalid" not in payload
        assert "PASSWORD_SENTINEL" not in payload

        features = client.get("/api/capabilities").json()["features"]
        assert features["website"] == "ready"
        assert features["wecom"] == "not_implemented"

        assert client.get("/api/sync/status").json()["connection_id"] == "website-public"
        email_status = client.get(
            "/api/sync/status", params={"connection_id": "email-primary"}
        ).json()
        assert email_status["status"] == "idle"
        assert email_status["connection_id"] == "email-primary"
        assert email_status["last_success_at"] is None


def test_website_sync_ingests_and_records_connection(tmp_path, monkeypatch):
    from app.extraction_adapter import reset_extractor, set_extractor

    settings = _real_settings(tmp_path, monkeypatch, ["https://example.invalid/page"])
    monkeypatch.setattr("app.sync.fetch_website", lambda _url: dict(WEBSITE_MESSAGE))
    set_extractor(lambda mail: {
        "schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": [],
    })
    try:
        with TestClient(create_app(settings)) as client:
            response = client.post("/api/sync", json={"connection_id": "website-public"})
            assert response.status_code == 202
            assert response.json()["connection_id"] == "website-public"
            status = _wait_status(client, "website-public")
            assert status["status"] == "succeeded"
            assert status["connection_id"] == "website-public"
            assert status["error"] is None

            conn = connect(settings.db_path)
            run = conn.execute(
                "SELECT * FROM sync_runs WHERE connection_id = 'website-public' ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            source = conn.execute("SELECT * FROM sources WHERE source_type = 'website'").fetchone()
            conn.close()
            assert run["status"] == "succeeded" and run["sources_seen"] == 1
            assert source is not None
            assert source["external_id"] == "https://example.invalid/page"
            assert source["extract_status"] == "not_activity"
            connections = client.get("/api/connections").json()["items"]
            website = next(item for item in connections if item["id"] == "website-public")
            assert website["status"] == "connected"
            assert website["last_success_at"] is not None
    finally:
        reset_extractor()


def test_website_sync_partial_and_all_failure_errors(tmp_path, monkeypatch):
    from app.extraction_adapter import reset_extractor, set_extractor
    from app.sources import WebsiteFetchError

    settings = _real_settings(
        tmp_path, monkeypatch,
        ["https://example.invalid/ok", "https://example.invalid/bad"],
    )

    def fetch(url):
        if url.endswith("/bad"):
            raise WebsiteFetchError("website fetch failed (TimeoutError)")
        return dict(WEBSITE_MESSAGE, external_id=url)

    monkeypatch.setattr("app.sync.fetch_website", fetch)
    set_extractor(lambda mail: {
        "schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": [],
    })
    try:
        with TestClient(create_app(settings)) as client:
            assert client.post(
                "/api/sync", json={"connection_id": "website-public"}
            ).status_code == 202
            status = _wait_status(client, "website-public")
            assert status["status"] == "failed"
            assert status["error"]["code"] == "WEBSITE_PARTIAL_FAILED"
            conn = connect(settings.db_path)
            assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 1
            conn.close()
    finally:
        reset_extractor()

    # All pages failing: failed run, zero sources, no fabricated success.
    settings2 = replace(settings, db_path=tmp_path / "all-fail.db",
                        website_urls=("https://example.invalid/bad",))
    monkeypatch.setattr(
        "app.sync.fetch_website",
        lambda _url: (_ for _ in ()).throw(WebsiteFetchError("website fetch failed (URLError)")),
    )
    with TestClient(create_app(settings2)) as client:
        assert client.post(
            "/api/sync", json={"connection_id": "website-public"}
        ).status_code == 202
        status = _wait_status(client, "website-public")
        assert status["status"] == "failed"
        assert status["error"]["code"] == "WEBSITE_FETCH_FAILED"
        conn = connect(settings2.db_path)
        assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 0
        conn.close()


def test_sync_request_validation_and_fixture_disabled(tmp_path, monkeypatch):
    settings = _real_settings(tmp_path, monkeypatch, [])
    with TestClient(create_app(settings)) as client:
        assert [item["id"] for item in client.get("/api/connections").json()["items"]] == [
            "email-primary", "wechat-file", "wecom-file"
        ]
        assert client.get("/api/capabilities").json()["features"]["website"] == "unavailable"
        response = client.post("/api/sync", json={"connection_id": "website-public"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "SYNC_DISABLED"
        response = client.post("/api/sync", json={"connection_id": "wechat-primary"})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "CONNECTION_NOT_FOUND"
        response = client.post(
            "/api/sync", json={"connection_id": "website-public", "extra": 1}
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_SYNC_REQUEST"
        response = client.get("/api/sync/status", params={"connection_id": "wechat-primary"})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "CONNECTION_NOT_FOUND"

    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    fixture_settings = load_settings(tmp_path / "fixture.db")
    with TestClient(create_app(fixture_settings)) as client:
        response = client.post("/api/sync", json={"connection_id": "website-public"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "SYNC_DISABLED"
        assert client.get("/api/capabilities").json()["features"]["website"] == "unavailable"


def test_old_sync_runs_migration_adds_connection_with_backup(tmp_path):
    path = tmp_path / "legacy-sync.db"
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE sync_runs (id TEXT PRIMARY KEY, mode TEXT NOT NULL, status TEXT NOT NULL, "
        "started_at TEXT NOT NULL, finished_at TEXT, error_code TEXT, error_message TEXT, "
        "sources_seen INTEGER NOT NULL DEFAULT 0, events_written INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        "INSERT INTO sync_runs (id, mode, status, started_at) VALUES "
        "('job_old', 'real', 'succeeded', '2026-12-01T00:00:00+08:00')"
    )
    conn.commit()
    target = backup_before_sync_connection_upgrade(conn)
    assert target is not None and target.exists()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sync_runs)")}
    assert "connection_id" in columns
    row = conn.execute("SELECT * FROM sync_runs WHERE id = 'job_old'").fetchone()
    assert row["connection_id"] == "email-primary"
    assert backup_before_sync_connection_upgrade(conn) is None
    conn.close()


def test_cross_connection_conflict_reports_actual_running_connection(tmp_path, monkeypatch):
    settings = _real_settings(tmp_path, monkeypatch, ["https://example.invalid/page"])
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        running_id = create_run(conn, "real", "email-primary")
        conn.close()

        response = client.post("/api/sync", json={"connection_id": "website-public"})
        assert response.status_code == 202
        payload = response.json()
        assert payload["status"] == "running"
        assert payload["job_id"] == running_id
        assert payload["connection_id"] == "email-primary"

        website_status = client.get(
            "/api/sync/status", params={"connection_id": "website-public"}
        ).json()
        assert website_status["status"] == "idle"
        assert website_status["connection_id"] == "website-public"
        assert website_status["job_id"] is None


def test_cross_connection_conflict_reports_running_website_for_email_request(tmp_path, monkeypatch):
    settings = _real_settings(tmp_path, monkeypatch, ["https://example.invalid/page"])
    with TestClient(create_app(settings)) as client:
        conn = connect(settings.db_path)
        running_id = create_run(conn, "real", "website-public")
        conn.close()

        response = client.post("/api/sync", json={"connection_id": "email-primary"})
        assert response.status_code == 202
        payload = response.json()
        assert payload["status"] == "running"
        assert payload["job_id"] == running_id
        assert payload["connection_id"] == "website-public"

        email_status = client.get(
            "/api/sync/status", params={"connection_id": "email-primary"}
        ).json()
        assert email_status["status"] == "idle"
        assert email_status["connection_id"] == "email-primary"
