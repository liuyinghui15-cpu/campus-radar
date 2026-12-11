"""B2 preferences and personal schedule contract checks."""

from __future__ import annotations


def test_preferences_default_patch_and_invalid_values(client):
    default = client.get("/api/preferences")
    assert default.status_code == 200
    assert default.json()["timezone"] == "Asia/Shanghai"
    updated = client.patch("/api/preferences", json={"interests": ["摄影"], "commute_buffer_minutes": 20})
    assert updated.status_code == 200
    assert updated.json()["interests"] == ["摄影"]
    assert updated.json()["commute_buffer_minutes"] == 20
    bad = client.patch("/api/preferences", json={"timezone": "Not/AZone"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_PERSONAL_TIME"


def test_manual_schedule_requires_explicit_interval_and_filters_overlap(client):
    created = client.post("/api/schedule", json={
        "entry_type": "personal", "title": "图书馆学习",
        "start_at": "2026-12-10T19:00:00+08:00", "end_at": "2026-12-10T21:00:00+08:00",
    })
    assert created.status_code == 201
    entry = created.json()["entry"]
    assert entry["item_id"] is None and entry["status"] == "confirmed"
    listed = client.get("/api/schedule", params={"from": "2026-12-10T20:00:00+08:00", "to": "2026-12-10T22:00:00+08:00"})
    assert [x["id"] for x in listed.json()["items"]] == [entry["id"]]
    bad = client.post("/api/schedule", json={
        "entry_type": "personal", "title": "bad", "start_at": "2026-12-10T10:00:00", "end_at": "2026-12-10T11:00:00+08:00",
    })
    assert bad.status_code == 422
    assert client.post("/api/schedule", json={
        "entry_type": "personal", "title": "bad", "start_at": "2026-12-10T10:00:00+08:00", "end_at": "2026-12-10T11:00:00+08:00", "reminders": [{"channel": "in_app"}]
    }).status_code == 422


def test_accepted_item_requires_current_revision(client):
    from app.db import connect
    from app.fixtures import seed
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()
    payload = {"entry_type": "accepted_item", "title": "参加讲座", "item_id": "item_legacy_fixture-event-001", "item_revision": 1,
               "start_at": "2026-12-02T19:00:00+08:00", "end_at": "2026-12-02T20:30:00+08:00"}
    response = client.post("/api/schedule", json=payload)
    assert response.status_code == 201
    stale = {**payload, "item_revision": 2}
    assert client.post("/api/schedule", json=stale).status_code == 409
