"""Reminder e-mail: configuration, verified TLS, dispatch wiring (no real SMTP)."""

from __future__ import annotations

import smtplib
import ssl
from dataclasses import replace

import pytest

from app.config import load_settings
from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.mail.sender import MailSendError, make_transport, smtp_send
from app.reminders import create_reminder, dispatch_due, list_reminders, make_email_handler
from app.store import upsert_source


def _fixture(tmp_path):
    conn = connect(tmp_path / "email.db")
    init_db(conn, "fixture")
    row = upsert_source(
        conn, account="demo@example.com", folder="INBOX", uidvalidity=1, uid=11,
        subject="合成通知", sent_at="2026-12-01T09:00:00+08:00",
        received_at="2026-12-01T09:01:00+08:00",
        body_text="讲座 2026年12月5日19:00 在大礼堂。", links=[],
    )
    source_id = row["source_id"]
    save_items_for_source(conn, source_id, [{
        "kind": "activity", "relevance": "opportunity", "title": "合成讲座",
        "summary": "", "category": "讲座",
        "start_at": "2026-12-05T19:00:00+08:00", "end_at": None,
        "due_at": None, "venue": "大礼堂", "eligibility_text": None,
        "action_url": None, "review_status": "ready", "review_reasons": [],
        "evidence": [{"source_id": source_id, "field": "start_at", "quote": "2026年12月5日19:00"}],
        "change_info": None,
    }])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]
    return conn, item_id


def _settings(tmp_path, **overrides):
    base = replace(
        load_settings(tmp_path / "cfg.db"),
        smtp_host="smtp.example.invalid", smtp_port=465,
        smtp_user="bot@example.invalid", smtp_password="SECRET_SENTINEL",
        smtp_from="bot@example.invalid", smtp_to="student@example.invalid",
    )
    return replace(base, **overrides)


def test_email_ready_requires_every_field(tmp_path):
    assert _settings(tmp_path).email_ready() is True
    assert _settings(tmp_path, smtp_password=None).email_ready() is False
    assert _settings(tmp_path, smtp_to=None).email_ready() is False
    with pytest.raises(MailSendError):
        make_transport(_settings(tmp_path, smtp_host=None))
    with pytest.raises(MailSendError):
        smtp_send(_settings(tmp_path, smtp_host=None), "主题", "正文")


def test_smtp_uses_verified_tls_and_never_leaks_secrets(tmp_path, monkeypatch):
    captured = {}

    class FakeSMTP:
        def __init__(self, host, port, context=None, timeout=None):
            captured["host"], captured["port"] = host, port
            captured["context"] = context

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def login(self, user, password):
            captured["login"] = (user, password)

        def send_message(self, message):
            captured["subject"] = message["Subject"]
            captured["to"] = message["To"]

    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTP)
    smtp_send(_settings(tmp_path), "事项提醒", "到点了")

    context = captured["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert captured["subject"] == "事项提醒"
    assert captured["to"] == "student@example.invalid"


def test_smtp_failure_hides_credentials(tmp_path, monkeypatch):
    class BrokenSMTP:
        def __init__(self, *args, **kwargs):
            raise OSError("connection refused")

    monkeypatch.setattr("smtplib.SMTP_SSL", BrokenSMTP)
    with pytest.raises(MailSendError) as excinfo:
        smtp_send(_settings(tmp_path), "主题", "正文")
    assert "SECRET_SENTINEL" not in str(excinfo.value)
    assert "OSError" in str(excinfo.value)


def test_email_reminder_is_submitted_but_delivery_stays_unknown(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, {"item_id": item_id, "item_revision": 1,
                           "channel": "email", "due_at": "2026-12-05T18:00:00+08:00"})
    sent = []
    handler = make_email_handler(lambda subject, body: sent.append((subject, body)))

    result = dispatch_due(conn, handlers={"email": handler})
    assert result == {"claimed": 1, "delivered": 1, "failed": 0}
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "submitted"
    assert reminder["delivery_status"] == "unknown"  # SMTP acceptance is not proof of reading
    assert reminder["attempts"] == 1
    assert sent and sent[0][0] == "事项提醒"
    conn.close()


def test_email_failure_is_retried(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, {"item_id": item_id, "item_revision": 1,
                           "channel": "email", "due_at": "2026-12-05T18:00:00+08:00"})

    def boom(_subject, _body):
        raise MailSendError("SMTP delivery failed (OSError)")

    assert dispatch_due(conn, handlers={"email": make_email_handler(boom)}) == {
        "claimed": 1, "delivered": 0, "failed": 1,
    }
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "pending" and reminder["attempts"] == 1
    assert "SECRET" not in (reminder["last_error"] or "")
    conn.close()


@pytest.mark.parametrize(
    "error, expected_type",
    [
        (smtplib.SMTPDataError(421, b"4.7.0 Too many messages"), "SMTPDataError"),
        (smtplib.SMTPDataError(450, b"4.2.0 Try later"), "SMTPDataError"),
        (smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed"), "SMTPAuthenticationError"),
    ],
)
def test_smtp_rate_limit_and_auth_errors_are_sanitized(tmp_path, monkeypatch, error, expected_type):
    class FailingSMTP:
        def __init__(self, *args, **kwargs):
            raise error

    monkeypatch.setattr("smtplib.SMTP_SSL", FailingSMTP)
    with pytest.raises(MailSendError) as excinfo:
        smtp_send(_settings(tmp_path), "主题", "正文")
    message = str(excinfo.value)
    assert expected_type in message
    assert "SECRET_SENTINEL" not in message
    assert "Too many messages" not in message
    assert "Try later" not in message
    assert "Authentication failed" not in message


def test_smtp_rate_limit_failure_backs_off_without_leaking_server_reply(tmp_path, monkeypatch):
    class RateLimitedSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def login(self, user, password):
            pass

        def send_message(self, message):
            raise smtplib.SMTPDataError(421, b"4.7.0 Too many messages")

    monkeypatch.setattr("smtplib.SMTP_SSL", RateLimitedSMTP)
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, {
        "item_id": item_id, "item_revision": 1, "channel": "email",
        "due_at": "2026-12-05T18:00:00+08:00",
    })
    handler = make_email_handler(make_transport(_settings(tmp_path)))

    assert dispatch_due(conn, handlers={"email": handler}) == {
        "claimed": 1, "delivered": 0, "failed": 1,
    }
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "pending" and reminder["attempts"] == 1
    assert "SMTPDataError" in (reminder["last_error"] or "")
    assert "Too many messages" not in (reminder["last_error"] or "")
    # The 421 failure enters the normal backoff window; no immediate retry.
    assert dispatch_due(conn, handlers={"email": handler}) == {
        "claimed": 0, "delivered": 0, "failed": 0,
    }
    conn.close()
