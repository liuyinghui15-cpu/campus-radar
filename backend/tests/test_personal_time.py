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


def _personal(client, title="图书馆"):
    return client.post("/api/schedule", json={
        "entry_type": "personal", "title": title,
        "start_at": "2026-12-10T19:00:00+08:00", "end_at": "2026-12-10T21:00:00+08:00",
    }).json()["entry"]


def test_patch_updates_title_and_time_without_changing_id(client):
    entry = _personal(client)
    renamed = client.patch(f"/api/schedule/{entry['id']}", json={"title": "自习"})
    assert renamed.status_code == 200
    assert renamed.json()["id"] == entry["id"]
    assert renamed.json()["title"] == "自习"

    moved = client.patch(f"/api/schedule/{entry['id']}", json={
        "start_at": "2026-12-11T09:00:00+08:00", "end_at": "2026-12-11T11:00:00+08:00",
    })
    assert moved.status_code == 200
    assert moved.json()["start_at"] == "2026-12-11T09:00:00+08:00"
    assert moved.json()["end_at"] == "2026-12-11T11:00:00+08:00"


def test_patch_rejects_unknown_fields_status_and_missing_entry(client):
    entry = _personal(client)
    assert client.patch(f"/api/schedule/{entry['id']}", json={"entry_type": "course"}).status_code == 422
    assert client.patch(f"/api/schedule/{entry['id']}", json={"status": "done"}).status_code == 422
    assert client.patch(f"/api/schedule/{entry['id']}", json={
        "start_at": "2026-12-11T11:00:00+08:00", "end_at": "2026-12-11T09:00:00+08:00",
    }).status_code == 422
    assert client.patch("/api/schedule/sch_missing", json={"title": "x"}).status_code == 404


def test_confirming_with_stale_item_revision_is_409(client):
    from app.db import connect
    from app.fixtures import seed

    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()
    entry = client.post("/api/schedule", json={
        "entry_type": "accepted_item", "title": "参加讲座",
        "item_id": "item_legacy_fixture-event-001", "item_revision": 1,
        "start_at": "2026-12-02T19:00:00+08:00", "end_at": "2026-12-02T20:30:00+08:00",
    }).json()["entry"]

    assert client.patch(f"/api/schedule/{entry['id']}", json={
        "item_revision": 2,
        "start_at": "2026-12-03T19:00:00+08:00",
        "end_at": "2026-12-03T20:30:00+08:00",
    }).status_code == 409
    ok = client.patch(f"/api/schedule/{entry['id']}", json={"item_revision": 1})
    assert ok.status_code == 200


def test_confirming_a_new_revision_persists_it_on_the_entry(client):
    from app.db import connect
    from app.fixtures import seed

    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    entry = client.post("/api/schedule", json={
        "entry_type": "accepted_item", "title": "参加讲座",
        "item_id": "item_legacy_fixture-event-001", "item_revision": 1,
        "start_at": "2026-12-02T19:00:00+08:00", "end_at": "2026-12-02T20:30:00+08:00",
    }).json()["entry"]
    assert entry["item_revision"] == 1

    # A second extraction bumps the item revision; the user confirms it.
    conn.execute("UPDATE items SET revision = 2 WHERE id = 'item_legacy_fixture-event-001'")
    conn.commit()
    conn.close()

    confirmed = client.patch(f"/api/schedule/{entry['id']}", json={
        "item_revision": 2,
        "start_at": "2026-12-04T19:00:00+08:00",
        "end_at": "2026-12-04T20:30:00+08:00",
    })
    assert confirmed.status_code == 200
    assert confirmed.json()["item_revision"] == 2
    listed = client.get("/api/schedule").json()["items"]
    assert listed[0]["item_revision"] == 2


def test_reschedule_and_delete_cancel_pending_reminders(client):
    from app.db import connect

    conn = connect(client.app.state.settings.db_path)
    # The reminders table ships with the B3 branch. Reuse the real one when it is
    # present so this test does not depend on a stub with a different shape.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reminders (
               id TEXT PRIMARY KEY, item_id TEXT, schedule_id TEXT, item_revision INTEGER,
               channel TEXT, due_at TEXT, due_ts REAL, status TEXT, delivery_status TEXT,
               attempts INTEGER DEFAULT 0, next_attempt_at TEXT, last_error TEXT,
               idempotency_key TEXT, created_at TEXT, updated_at TEXT)"""
    )
    entry = _personal(client)
    conn.executemany(
        """INSERT INTO reminders (id, item_id, schedule_id, item_revision, channel, due_at,
                                  due_ts, status, delivery_status, attempts, idempotency_key,
                                  created_at, updated_at)
           VALUES (?, ?, ?, 1, 'in_app', '2026-12-10T18:00:00+08:00', 0, ?, 'unknown', 0, ?, 'now', 'now')""",
        [
            ("rem_1", "item_x", entry["id"], "pending", "key_1"),
            ("rem_2", "item_x", entry["id"], "submitted", "key_2"),
        ],
    )
    conn.commit()

    client.patch(f"/api/schedule/{entry['id']}", json={
        "start_at": "2026-12-12T19:00:00+08:00", "end_at": "2026-12-12T21:00:00+08:00",
    })
    statuses = dict(conn.execute("SELECT id, status FROM reminders").fetchall())
    assert statuses == {"rem_1": "cancelled", "rem_2": "submitted"}

    conn.execute("UPDATE reminders SET status = 'pending' WHERE id = 'rem_1'")
    conn.commit()
    assert client.delete(f"/api/schedule/{entry['id']}").status_code == 204
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_1'").fetchone()[0] == "cancelled"
    assert client.get("/api/schedule").json()["items"] == []
    assert client.delete(f"/api/schedule/{entry['id']}").status_code == 204
    assert client.delete("/api/schedule/sch_missing").status_code == 404
    conn.close()


def test_equivalent_instants_in_another_offset_are_not_a_reschedule(client):
    """19:00+08:00 and 11:00Z are the same moment; reminders must survive."""
    from app.db import connect

    conn = connect(client.app.state.settings.db_path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reminders (
               id TEXT PRIMARY KEY, item_id TEXT, schedule_id TEXT, item_revision INTEGER,
               channel TEXT, due_at TEXT, due_ts REAL, status TEXT, delivery_status TEXT,
               attempts INTEGER DEFAULT 0, next_attempt_at TEXT, last_error TEXT,
               idempotency_key TEXT, created_at TEXT, updated_at TEXT)"""
    )
    entry = _personal(client)
    conn.execute(
        """INSERT INTO reminders (id, item_id, schedule_id, item_revision, channel, due_at,
                                  due_ts, status, delivery_status, attempts, idempotency_key,
                                  created_at, updated_at)
           VALUES ('rem_eq', 'item_x', ?, 1, 'in_app', '2026-12-10T18:00:00+08:00', 0,
                   'pending', 'unknown', 0, 'key_eq', 'now', 'now')""",
        (entry["id"],),
    )
    conn.commit()

    response = client.patch(f"/api/schedule/{entry['id']}", json={
        "start_at": "2026-12-10T11:00:00Z", "end_at": "2026-12-10T13:00:00Z",
    })
    assert response.status_code == 200
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_eq'").fetchone()[0] == "pending"
    conn.close()


def test_confirming_new_revision_cancels_only_stale_pending_reminders(client):
    from app.db import connect
    from app.fixtures import seed

    path = client.app.state.settings.db_path
    bootstrap = connect(path)
    seed(bootstrap)
    bootstrap.close()
    entry = client.post("/api/schedule", json={
        "entry_type": "accepted_item", "title": "参加讲座",
        "item_id": "item_legacy_fixture-event-001", "item_revision": 1,
        "start_at": "2026-12-02T19:00:00+08:00", "end_at": "2026-12-02T20:30:00+08:00",
    }).json()["entry"]

    conn = connect(path)
    # A re-extraction bumps the item; the old entry still says revision 1.
    conn.execute("UPDATE items SET revision = 2 WHERE id = 'item_legacy_fixture-event-001'")
    conn.executemany(
        """INSERT INTO reminders (id, item_id, schedule_id, item_revision, channel, due_at,
                                  due_ts, status, delivery_status, attempts, idempotency_key,
                                  created_at, updated_at)
           VALUES (?, 'item_legacy_fixture-event-001', ?, ?, 'in_app',
                   '2026-12-10T18:00:00+08:00', 0, ?, 'unknown', 0, ?, 'now', 'now')""",
        [
            ("rem_old", entry["id"], 1, "pending", "key_old"),
            ("rem_new", entry["id"], 2, "pending", "key_new"),
            ("rem_done", entry["id"], 1, "submitted", "key_done"),
        ],
    )
    conn.commit()

    # Renaming alone keeps every reminder, including the old revision's.
    renamed = client.patch(f"/api/schedule/{entry['id']}", json={"title": "参加讲座（已改名）"})
    assert renamed.status_code == 200
    assert renamed.json()["item_revision"] == 1
    statuses = dict(conn.execute("SELECT id, status FROM reminders").fetchall())
    assert statuses == {"rem_old": "pending", "rem_new": "pending", "rem_done": "submitted"}

    # Confirming only the new revision (same time) must retire the old revision's
    # unsent reminder; the submitted one and the new revision's reminder stay.
    confirmed = client.patch(f"/api/schedule/{entry['id']}", json={"item_revision": 2})
    assert confirmed.status_code == 200
    assert confirmed.json()["item_revision"] == 2
    statuses = dict(conn.execute("SELECT id, status FROM reminders").fetchall())
    assert statuses == {"rem_old": "cancelled", "rem_new": "pending", "rem_done": "submitted"}

    # Re-confirming the revision already on the entry changes nothing.
    again = client.patch(f"/api/schedule/{entry['id']}", json={"item_revision": 2})
    assert again.status_code == 200
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_new'").fetchone()[0] == "pending"
    conn.close()
