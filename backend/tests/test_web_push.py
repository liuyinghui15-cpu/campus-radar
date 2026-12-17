"""Web Push: subscription API, validation, payload and dispatch semantics."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.db import connect, init_db
from app.fixtures import seed
from app.main import create_app
from app.reminders import create_reminder, dispatch_due, list_notifications, list_reminders
from app.web_push import (
    PushSubscriptionError,
    SubscriptionGone,
    WebPushError,
    delete_subscription,
    has_active_subscription,
    make_web_push_handler,
    push_ready,
    upsert_subscription,
)

ENDPOINT_A = "https://push.example.invalid/sub-a"
ENDPOINT_B = "https://push.example.invalid/sub-b"


def _subscription(endpoint=ENDPOINT_A, p256dh="p256dh-key", auth="auth-key", expires=None):
    return {
        "endpoint": endpoint,
        "expirationTime": expires,
        "keys": {"p256dh": p256dh, "auth": auth},
    }


@pytest.fixture
def push_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    for name in (
        "CAMPUS_RADAR_VAPID_PUBLIC_KEY",
        "CAMPUS_RADAR_VAPID_PRIVATE_KEY",
        "CAMPUS_RADAR_VAPID_SUBJECT",
    ):
        monkeypatch.delenv(name, raising=False)
    return replace(
        load_settings(tmp_path / "push.db"),
        vapid_public_key="PUBLIC_KEY_SENTINEL",
        vapid_private_key="PRIVATE_KEY_SENTINEL",
        vapid_subject="mailto:push@example.invalid",
        push_ttl_seconds=1234,
    )


def _configured_client(push_settings, monkeypatch):
    monkeypatch.setattr("app.web_push.dependency_available", lambda: True)
    return TestClient(create_app(push_settings))


def _conn(push_settings):
    conn = connect(push_settings.db_path)
    init_db(conn, "fixture")
    seed(conn)
    return conn


def _reminder(conn, channel="web_push"):
    item = conn.execute("SELECT id, revision FROM items ORDER BY id LIMIT 1").fetchone()
    reminder, _ = create_reminder(conn, {
        "item_id": item["id"],
        "item_revision": item["revision"],
        "channel": channel,
        "due_at": "2026-11-01T00:00:00+08:00",
    })
    return reminder


def test_web_push_requires_config_and_dependency(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    for name in (
        "CAMPUS_RADAR_VAPID_PUBLIC_KEY",
        "CAMPUS_RADAR_VAPID_PRIVATE_KEY",
        "CAMPUS_RADAR_VAPID_SUBJECT",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = load_settings(tmp_path / "off.db")
    assert settings.push_configured() is False
    assert push_ready(settings) is False
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/capabilities").json()["features"]["web_push"] == "unavailable"
        response = client.get("/api/web-push/config")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "PUSH_NOT_CONFIGURED"
        response = client.post("/api/web-push/subscriptions", json=_subscription())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "PUSH_NOT_CONFIGURED"


def test_subscription_api_roundtrip_and_privacy(push_settings, monkeypatch):
    with _configured_client(push_settings, monkeypatch) as client:
        features = client.get("/api/capabilities").json()["features"]
        assert features["web_push"] == "ready"
        config = client.get("/api/web-push/config")
        assert config.status_code == 200
        assert config.json() == {"public_key": "PUBLIC_KEY_SENTINEL"}
        assert "PRIVATE_KEY_SENTINEL" not in config.text

        created = client.post("/api/web-push/subscriptions", json=_subscription())
        assert created.status_code == 201
        assert "PRIVATE_KEY_SENTINEL" not in created.text
        assert ENDPOINT_A not in created.text
        assert "p256dh-key" not in created.text and "auth-key" not in created.text
        subscription = created.json()["subscription"]
        assert subscription["id"].startswith("sub_")
        assert subscription["status"] == "active"

        duplicate = client.post("/api/web-push/subscriptions", json=_subscription(p256dh="p256dh-new"))
        assert duplicate.status_code == 200
        assert duplicate.json()["subscription"]["id"] == subscription["id"]
        listed = client.get("/api/web-push/subscriptions").json()
        assert listed["total"] == 1
        assert listed["items"][0]["id"] == subscription["id"]
        assert ENDPOINT_A not in json.dumps(listed)
        assert "p256dh-key" not in json.dumps(listed)

        assert client.delete(f"/api/web-push/subscriptions/{subscription['id']}").status_code == 204
        assert client.delete(f"/api/web-push/subscriptions/{subscription['id']}").status_code == 204
        assert client.get("/api/web-push/subscriptions").json()["total"] == 0


def test_invalid_subscriptions_are_rejected_without_echoing_secrets(push_settings, monkeypatch):
    bad_payloads = [
        {**_subscription(endpoint="http://push.example.invalid/SECRET-ENDPOINT"), "keys": {"p256dh": "p", "auth": "a"}},
        {**_subscription(endpoint="https://user:SECRET-PASSWORD@push.example.invalid/sub"), "keys": {"p256dh": "p", "auth": "a"}},
        {**_subscription(endpoint=ENDPOINT_A + "#SECRET-FRAGMENT"), "keys": {"p256dh": "p", "auth": "a"}},
        {**_subscription(), "keys": {"p256dh": "SECRET-BAD-KEY!", "auth": "a"}},
        {**_subscription(), "keys": {"p256dh": "p"}},
        {**_subscription(), "expirationTime": "later"},
        {**_subscription(), "unknown": "SECRET-EXTRA"},
    ]
    with _configured_client(push_settings, monkeypatch) as client:
        for payload in bad_payloads:
            response = client.post("/api/web-push/subscriptions", json=payload)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "INVALID_PUSH_SUBSCRIPTION"
            assert "SECRET" not in response.text


def test_push_ready_and_active_subscription_gate(push_settings, monkeypatch):
    assert push_ready(push_settings) is True
    monkeypatch.setattr("app.web_push.dependency_available", lambda: False)
    assert push_ready(push_settings) is False
    monkeypatch.setattr("app.web_push.dependency_available", lambda: True)
    conn = _conn(push_settings)
    assert has_active_subscription(conn) is False
    subscription, created = upsert_subscription(conn, _subscription())
    assert created is True and has_active_subscription(conn) is True
    delete_subscription(conn, subscription["id"])
    assert has_active_subscription(conn) is False
    conn.close()


def test_web_push_dispatch_payload_and_unknown_delivery(push_settings):
    conn = _conn(push_settings)
    subscription, _ = upsert_subscription(conn, _subscription())
    reminder = _reminder(conn)
    calls = []

    def send(sub, payload, settings):
        calls.append((sub, payload, settings))

    result = dispatch_due(
        conn, now="2099-01-01T00:00:00+08:00",
        handlers={"web_push": make_web_push_handler(push_settings, send=send)},
    )
    assert result == {"claimed": 1, "delivered": 1, "failed": 0}
    row = list_reminders(conn, item_id=reminder["item_id"])[0]
    assert row["status"] == "submitted"
    assert row["delivery_status"] == "unknown"
    assert row["attempts"] == 1
    assert row["last_error"] is None
    assert list_notifications(conn) == []
    assert len(calls) == 1
    assert calls[0][0]["id"] == subscription["id"]
    payload = json.loads(calls[0][1])
    assert payload["tag"] == f"reminder-{reminder['id']}"
    assert payload["url"] == f"/#inbox/{reminder['item_id']}"
    assert payload["data"] == {
        "kind": "reminder", "reminder_id": reminder["id"], "item_id": reminder["item_id"],
    }
    assert "title" in payload and "body" in payload
    assert "PRIVATE_KEY_SENTINEL" not in calls[0][1]
    stored = conn.execute("SELECT * FROM web_push_subscriptions WHERE id = ?", (subscription["id"],)).fetchone()
    assert stored["last_success_at"] is not None
    assert stored["failure_count"] == 0
    conn.close()


def test_web_push_partial_gone_and_partial_success(push_settings):
    conn = _conn(push_settings)
    sub_a, _ = upsert_subscription(conn, _subscription(ENDPOINT_A))
    sub_b, _ = upsert_subscription(conn, _subscription(ENDPOINT_B))
    _reminder(conn)

    def send(sub, payload, settings):
        if sub["endpoint"] == ENDPOINT_A:
            raise SubscriptionGone("gone")

    result = dispatch_due(
        conn, now="2099-01-01T00:00:00+08:00",
        handlers={"web_push": make_web_push_handler(push_settings, send=send)},
    )
    assert result == {"claimed": 1, "delivered": 1, "failed": 0}
    row = list_reminders(conn)[0]
    assert row["status"] == "submitted" and row["delivery_status"] == "unknown"
    a = conn.execute("SELECT * FROM web_push_subscriptions WHERE id = ?", (sub_a["id"],)).fetchone()
    b = conn.execute("SELECT * FROM web_push_subscriptions WHERE id = ?", (sub_b["id"],)).fetchone()
    assert a["status"] == "invalid" and a["last_failure_at"] is not None
    assert b["status"] == "active" and b["last_success_at"] is not None
    assert list_notifications(conn) == []
    conn.close()


def test_web_push_all_fail_retries_then_failed_without_leaking(push_settings):
    conn = _conn(push_settings)
    subscription, _ = upsert_subscription(conn, _subscription())
    _reminder(conn)

    def send(sub, payload, settings):
        raise RuntimeError(
            "SECRET " + sub["endpoint"] + " " + sub["p256dh"] + " " + sub["auth"]
        )

    handler = make_web_push_handler(push_settings, send=send)
    for _ in range(5):
        dispatch_due(conn, now="2099-01-01T00:00:00+08:00", handlers={"web_push": handler})
    row = list_reminders(conn)[0]
    assert row["status"] == "failed"
    assert row["attempts"] == 5
    assert row["delivery_status"] == "unknown"
    assert "WebPushError" in row["last_error"]
    assert "SECRET" not in row["last_error"]
    assert "push.example.invalid" not in row["last_error"]
    stored = conn.execute("SELECT * FROM web_push_subscriptions WHERE id = ?", (subscription["id"],)).fetchone()
    assert stored["status"] == "active"
    assert stored["failure_count"] == 5
    assert list_notifications(conn) == []
    conn.close()


def test_handler_requires_an_active_subscription(push_settings):
    conn = _conn(push_settings)
    reminder = _reminder(conn)
    with pytest.raises(WebPushError, match="no active push subscription"):
        make_web_push_handler(push_settings, send=lambda *_args: None)(conn, reminder)
    conn.close()


def test_subscription_validation_direct():
    with pytest.raises(PushSubscriptionError, match="https"):
        upsert_subscription(None, _subscription(endpoint="http://example.invalid/sub"))
    with pytest.raises(PushSubscriptionError, match="exactly"):
        upsert_subscription(None, {"endpoint": ENDPOINT_A, "keys": {"p256dh": "p", "auth": "a"}})


def test_expired_subscription_does_not_enable_dispatch_or_consume_attempts(push_settings):
    from app.web_push import list_subscriptions

    conn = _conn(push_settings)
    subscription, _ = upsert_subscription(conn, _subscription(expires=1))
    reminder = _reminder(conn)
    assert has_active_subscription(conn) is False
    expired = list_subscriptions(conn)[0]
    assert expired['id'] == subscription['id'] and expired['status'] == 'invalid'
    assert expired['failure_count'] == 0 and expired['last_failure_at'] is None
    result = dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={})
    assert result['claimed'] == 0
    row = list_reminders(conn)[0]
    assert row['id'] == reminder['id'] and row['attempts'] == 0 and row['status'] == 'pending'
    conn.close()


def test_revoked_subscription_is_rechecked_between_device_sends(push_settings):
    conn = _conn(push_settings)
    upsert_subscription(conn, _subscription(ENDPOINT_A))
    upsert_subscription(conn, _subscription(ENDPOINT_B))
    reminder = _reminder(conn)
    devices = conn.execute('SELECT id FROM web_push_subscriptions ORDER BY id').fetchall()
    other = connect(push_settings.db_path)
    calls = []

    def send(sub, _payload, _settings):
        calls.append(sub['id'])
        delete_subscription(other, devices[1]['id'])

    handler = make_web_push_handler(push_settings, send=send)
    result = dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={'web_push': handler})
    assert result == {'claimed': 1, 'delivered': 1, 'failed': 0}
    assert calls == [devices[0]['id']]
    assert dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={'web_push': handler})['claimed'] == 0
    assert calls == [devices[0]['id']]
    row = list_reminders(conn)[0]
    assert row['id'] == reminder['id'] and row['status'] == 'submitted'
    assert row['attempts'] == 1 and row['delivery_status'] == 'unknown'
    other.close()
    conn.close()


@pytest.mark.parametrize('status', [404, 410, 429, 500])
def test_push_service_error_translation_and_privacy(push_settings, monkeypatch, status):
    import pywebpush
    from app.web_push import _default_sender

    class Response:
        status_code = status

    def send(**_kwargs):
        raise pywebpush.WebPushException('SECRET-ENDPOINT-AND-KEYS', response=Response())

    monkeypatch.setattr(pywebpush, 'webpush', send)
    expected = SubscriptionGone if status in (404, 410) else WebPushError
    with pytest.raises(expected) as caught:
        _default_sender(push_settings)({'endpoint': ENDPOINT_A, 'p256dh': 'SECRET-KEY', 'auth': 'SECRET-AUTH'}, '{}', push_settings)
    assert 'SECRET' not in str(caught.value)


def test_all_gone_stops_claiming_until_new_subscription(push_settings):
    conn = _conn(push_settings)
    upsert_subscription(conn, _subscription())
    _reminder(conn)

    def gone(*_args):
        raise SubscriptionGone('synthetic gone')

    dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={'web_push': make_web_push_handler(push_settings, gone)})
    assert not has_active_subscription(conn)
    assert list_reminders(conn)[0]['attempts'] == 1
    assert dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={})['claimed'] == 0
    upsert_subscription(conn, _subscription(ENDPOINT_B))
    calls = []
    handler = make_web_push_handler(push_settings, lambda *_args: calls.append(1))
    assert dispatch_due(conn, now='2099-01-01T00:00:00+08:00', handlers={'web_push': handler})['delivered'] == 1
    assert calls == [1] and list_reminders(conn)[0]['attempts'] == 2
    conn.close()
