"""HTTP surface for reminders and the notification centre."""

from __future__ import annotations

from app.db import connect
from app.fixtures import seed
from app.reminders import add_notification


ITEM_ID = "item_legacy_fixture-event-001"


def _seed(client) -> None:
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()


def _payload(**overrides):
    payload = {
        "item_id": ITEM_ID,
        "item_revision": 1,
        "channel": "in_app",
        "due_at": "2026-12-01T23:30:00+08:00",
    }
    payload.update(overrides)
    return payload


def test_create_is_idempotent_and_listed(client):
    _seed(client)
    first = client.post("/api/reminders", json=_payload())
    assert first.status_code == 201
    second = client.post("/api/reminders", json=_payload())
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["delivery_status"] == "unknown"

    listed = client.get("/api/reminders", params={"item_id": ITEM_ID}).json()
    assert [row["id"] for row in listed["items"]] == [first.json()["id"]]
    assert client.get("/api/reminders", params={"status": "bogus"}).status_code == 422


def test_reminder_validation_and_conflicts(client):
    _seed(client)
    assert client.post("/api/reminders", json=_payload(item_revision=2)).status_code == 409
    assert client.post("/api/reminders", json=_payload(channel="sms")).status_code == 422
    assert client.post("/api/reminders", json=_payload(due_at="2026-12-01")).status_code == 422
    assert client.post("/api/reminders", json=_payload(item_id="missing")).status_code == 422
    assert client.post("/api/reminders", json=_payload(extra=1)).status_code == 422


def test_cancel_reminder_status_codes(client):
    _seed(client)
    reminder_id = client.post("/api/reminders", json=_payload()).json()["id"]
    assert client.delete(f"/api/reminders/{reminder_id}").status_code == 204
    assert client.delete(f"/api/reminders/{reminder_id}").status_code == 409
    assert client.delete("/api/reminders/rem_missing").status_code == 404


def test_notification_centre_round_trip(client):
    _seed(client)
    conn = connect(client.app.state.settings.db_path)
    created = add_notification(conn, kind="reminder", title="讲座提醒", body="今晚 19:00", item_id=ITEM_ID)
    conn.close()

    listing = client.get("/api/notifications").json()
    assert listing["total"] == 1
    assert client.get("/api/notifications", params={"unread_only": True}).json()["total"] == 1

    read = client.patch(f"/api/notifications/{created['id']}/read")
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    assert client.get("/api/notifications", params={"unread_only": True}).json()["total"] == 0
    assert client.patch("/api/notifications/ntf_missing/read").status_code == 404


def test_capabilities_advertise_notifications_only(client):
    features = client.get("/api/capabilities").json()["features"]
    assert features["notifications"] == "ready"
    assert features["email_push"] == "not_implemented"
    assert features["web_push"] == "not_implemented"
