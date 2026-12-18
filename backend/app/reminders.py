"""Durable reminders and the in-app message centre.

Delivery is intentionally out of scope here: this module records what was
agreed, enforces idempotency, survives a restart and exposes a controlled
retry. Nothing sends email or push yet, so ``delivery_status`` stays
``unknown`` until a real sender reports back.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .db import SHANGHAI, to_timestamp, utc_now_iso

CHANNELS = {"in_app", "email", "web_push"}
STATUSES = {"pending", "processing", "submitted", "failed", "cancelled"}
MAX_ATTEMPTS = 5
BACKOFF_MINUTES = (1, 5, 15, 60, 180)


class ReminderError(ValueError):
    pass


class ReminderConflict(ValueError):
    pass


def backup_before_reminders_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "items" not in names or {"reminders", "notifications"} <= names:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-reminders-v03.bak")
    if target.exists():
        raise ValueError(f"reminders migration backup already exists: {target}; inspect manually")
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    return target


def _instant(value: Any, field: str) -> str:
    if not isinstance(value, str) or to_timestamp(value) is None:
        raise ReminderError(f"{field} must be an ISO 8601 date-time with timezone")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReminderError(f"{field} must include a timezone offset")
    return parsed.astimezone(SHANGHAI).isoformat(timespec="seconds")


def _key(item_id: str, schedule_id: str | None, revision: int, channel: str, due_at: str) -> str:
    return "|".join((item_id, schedule_id or "", str(revision), channel, due_at))


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "item_id": row["item_id"],
        "schedule_id": row["schedule_id"],
        "item_revision": row["item_revision"],
        "channel": row["channel"],
        "due_at": row["due_at"],
        "status": row["status"],
        "delivery_status": row["delivery_status"],
        "attempts": row["attempts"],
        "next_attempt_at": row["next_attempt_at"],
        "last_error": row["last_error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_reminder(conn: sqlite3.Connection, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Create or return the reminder for this exact request.

    Returns ``(reminder, created)``. Repeating the same item/schedule/revision/
    channel/due_at is a no-op, so a retried HTTP call cannot schedule twice.
    """
    if not isinstance(payload, dict):
        raise ReminderError("reminder body must be an object")
    allowed = {"item_id", "schedule_id", "item_revision", "channel", "due_at"}
    if set(payload) - allowed:
        raise ReminderError("unknown reminder fields")
    item_id = payload.get("item_id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise ReminderError("item_id must be a nonempty string")
    schedule_id = payload.get("schedule_id")
    if schedule_id is not None and (not isinstance(schedule_id, str) or not schedule_id.strip()):
        raise ReminderError("schedule_id must be a nonempty string or null")
    revision = payload.get("item_revision")
    if type(revision) is not int or revision < 1:
        raise ReminderError("item_revision must be a positive integer")
    channel = payload.get("channel")
    if channel not in CHANNELS:
        raise ReminderError("channel must be in_app, email or web_push")
    due_at = _instant(payload.get("due_at"), "due_at")

    key = _key(item_id, schedule_id, revision, channel, due_at)
    now = utc_now_iso()
    reminder_id = "rem_" + uuid.uuid4().hex[:20]

    # Serialize the check-and-insert. Without the write lock two concurrent
    # requests both see "absent" and the loser raises UNIQUE instead of
    # returning the row the winner just created.
    conn.execute("BEGIN IMMEDIATE")
    try:
        item = conn.execute("SELECT revision FROM items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            raise ReminderError("item_id not found")
        if item["revision"] != revision:
            raise ReminderConflict("item_revision is stale; refresh the item before scheduling")
        if schedule_id is not None:
            entry = conn.execute(
                "SELECT item_id, item_revision, status FROM schedule_entries WHERE id = ?",
                (schedule_id,),
            ).fetchone()
            if entry is None:
                raise ReminderError("schedule_id not found")
            if entry["item_id"] != item_id:
                raise ReminderError("schedule_id belongs to another item")
            if entry["status"] == "cancelled":
                raise ReminderConflict("the schedule entry was cancelled")

        existing = conn.execute(
            "SELECT * FROM reminders WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if existing is not None:
            conn.rollback()
            return _row(existing), False

        conn.execute(
            """INSERT INTO reminders (id, item_id, schedule_id, item_revision, channel, due_at, due_ts,
                                      status, delivery_status, attempts, next_attempt_at,
                                      idempotency_key, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 'unknown', 0, ?, ?, ?, ?)""",
            (reminder_id, item_id, schedule_id, revision, channel, due_at,
             to_timestamp(due_at), now, key, now, now),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        # A writer outside this lock (another process) won the race: return its row.
        conn.rollback()
        existing = conn.execute(
            "SELECT * FROM reminders WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if existing is None:
            raise
        return _row(existing), False
    except BaseException:
        conn.rollback()
        raise

    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    return _row(row), True


def list_reminders(
    conn: sqlite3.Connection,
    *,
    item_id: str | None = None,
    schedule_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if item_id:
        where.append("item_id = ?")
        params.append(item_id)
    if schedule_id:
        where.append("schedule_id = ?")
        params.append(schedule_id)
    if status:
        if status not in STATUSES:
            raise ReminderError("status is invalid")
        where.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM reminders"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY due_ts, id"
    return [_row(row) for row in conn.execute(sql, params)]


def cancel_reminder(conn: sqlite3.Connection, reminder_id: str) -> bool:
    """Cancel an unsent reminder. False means it does not exist."""
    changed = conn.execute(
        "UPDATE reminders SET status = 'cancelled', updated_at = ? "
        "WHERE id = ? AND status IN ('pending', 'failed')",
        (utc_now_iso(), reminder_id),
    ).rowcount
    if changed:
        conn.commit()
        return True
    if conn.execute("SELECT 1 FROM reminders WHERE id = ?", (reminder_id,)).fetchone() is None:
        return False
    raise ReminderConflict("only a pending or failed reminder can be cancelled")


def cancel_for_schedule(conn: sqlite3.Connection, schedule_id: str) -> int:
    """Cancel every unsent reminder of one schedule entry.

    Single entry point for reschedules and cancellations. It does not commit so
    the caller's surrounding transaction stays atomic.
    """
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reminders'"
    ).fetchone() is None:
        return 0
    return conn.execute(
        "UPDATE reminders SET status = 'cancelled', updated_at = ? "
        "WHERE schedule_id = ? AND status IN ('pending', 'failed')",
        (utc_now_iso(), schedule_id),
    ).rowcount


def cancel_stale_for_schedule(conn: sqlite3.Connection, schedule_id: str, revision: int) -> int:
    """Cancel unsent reminders that belong to an older item revision.

    Confirming a new revision keeps the entry's time unchanged, so the
    reschedule path does not run. The old revision's reminders must still stop:
    they describe content the user has just replaced. Reminders already created
    for the confirmed revision stay pending. No commit here, like
    ``cancel_for_schedule``.
    """
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reminders'"
    ).fetchone() is None:
        return 0
    return conn.execute(
        "UPDATE reminders SET status = 'cancelled', updated_at = ? "
        "WHERE schedule_id = ? AND status IN ('pending', 'failed') AND item_revision != ?",
        (utc_now_iso(), schedule_id, revision),
    ).rowcount


def claim_due(
    conn: sqlite3.Connection,
    now: str | None = None,
    limit: int = 20,
    channels: tuple[str, ...] | None = ("in_app",),
) -> list[dict[str, Any]]:
    """Atomically hand due reminders to a single dispatcher.

    Only channels this build can actually deliver are claimed; email and push
    stay pending until a real sender exists, instead of failing repeatedly.
    """
    stamp = now or utc_now_iso()
    due_limit = to_timestamp(stamp)
    if due_limit is None:
        raise ReminderError("now must be an ISO 8601 date-time with timezone")
    marks = ""
    params: list[Any] = []
    if channels:
        marks = " AND channel IN (" + ",".join("?" for _ in channels) + ")"
        params = list(channels)
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            "SELECT * FROM reminders WHERE status = 'pending' "
            "AND due_ts <= ? "
            "AND (next_attempt_at IS NULL OR next_attempt_at <= ?)" + marks +
            " ORDER BY due_ts, id LIMIT ?",
            (due_limit, stamp, *params, limit),
        ).fetchall()
        for row in rows:
            conn.execute(
                "UPDATE reminders SET status = 'processing', updated_at = ? WHERE id = ?",
                (stamp, row["id"]),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return [dict(_row(row), status="processing") for row in rows]


def fail_reminder(conn: sqlite3.Connection, reminder_id: str, message: str) -> dict[str, Any]:
    """Record a delivery failure with bounded exponential backoff.

    Only an in-flight or awaiting reminder may fail. A late callback for a
    cancelled reminder must not resurrect the user's cancellation, and a
    submitted one must not have its attempts rewritten.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            raise ReminderError("reminder not found")
        if row["status"] not in ("processing", "pending"):
            # Ignored by design: cancelled stays cancelled, submitted stays as-is.
            conn.rollback()
            return _row(row)
        attempts = int(row["attempts"]) + 1
        now = datetime.now(SHANGHAI)
        if attempts >= MAX_ATTEMPTS:
            status, next_at = "failed", None
        else:
            delay = BACKOFF_MINUTES[min(attempts - 1, len(BACKOFF_MINUTES) - 1)]
            status = "pending"
            next_at = (now + timedelta(minutes=delay)).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE reminders SET status = ?, attempts = ?, next_attempt_at = ?, last_error = ?, "
            "updated_at = ? WHERE id = ? AND status IN ('processing', 'pending')",
            (status, attempts, next_at, (message or "delivery failed")[:300],
             now.isoformat(timespec="seconds"), reminder_id),
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return _row(conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone())


def deliver_in_app(conn: sqlite3.Connection, reminder: dict[str, Any]) -> None:
    """Write the message-centre entry; the deterministic id makes it idempotent."""
    if reminder["channel"] != "in_app":
        raise ReminderError(f"channel {reminder['channel']} has no in-app deliverer")
    title, body = _reminder_text(conn, reminder)
    conn.execute(
        "INSERT OR IGNORE INTO notifications (id, kind, item_id, title, body, created_at) "
        "VALUES (?, 'reminder', ?, ?, ?, ?)",
        (f"ntf_{reminder['id']}", reminder["item_id"], title, body, utc_now_iso()),
    )


def _reminder_text(conn: sqlite3.Connection, reminder: dict[str, Any]) -> tuple[str, str]:
    item = conn.execute(
        "SELECT title FROM items WHERE id = ?", (reminder["item_id"],)
    ).fetchone()
    body = f"你为「{item['title']}」设置的提醒到点了。" if item is not None else "你设置的提醒到点了。"
    return "事项提醒", body


def make_email_handler(transport) -> "callable":
    """Adapt an SMTP transport (subject, body) to the dispatcher's handler shape."""
    def handler(conn: sqlite3.Connection, reminder: dict[str, Any]) -> None:
        subject, body = _reminder_text(conn, reminder)
        transport(subject, body)
    return handler


def dispatch_due(
    conn: sqlite3.Connection,
    now: str | None = None,
    limit: int = 20,
    deliver=deliver_in_app,
    handlers: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Deliver due reminders once per channel handler. Failures are retried with backoff.

    ``handlers`` maps a channel to a callable; only those channels are claimed,
    so e-mail stays pending until a transport is actually configured.
    """
    if handlers is None:
        handlers = {"in_app": deliver}
    if not handlers:
        return {"claimed": 0, "delivered": 0, "failed": 0}
    claimed = claim_due(conn, now=now, limit=limit, channels=tuple(handlers))
    delivered = 0
    failed = 0
    for reminder in claimed:
        handler = handlers[reminder["channel"]]
        try:
            handler(conn, reminder)
            # Only the local in-app write is a reliable receipt; SMTP acceptance
            # says nothing about the recipient actually seeing the message.
            delivery = "delivered" if reminder["channel"] == "in_app" else "unknown"
            conn.execute(
                "UPDATE reminders SET status = 'submitted', delivery_status = ?, "
                "attempts = attempts + 1, next_attempt_at = NULL, last_error = NULL, "
                "updated_at = ? WHERE id = ?",
                (delivery, utc_now_iso(), reminder["id"]),
            )
            conn.commit()
            delivered += 1
        except Exception as exc:  # message text is shown to the user, never credentials
            # A handler may have written rows before failing; roll them back so
            # fail_reminder can open its own transaction and the attempt is clean.
            if conn.in_transaction:
                conn.rollback()
            fail_reminder(conn, reminder["id"], type(exc).__name__ + ": " + str(exc))
            failed += 1
    return {"claimed": len(claimed), "delivered": delivered, "failed": failed}


def recover_interrupted(conn: sqlite3.Connection) -> int:
    """A restart cannot know whether an in-flight send happened; retry, don't claim success."""
    changed = conn.execute(
        "UPDATE reminders SET status = 'pending', next_attempt_at = ?, "
        "last_error = 'delivery interrupted by restart; retry pending', updated_at = ? "
        "WHERE status = 'processing'",
        (utc_now_iso(), utc_now_iso()),
    ).rowcount
    conn.commit()
    return changed


def list_notifications(conn: sqlite3.Connection, unread_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM notifications"
    if unread_only:
        sql += " WHERE read_at IS NULL"
    sql += " ORDER BY created_at DESC, id"
    return [
        {
            "id": row["id"], "kind": row["kind"], "item_id": row["item_id"],
            "title": row["title"], "body": row["body"],
            "created_at": row["created_at"], "read_at": row["read_at"],
        }
        for row in conn.execute(sql)
    ]


def add_notification(
    conn: sqlite3.Connection, *, kind: str, title: str, body: str, item_id: str | None = None
) -> dict[str, Any]:
    ident = "ntf_" + uuid.uuid4().hex[:20]
    now = utc_now_iso()
    conn.execute(
        "INSERT INTO notifications (id, kind, item_id, title, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (ident, kind, item_id, title, body, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM notifications WHERE id = ?", (ident,)).fetchone()
    return {
        "id": row["id"], "kind": row["kind"], "item_id": row["item_id"],
        "title": row["title"], "body": row["body"],
        "created_at": row["created_at"], "read_at": row["read_at"],
    }


def mark_read(conn: sqlite3.Connection, notification_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    if row is None:
        return None
    if row["read_at"] is None:
        conn.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ?", (utc_now_iso(), notification_id)
        )
        conn.commit()
        row = conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    return {
        "id": row["id"], "kind": row["kind"], "item_id": row["item_id"],
        "title": row["title"], "body": row["body"],
        "created_at": row["created_at"], "read_at": row["read_at"],
    }
