"""Validated local single-user preferences and manually confirmed time intervals."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .db import utc_now_iso


class InputError(ValueError):
    pass


class ConflictError(ValueError):
    pass


def backup_before_personal_time_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "items" not in names or {"preferences", "schedule_entries"} <= names:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-personal-time-v02.bak")
    if target.exists():
        raise ValueError(f"personal time migration backup already exists: {target}; inspect manually")
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    return target


def _datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise InputError("time must be an ISO 8601 date-time with timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InputError("time must be an ISO 8601 date-time with timezone") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InputError("time must contain an explicit timezone offset")
    return parsed


def _interval(start: object, end: object) -> tuple[float, float]:
    first, last = _datetime(start).timestamp(), _datetime(end).timestamp()
    if first >= last:
        raise InputError("start_at must be before end_at")
    return first, last


def _strings(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise InputError(f"{name} must be a list of nonempty strings")
    return value


def _validate_preferences(data: dict) -> dict:
    if unknown := set(data) - {"interests", "goals", "background_text", "available_intervals",
                              "quiet_hours", "commute_buffer_minutes", "timezone"}:
        raise InputError(f"unknown preferences fields: {', '.join(sorted(unknown))}")
    for name in ("interests", "goals"):
        _strings(data[name], name)
    if not isinstance(data["background_text"], str):
        raise InputError("background_text must be a string")
    intervals = data["available_intervals"]
    if not isinstance(intervals, list):
        raise InputError("available_intervals must be an array")
    for item in intervals:
        if not isinstance(item, dict) or set(item) != {"start_at", "end_at"}:
            raise InputError("available_intervals require start_at and end_at")
        _interval(item["start_at"], item["end_at"])
    quiet = data["quiet_hours"]
    if not isinstance(quiet, dict) or set(quiet) != {"enabled", "start", "end"} or type(quiet["enabled"]) is not bool:
        raise InputError("quiet_hours requires enabled, start and end")
    for key in ("start", "end"):
        try:
            time.fromisoformat(quiet[key]) if isinstance(quiet[key], str) else None
            if not isinstance(quiet[key], str) or len(quiet[key]) != 5 or time.fromisoformat(quiet[key]).strftime("%H:%M") != quiet[key]:
                raise ValueError
        except ValueError as exc:
            raise InputError("quiet_hours start/end must use HH:MM") from exc
    if type(data["commute_buffer_minutes"]) is not int or not 0 <= data["commute_buffer_minutes"] <= 1440:
        raise InputError("commute_buffer_minutes must be an integer from 0 to 1440")
    if not isinstance(data["timezone"], str):
        raise InputError("timezone must be a valid IANA timezone")
    try:
        ZoneInfo(data["timezone"])
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InputError("timezone must be a valid IANA timezone") from exc
    return data


def get_preferences(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM preferences WHERE singleton = 1").fetchone()
    if row is None:
        return {"interests": [], "goals": [], "background_text": "", "available_intervals": [],
                "quiet_hours": {"enabled": False, "start": "22:00", "end": "08:00"},
                "commute_buffer_minutes": 15, "timezone": "Asia/Shanghai"}
    return {"interests": json.loads(row["interests_json"]), "goals": json.loads(row["goals_json"]),
            "background_text": row["background_text"],
            "available_intervals": json.loads(row["available_intervals_json"]),
            "quiet_hours": json.loads(row["quiet_hours_json"]),
            "commute_buffer_minutes": row["commute_buffer_minutes"], "timezone": row["timezone"]}


def patch_preferences(conn: sqlite3.Connection, changes: dict) -> dict:
    if not isinstance(changes, dict):
        raise InputError("preferences body must be an object")
    data = _validate_preferences({**get_preferences(conn), **changes})
    conn.execute("""INSERT INTO preferences (singleton,interests_json,goals_json,background_text,
        available_intervals_json,quiet_hours_json,commute_buffer_minutes,timezone,updated_at)
        VALUES (1,?,?,?,?,?,?,?,?) ON CONFLICT(singleton) DO UPDATE SET
        interests_json=excluded.interests_json, goals_json=excluded.goals_json,
        background_text=excluded.background_text, available_intervals_json=excluded.available_intervals_json,
        quiet_hours_json=excluded.quiet_hours_json, commute_buffer_minutes=excluded.commute_buffer_minutes,
        timezone=excluded.timezone, updated_at=excluded.updated_at""",
        (json.dumps(data["interests"], ensure_ascii=False), json.dumps(data["goals"], ensure_ascii=False),
         data["background_text"], json.dumps(data["available_intervals"], ensure_ascii=False),
         json.dumps(data["quiet_hours"]), data["commute_buffer_minutes"], data["timezone"], utc_now_iso()))
    conn.commit()
    return data


def _entry(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "item_id": row["item_id"], "item_revision": row["item_revision"],
            "entry_type": row["entry_type"], "title": row["title"], "start_at": row["start_at"],
            "end_at": row["end_at"], "status": row["status"],
            "review_reasons": json.loads(row["review_reasons_json"]), "updated_at": row["updated_at"]}


def list_schedule(conn: sqlite3.Connection, start: str | None, end: str | None) -> list[dict]:
    lower = _datetime(start).timestamp() if start is not None else None
    upper = _datetime(end).timestamp() if end is not None else None
    if lower is not None and upper is not None and lower >= upper:
        raise InputError("from must be before to")
    where = ["status != 'cancelled'"]
    params: list[float] = []
    if lower is not None:
        where.append("end_ts > ?")
        params.append(lower)
    if upper is not None:
        where.append("start_ts < ?")
        params.append(upper)
    return [_entry(row) for row in conn.execute(
        "SELECT * FROM schedule_entries WHERE " + " AND ".join(where) + " ORDER BY start_ts,id", params
    )]


def create_schedule(conn: sqlite3.Connection, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise InputError("schedule body must be an object")
    allowed = {"entry_type", "title", "start_at", "end_at", "item_id", "item_revision", "reminders"}
    if set(payload) - allowed:
        raise InputError("unknown schedule fields")
    if payload.get("reminders") not in (None, []):
        raise InputError("reminders are not implemented in B2")
    kind = payload.get("entry_type")
    if kind not in ("course", "personal", "accepted_item"):
        raise InputError("entry_type must be course, personal or accepted_item")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise InputError("title must be nonempty")
    first, last = _interval(payload.get("start_at"), payload.get("end_at"))
    item_id = payload.get("item_id")
    revision = payload.get("item_revision")
    if kind == "accepted_item":
        if not isinstance(item_id, str) or not item_id or type(revision) is not int or revision < 1:
            raise InputError("accepted_item requires item_id and positive item_revision")
    elif item_id is not None or revision is not None:
        raise InputError("manual time must not reference an item")
    ident = "sch_" + uuid.uuid4().hex[:20]
    now = utc_now_iso()
    # Reserve the SQLite writer lock before reading the item. A concurrent
    # extraction/update cannot change its revision between validation and insert.
    conn.execute("BEGIN IMMEDIATE")
    try:
        if kind == "accepted_item":
            row = conn.execute(
                "SELECT revision, kind, lifecycle_status FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise InputError("item_id not found")
            if row["revision"] != revision:
                raise ConflictError("item_revision is stale")
            if row["kind"] != "activity":
                raise InputError("only an activity can be explicitly accepted into the schedule")
            if row["lifecycle_status"] != "active":
                raise ConflictError("only an active activity can be accepted into the schedule")
        conn.execute("""INSERT INTO schedule_entries
          (id,item_id,item_revision,entry_type,title,start_at,start_ts,end_at,end_ts,updated_at)
          VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (ident, item_id, revision, kind, title.strip(), payload["start_at"], first,
           payload["end_at"], last, now))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    row = conn.execute("SELECT * FROM schedule_entries WHERE id = ?", (ident,)).fetchone()
    return {"entry": _entry(row), "reminders": []}


def _cancel_entry_reminders(conn: sqlite3.Connection, entry_id: str) -> int:
    """Rescheduling or cancelling invalidates every reminder for that entry.

    Delegates to the reminders module so there is one state machine, not two.
    """
    from .reminders import cancel_for_schedule

    return cancel_for_schedule(conn, entry_id)


def _cancel_stale_entry_reminders(
    conn: sqlite3.Connection, entry_id: str, revision: int
) -> int:
    """Confirming a new revision voids reminders built for the replaced one."""
    from .reminders import cancel_stale_for_schedule

    return cancel_stale_for_schedule(conn, entry_id, revision)


def update_schedule(conn: sqlite3.Connection, entry_id: str, payload: dict) -> dict | None:
    """Partial update of one entry; a confirmed reschedule retires old reminders."""
    if not isinstance(payload, dict):
        raise InputError("schedule body must be an object")
    allowed = {"title", "start_at", "end_at", "status", "item_revision"}
    if set(payload) - allowed:
        raise InputError("unknown schedule fields")
    status = payload.get("status")
    if status is not None and status not in ("confirmed", "tentative", "cancelled"):
        raise InputError("status must be confirmed, tentative or cancelled")

    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM schedule_entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            conn.rollback()
            return None
        title = payload.get("title", row["title"])
        if not isinstance(title, str) or not title.strip():
            raise InputError("title must be nonempty")
        start_at = payload.get("start_at", row["start_at"])
        end_at = payload.get("end_at", row["end_at"])
        first, last = _interval(start_at, end_at)

        expected = payload.get("item_revision")
        if expected is not None:
            if row["item_id"] is None:
                raise InputError("manual time has no item revision to confirm")
            if type(expected) is not int or expected < 1:
                raise InputError("item_revision must be a positive integer")
            current = conn.execute(
                "SELECT revision FROM items WHERE id = ?", (row["item_id"],)
            ).fetchone()
            if current is None:
                raise ConflictError("the referenced item no longer exists")
            if current["revision"] != expected:
                raise ConflictError("item_revision is stale; refresh the item before confirming")

        # Compare normalised instants, not raw strings: "19:00+08:00" and
        # "11:00Z" are the same moment and must not count as a reschedule.
        moved = (first, last) != (row["start_ts"], row["end_ts"])
        next_status = status if status is not None else row["status"]
        # A confirmed revision must be persisted, otherwise the entry keeps
        # claiming the old version and the next confirmation looks stale.
        confirmed_revision = expected if expected is not None else row["item_revision"]
        conn.execute(
            "UPDATE schedule_entries SET title = ?, start_at = ?, start_ts = ?, end_at = ?, "
            "end_ts = ?, status = ?, item_revision = ?, updated_at = ? WHERE id = ?",
            (title.strip(), start_at, first, end_at, last, next_status,
             confirmed_revision, utc_now_iso(), entry_id),
        )
        if moved or next_status == "cancelled":
            _cancel_entry_reminders(conn, entry_id)
        elif expected is not None and expected != row["item_revision"]:
            # Revision-only confirmation leaves the time untouched, but old
            # reminders still target the replaced content; stop them here.
            _cancel_stale_entry_reminders(conn, entry_id, confirmed_revision)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    updated = conn.execute("SELECT * FROM schedule_entries WHERE id = ?", (entry_id,)).fetchone()
    return _entry(updated)


def cancel_schedule(conn: sqlite3.Connection, entry_id: str) -> bool | None:
    """Cancel an entry and its unsent reminders. None means it does not exist."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT status FROM schedule_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.execute(
            "UPDATE schedule_entries SET status = 'cancelled', updated_at = ? WHERE id = ?",
            (utc_now_iso(), entry_id),
        )
        _cancel_entry_reminders(conn, entry_id)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return True
