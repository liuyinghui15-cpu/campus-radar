"""Reminders and notifications: idempotency, cancellation, retry, recovery."""

from __future__ import annotations

import sqlite3

import pytest

from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.reminders import (
    ReminderConflict,
    claim_due,
    create_reminder,
    fail_reminder,
    list_reminders,
    mark_read,
    add_notification,
    list_notifications,
    recover_interrupted,
)
from app.store import upsert_source


def _fixture(tmp_path):
    conn = connect(tmp_path / "reminders.db")
    init_db(conn, "fixture")
    row = upsert_source(
        conn, account="demo@example.com", folder="INBOX", uidvalidity=1, uid=3,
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


def _payload(item_id, **overrides):
    payload = {
        "item_id": item_id,
        "item_revision": 1,
        "channel": "in_app",
        "due_at": "2026-12-05T18:00:00+08:00",
    }
    payload.update(overrides)
    return payload


def test_repeated_request_creates_one_reminder(tmp_path):
    conn, item_id = _fixture(tmp_path)
    first, created_first = create_reminder(conn, _payload(item_id))
    second, created_second = create_reminder(conn, _payload(item_id))

    assert created_first is True and created_second is False
    assert first["id"] == second["id"]
    assert len(list_reminders(conn)) == 1
    assert first["status"] == "pending"
    assert first["delivery_status"] == "unknown"
    conn.close()


def test_stale_revision_and_cancelled_schedule_are_rejected(tmp_path):
    conn, item_id = _fixture(tmp_path)
    with pytest.raises(ReminderConflict):
        create_reminder(conn, _payload(item_id, item_revision=2))

    conn.execute(
        "INSERT INTO schedule_entries (id, item_id, item_revision, entry_type, title, start_at, start_ts, "
        "end_at, end_ts, status, updated_at) VALUES ('sch_x', ?, 1, 'accepted_item', 'x', "
        "'2026-12-05T19:00:00+08:00', 0, '2026-12-05T20:00:00+08:00', 1, 'cancelled', 'now')",
        (item_id,),
    )
    conn.commit()
    with pytest.raises(ReminderConflict):
        create_reminder(conn, _payload(item_id, schedule_id="sch_x"))
    conn.close()


def test_cancel_and_list_filters(tmp_path):
    conn, item_id = _fixture(tmp_path)
    reminder, _ = create_reminder(conn, _payload(item_id))
    from app.reminders import cancel_reminder

    assert cancel_reminder(conn, reminder["id"]) is True
    assert list_reminders(conn, status="cancelled")[0]["id"] == reminder["id"]
    assert list_reminders(conn, status="pending") == []
    assert cancel_reminder(conn, "rem_missing") is False
    conn.close()


def test_claim_is_exclusive_and_failure_backs_off(tmp_path):
    conn, item_id = _fixture(tmp_path)
    reminder, _ = create_reminder(conn, _payload(item_id))

    claimed = claim_due(conn)
    assert [row["id"] for row in claimed] == [reminder["id"]]
    assert claim_due(conn) == []  # already processing; a second dispatcher gets nothing

    failed = fail_reminder(conn, reminder["id"], "smtp timeout")
    assert failed["attempts"] == 1
    assert failed["status"] == "pending"
    assert failed["next_attempt_at"] is not None
    assert failed["delivery_status"] == "unknown"
    assert claim_due(conn) == []  # backoff is in the future
    conn.close()


def test_failure_stops_after_max_attempts(tmp_path):
    conn, item_id = _fixture(tmp_path)
    reminder, _ = create_reminder(conn, _payload(item_id))
    connector = None
    for _ in range(5):
        claimed = claim_due(conn, now="2099-01-01T00:00:00+08:00")
        if claimed:
            connector = fail_reminder(conn, reminder["id"], "boom")
    assert connector is not None
    assert connector["status"] == "failed"
    assert connector["attempts"] == 5
    conn.close()


def test_restart_retries_processing_reminders_without_claiming_delivery(tmp_path):
    conn, item_id = _fixture(tmp_path)
    reminder, _ = create_reminder(conn, _payload(item_id))
    claim_due(conn)
    assert recover_interrupted(conn) == 1
    row = list_reminders(conn)[0]
    assert row["status"] == "pending"
    assert row["delivery_status"] == "unknown"
    assert "restart" in row["last_error"]
    conn.close()


def test_notifications_list_and_mark_read(tmp_path):
    conn, item_id = _fixture(tmp_path)
    add_notification(conn, kind="reminder", title="讲座提醒", body="今晚 19:00", item_id=item_id)
    items = list_notifications(conn)
    assert len(items) == 1 and items[0]["read_at"] is None
    assert len(list_notifications(conn, unread_only=True)) == 1

    updated = mark_read(conn, items[0]["id"])
    assert updated["read_at"] is not None
    assert list_notifications(conn, unread_only=True) == []
    assert mark_read(conn, "ntf_missing") is None
    conn.close()


def test_thirty_two_concurrent_identical_requests_share_one_reminder(tmp_path):
    """Real threads, real connections: no request may raise UNIQUE."""
    import threading

    conn, item_id = _fixture(tmp_path)
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    conn.close()

    payload = {
        "item_id": item_id, "item_revision": 1, "channel": "in_app",
        "due_at": "2026-12-05T18:00:00+08:00",
    }
    workers = 32
    barrier = threading.Barrier(workers)
    results: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker() -> None:
        worker_conn = connect(path)
        try:
            barrier.wait(timeout=10)
            reminder, _created = create_reminder(worker_conn, dict(payload))
            with lock:
                results.append(reminder["id"])
        except BaseException as exc:  # collected so the test can report it
            with lock:
                errors.append(exc)
        finally:
            worker_conn.close()

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=40)

    assert errors == [], [type(error).__name__ + ": " + str(error) for error in errors]
    assert len(results) == workers
    assert len(set(results)) == 1, "every request must return the same reminder"

    check = connect(path)
    assert check.execute("SELECT count(*) FROM reminders").fetchone()[0] == 1
    check.close()


def test_failure_callback_respects_the_state_machine(tmp_path):
    """Late callbacks must not undo a cancellation or rewrite a submitted row."""
    from app.reminders import cancel_reminder

    conn, item_id = _fixture(tmp_path)
    payload = {"item_id": item_id, "item_revision": 1, "channel": "in_app",
               "due_at": "2026-12-05T18:00:00+08:00"}

    # cancelled: a stale failure callback is ignored entirely.
    cancelled, _ = create_reminder(conn, payload)
    cancel_reminder(conn, cancelled["id"])
    after = fail_reminder(conn, cancelled["id"], "late timeout")
    assert after["status"] == "cancelled"
    assert after["attempts"] == 0
    assert after["last_error"] is None

    # submitted: no status change and no attempts rewrite.
    submitted, _ = create_reminder(conn, {**payload, "due_at": "2026-12-05T19:00:00+08:00"})
    conn.execute(
        "UPDATE reminders SET status = 'submitted', delivery_status = 'delivered', attempts = 1 "
        "WHERE id = ?", (submitted["id"],),
    )
    conn.commit()
    kept = fail_reminder(conn, submitted["id"], "late timeout")
    assert kept["status"] == "submitted"
    assert kept["delivery_status"] == "delivered"
    assert kept["attempts"] == 1

    # processing: the normal failure path still backs off.
    in_flight, _ = create_reminder(conn, {**payload, "due_at": "2026-12-05T20:00:00+08:00"})
    claim_due(conn)
    retried = fail_reminder(conn, in_flight["id"], "smtp timeout")
    assert retried["status"] == "pending"
    assert retried["attempts"] == 1
    assert retried["last_error"] == "smtp timeout"

    # pending: a second failure keeps counting towards the retry budget.
    again = fail_reminder(conn, in_flight["id"], "smtp timeout again")
    assert again["status"] == "pending"
    assert again["attempts"] == 2
    conn.close()
