"""In-app reminder dispatch: one delivery, idempotent, retried on failure."""

from __future__ import annotations

from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.reminders import (
    create_reminder,
    dispatch_due,
    list_notifications,
    list_reminders,
    recover_interrupted,
)
from app.store import upsert_source


def _fixture(tmp_path):
    conn = connect(tmp_path / "dispatch.db")
    init_db(conn, "fixture")
    row = upsert_source(
        conn, account="demo@example.com", folder="INBOX", uidvalidity=1, uid=5,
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
        "item_id": item_id, "item_revision": 1, "channel": "in_app",
        "due_at": "2026-12-05T18:00:00+08:00",
    }
    payload.update(overrides)
    return payload


def test_dispatch_delivers_once_and_writes_one_notification(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id))

    result = dispatch_due(conn)
    assert result == {"claimed": 1, "delivered": 1, "failed": 0}
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "submitted"
    assert reminder["delivery_status"] == "delivered"
    assert reminder["attempts"] == 1

    notes = list_notifications(conn)
    assert len(notes) == 1
    assert notes[0]["kind"] == "reminder" and notes[0]["item_id"] == item_id

    assert dispatch_due(conn) == {"claimed": 0, "delivered": 0, "failed": 0}
    assert len(list_notifications(conn)) == 1
    conn.close()


def test_email_reminders_stay_pending_without_a_sender(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id, channel="email"))

    assert dispatch_due(conn) == {"claimed": 0, "delivered": 0, "failed": 0}
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "pending"
    assert reminder["delivery_status"] == "unknown"
    assert list_notifications(conn) == []
    conn.close()


def test_failure_is_retried_with_backoff_then_gives_up(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id))

    def boom(_conn, _reminder):
        raise RuntimeError("notification store unavailable")

    first = dispatch_due(conn, deliver=boom)
    assert first == {"claimed": 1, "delivered": 0, "failed": 1}
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "pending" and reminder["attempts"] == 1
    assert reminder["next_attempt_at"] is not None

    for _ in range(4):
        dispatch_due(conn, now="2099-01-01T00:00:00+08:00", deliver=boom)
    final = list_reminders(conn)[0]
    assert final["status"] == "failed"
    assert final["attempts"] == 5
    assert "RuntimeError" in final["last_error"]
    conn.close()


def test_restart_then_dispatch_still_delivers_exactly_once(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id))
    from app.reminders import claim_due

    claim_due(conn)                      # simulate a crash mid-delivery
    assert list_notifications(conn) == []
    recover_interrupted(conn)            # status back to pending, delivery unknown

    assert dispatch_due(conn)["delivered"] == 1
    assert len(list_notifications(conn)) == 1
    conn.close()


def test_reminder_is_not_claimed_before_it_is_due(tmp_path):
    from app.reminders import claim_due

    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id, due_at="2099-01-02T09:00:00+08:00"))

    assert claim_due(conn, now="2099-01-01T09:00:00+08:00") == []
    assert list_reminders(conn)[0]["status"] == "pending"

    claimed = claim_due(conn, now="2099-01-02T09:00:00+08:00")
    assert [row["id"] for row in claimed] == [list_reminders(conn)[0]["id"]]
    conn.close()


def test_failed_reminder_is_not_retried_again(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id))

    def boom(_conn, _reminder):
        raise RuntimeError("still broken")

    for _ in range(5):
        dispatch_due(conn, now="2099-01-01T00:00:00+08:00", deliver=boom)
    assert list_reminders(conn)[0]["status"] == "failed"

    # A failed row must stay terminal even when the clock moves far forward.
    assert dispatch_due(conn, now="2099-06-01T00:00:00+08:00", deliver=boom) == {
        "claimed": 0, "delivered": 0, "failed": 0,
    }
    assert list_reminders(conn)[0]["attempts"] == 5
    conn.close()


def test_handler_that_writes_then_raises_still_enters_backoff(tmp_path):
    conn, item_id = _fixture(tmp_path)
    create_reminder(conn, _payload(item_id))

    def half_done(inner_conn, reminder):
        # Simulates a delivery path that persisted something before failing.
        inner_conn.execute(
            "INSERT INTO notifications (id, kind, item_id, title, body, created_at) "
            "VALUES ('ntf_partial', 'reminder', ?, 't', 'b', 'now')",
            (reminder["item_id"],),
        )
        raise RuntimeError("transport died")

    result = dispatch_due(conn, deliver=half_done)
    assert result == {"claimed": 1, "delivered": 0, "failed": 1}
    reminder = list_reminders(conn)[0]
    assert reminder["status"] == "pending"
    assert reminder["attempts"] == 1
    assert reminder["next_attempt_at"] is not None
    assert "RuntimeError" in reminder["last_error"]
    # The half-written row was rolled back with the failed attempt.
    assert list_notifications(conn) == []
    conn.close()
