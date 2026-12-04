"""B1 regressions: demo clock, mode isolation, IMAP TLS, restart recovery."""

from __future__ import annotations

import ssl
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import ConfigError, load_settings
from app.db import connect, init_db
from app.fixtures import seed
from app.mail.reader import ImapReader, MailReadError
from app.main import create_app
from app.store import create_run, upsert_source


def test_demo_clock_explicit_and_original_sample_unchanged(client):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()
    result = client.get("/api/events").json()
    assert result["total"] == 1
    assert result["items"][0]["start_at"] == "2026-12-02T19:00:00+08:00"
    assert result["demo_reference_at"] == "2026-12-01T00:00:00+08:00"
    assert result["last_sync_at"] is None
    assert client.get("/api/sync/status").json()["demo_reference_at"] == result["demo_reference_at"]


def test_real_mode_uses_actual_clock_and_distinct_default_db(tmp_path, monkeypatch):
    monkeypatch.delenv("CAMPUS_RADAR_DB", raising=False)
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    real = load_settings()
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    fixture = load_settings()
    assert real.db_path != fixture.db_path
    assert real.demo_reference_at is None
    with TestClient(create_app(replace(real, db_path=tmp_path / "real.db"))) as app:
        from app.store import save_events_for_source
        conn = connect(app.app.state.settings.db_path)
        row = upsert_source(
            conn, account="authorised", folder="INBOX", uidvalidity=1, uid=1,
            subject="old", sent_at=None, received_at=None, body_text="old", links=[],
        )
        save_events_for_source(conn, row["source_id"], [
            {"title": "Old", "start_at": "2026-12-02T19:00:00+08:00"}
        ])
        conn.close()
        response = app.get("/api/events").json()
        assert response["total"] == 0
        assert response["demo_reference_at"] is None


def test_shared_path_cannot_switch_modes_or_seed_real_db(tmp_path, monkeypatch):
    path = tmp_path / "protected.db"
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    real = load_settings(path)
    with TestClient(create_app(real)):
        conn = connect(path)
        row = upsert_source(
            conn, account="private-user", folder="INBOX", uidvalidity=1, uid=99,
            subject="private", sent_at=None, received_at=None,
            body_text="PRIVATE_MAIL_SENTINEL", links=[],
        )
        conn.close()
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    fixture = load_settings(path)
    with pytest.raises(ValueError, match="belongs to real mode"):
        with TestClient(create_app(fixture)):
            pass
    with pytest.raises(ValueError, match="belongs to real mode"):
        seed(connect(path))
    with TestClient(create_app(real)) as app:
        assert app.get(f"/api/sources/{row['source_id']}").json()["body_text"] == "PRIVATE_MAIL_SENTINEL"


def test_unmarked_legacy_data_is_not_assumed_fixture_or_real(tmp_path):
    path = tmp_path / "legacy.db"
    conn = connect(path)
    init_db(conn)
    upsert_source(
        conn, account="fixture", folder="fixture", uidvalidity=1, uid=1,
        subject="unknown mode", sent_at=None, received_at=None, body_text="content", links=[],
    )
    with pytest.raises(ValueError, match="unmarked legacy database"):
        init_db(conn, "real")
    conn.close()


def test_restart_marks_abandoned_run_failed_then_new_post_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    for key in ("MAIL_ADDRESS", "MAIL_PASSWORD", "MAIL_LOOKBACK_DAYS", "MAIL_MAX_MESSAGES"):
        monkeypatch.delenv(key, raising=False)
    settings = load_settings(tmp_path / "restart.db")
    with TestClient(create_app(settings)):
        conn = connect(settings.db_path)
        source = upsert_source(
            conn, account="authorized", folder="INBOX", uidvalidity=1, uid=2,
            subject="pending", sent_at=None, received_at=None, body_text="kept", links=[],
        )
        stale_id = create_run(conn, "real")
        conn.close()
    with TestClient(create_app(settings)) as app:
        recovered = app.get("/api/sync/status").json()
        assert recovered["pending_count"] == 1
        assert app.get(f"/api/sources/{source['source_id']}").json()["body_text"] == "kept"
        assert recovered["status"] == "failed"
        assert recovered["job_id"] == stale_id
        assert recovered["error"]["code"] == "SYNC_INTERRUPTED"
        response = app.post("/api/sync")
        assert response.status_code == 202
        assert response.json()["job_id"] != stale_id


def test_imap_tls_checks_chain_and_hostname_before_login(monkeypatch, tmp_path):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    monkeypatch.setenv("MAIL_ADDRESS", "demo@example.invalid")
    monkeypatch.setenv("MAIL_PASSWORD", "LOCAL_PASSWORD_SENTINEL")
    settings = load_settings(tmp_path / "tls.db")
    calls = []

    class FakeIMAP:
        def __init__(self, host, port, *, ssl_context):
            assert host == "imap.exmail.qq.com"
            assert port == 993
            assert ssl_context.verify_mode == ssl.CERT_REQUIRED
            assert ssl_context.check_hostname is True
            calls.append("handshake")

        def login(self, account, password):
            calls.append("login")

        def logout(self):
            pass

    monkeypatch.setattr("app.mail.reader.imaplib.IMAP4_SSL", FakeIMAP)
    with ImapReader(settings):
        pass
    assert calls == ["handshake", "login"]

    def bad_certificate(host, port, *, ssl_context):
        raise ssl.SSLCertVerificationError("sensitive certificate details")

    monkeypatch.setattr("app.mail.reader.imaplib.IMAP4_SSL", bad_certificate)
    with pytest.raises(MailReadError, match="certificate or hostname verification failed") as exc:
        with ImapReader(settings):
            pass
    assert "LOCAL_PASSWORD_SENTINEL" not in str(exc.value)
    assert calls == ["handshake", "login"]


def test_extraction_exception_does_not_expose_secret_in_status_or_source(
    real_client, monkeypatch, capsys
):
    from .test_sync import FakeReader, _message
    from app.extraction_adapter import set_extractor
    import app.sync as sync_module
    import time

    monkeypatch.setattr(sync_module, "ImapReader", FakeReader)
    FakeReader.messages = [_message()]
    FakeReader.error = None
    sentinel = "SECRET_MAIL_AND_PASSWORD_SENTINEL"

    def fail(_mail):
        raise RuntimeError(sentinel)

    set_extractor(fail)
    assert real_client.post("/api/sync").status_code == 202
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = real_client.get("/api/sync/status").json()
        if status["status"] != "running":
            break
        time.sleep(0.02)
    assert status["status"] == "failed"
    conn = connect(real_client.app.state.settings.db_path)
    row = conn.execute("SELECT source_id, extract_error FROM sources LIMIT 1").fetchone()
    assert row is not None
    assert sentinel not in row["extract_error"]
    assert sentinel not in str(status)
    assert sentinel not in str(real_client.get(f"/api/sources/{row['source_id']}").json())
    conn.close()
    output = capsys.readouterr()
    assert sentinel not in output.out + output.err


def test_fixture_reader_cannot_connect_to_real_mail(monkeypatch, tmp_path):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    monkeypatch.setenv("MAIL_ADDRESS", "demo@example.invalid")
    monkeypatch.setenv("MAIL_PASSWORD", "local-password")
    settings = load_settings(tmp_path / "fixture.db")

    def forbidden(*args, **kwargs):
        raise AssertionError("fixture mode attempted an IMAP connection")

    monkeypatch.setattr("app.mail.reader.imaplib.IMAP4_SSL", forbidden)
    with pytest.raises(MailReadError, match="fixture mode"):
        with ImapReader(settings):
            pass


@pytest.mark.parametrize("name,value", [
    ("MAIL_LOOKBACK_DAYS", "0"), ("MAIL_LOOKBACK_DAYS", "-5"),
    ("MAIL_MAX_MESSAGES", "0"), ("MAIL_MAX_MESSAGES", "-20"),
])
def test_invalid_scan_bounds_fail_before_connection(monkeypatch, tmp_path, name, value):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "real")
    monkeypatch.setenv("MAIL_ADDRESS", "demo@example.invalid")
    monkeypatch.setenv("MAIL_PASSWORD", "local-password")
    monkeypatch.setenv("MAIL_LOOKBACK_DAYS", "7")
    monkeypatch.setenv("MAIL_MAX_MESSAGES", "20")
    monkeypatch.setenv(name, value)
    settings = load_settings(tmp_path / "bounds.db")
    with pytest.raises(ConfigError, match="must be positive"):
        settings.require_mail_settings()
