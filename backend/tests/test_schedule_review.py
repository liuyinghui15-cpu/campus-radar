"""PR #7 review regressions: inactive items and concurrent version updates."""

from __future__ import annotations

import threading

import pytest

from app.db import connect
from app.fixtures import seed
from app.personal_time import ConflictError, create_schedule


ITEM_ID = "item_legacy_fixture-event-001"


def _payload() -> dict:
    return {
        "entry_type": "accepted_item", "title": "参加讲座", "item_id": ITEM_ID,
        "item_revision": 1, "start_at": "2026-12-02T19:00:00+08:00",
        "end_at": "2026-12-02T20:30:00+08:00",
    }


@pytest.mark.parametrize("state", ["cancelled", "ended", "unknown"])
def test_inactive_activity_cannot_be_confirmed(client, state):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.execute("UPDATE items SET lifecycle_status = ? WHERE id = ?", (state, ITEM_ID))
    conn.commit()
    conn.close()
    response = client.post("/api/schedule", json=_payload())
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SCHEDULE_CONFLICT"
    assert client.get("/api/schedule").json()["items"] == []


def test_cancelled_legacy_event_projection_cannot_be_confirmed(client):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.execute("UPDATE events SET lifecycle_status = 'cancelled' WHERE id = 'fixture-event-001'")
    conn.commit()
    from app.item_migration import migrate_legacy_events
    migrate_legacy_events(conn)
    conn.close()
    assert client.post("/api/schedule", json={**_payload(), "item_revision": 2}).status_code == 409
    assert client.get("/api/schedule").json()["items"] == []


def test_revision_changed_before_writer_lock_rejects_stale_confirmation(client, monkeypatch):
    from app import personal_time

    path = client.app.state.settings.db_path
    bootstrap = connect(path)
    seed(bootstrap)
    bootstrap.close()
    accepting = connect(path)
    updating = connect(path)
    started = threading.Event()
    changed = threading.Event()
    errors: list[Exception] = []
    original_uuid4 = personal_time.uuid.uuid4

    def pause_before_transaction():
        started.set()
        assert changed.wait(5)
        return original_uuid4()

    def change_revision():
        try:
            assert started.wait(5)
            updating.execute("UPDATE items SET revision = revision + 1 WHERE id = ?", (ITEM_ID,))
            updating.commit()
        except Exception as exc:
            errors.append(exc)
        finally:
            changed.set()

    monkeypatch.setattr(personal_time.uuid, "uuid4", pause_before_transaction)
    worker = threading.Thread(target=change_revision)
    worker.start()
    try:
        with pytest.raises(ConflictError, match="stale"):
            create_schedule(accepting, _payload())
        assert not errors
        assert accepting.execute("SELECT count(*) FROM schedule_entries").fetchone()[0] == 0
    finally:
        worker.join(timeout=5)
        accepting.close()
        updating.close()


def test_concurrent_revision_update_cannot_interleave_validation_and_insert(client):
    path = client.app.state.settings.db_path
    bootstrap = connect(path)
    seed(bootstrap)
    bootstrap.close()
    accepting = connect(path)
    updating = connect(path)
    selected = threading.Event()
    proceed = threading.Event()
    updated = threading.Event()
    errors: list[Exception] = []

    def update_item() -> None:
        if not selected.wait(5):
            errors.append(AssertionError("item select never occurred"))
            return
        proceed.set()
        try:
            updating.execute("UPDATE items SET revision = revision + 1 WHERE id = ?", (ITEM_ID,))
            updating.commit()
        except Exception as exc:
            errors.append(exc)
        finally:
            updated.set()

    # Pause the accepting connection just after the SELECT result is produced.
    # The other connection must not be allowed to commit until schedule insertion commits.
    def on_statement(sql: str) -> None:
        if sql.startswith("SELECT revision, kind, lifecycle_status FROM items"):
            selected.set()
            assert proceed.wait(5)
            assert not updated.is_set()

    accepting.set_trace_callback(on_statement)
    worker = threading.Thread(target=update_item)
    worker.start()
    try:
        result = create_schedule(accepting, _payload())
        assert result["entry"]["item_revision"] == 1
        assert updated.wait(5)
        assert not errors
        assert accepting.execute("SELECT count(*) FROM schedule_entries").fetchone()[0] == 1
        assert accepting.execute("SELECT revision FROM items WHERE id = ?", (ITEM_ID,)).fetchone()[0] == 2
        with pytest.raises(ConflictError):
            create_schedule(accepting, _payload())
        assert accepting.execute("SELECT count(*) FROM schedule_entries").fetchone()[0] == 1
    finally:
        worker.join(timeout=5)
        accepting.close()
        updating.close()
