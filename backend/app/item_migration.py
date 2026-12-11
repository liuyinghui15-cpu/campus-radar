"""Non-destructive v0.1 event -> v0.2 item upgrade and compatibility projection."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path


def backup_before_items_upgrade(conn: sqlite3.Connection) -> Path | None:
    """Take a SQLite-consistent backup before adding the items schema.

    Reusing a backup after an interrupted upgrade requires operator inspection;
    never overwrite the only rollback copy.
    """
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "events" not in names or "items" in names:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade an in-memory legacy database without a backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-items-v02.bak")
    if target.exists():
        raise ValueError(f"items migration backup already exists: {target}; inspect and restore manually")
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        backup.close()
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    return target


def migrate_legacy_events(conn: sqlite3.Connection) -> int:
    """Project historical activity rows without changing their legacy IDs or data.

    Events written by the v0.2 pipeline reuse their item id, so an event that
    already has a matching ``items.id`` is skipped to avoid a duplicate
    ``item_legacy_*`` projection.
    """
    rows = conn.execute(
        "SELECT * FROM events WHERE id NOT IN (SELECT id FROM items) ORDER BY id"
    ).fetchall()
    count = 0
    for event in rows:
        item_id = f"item_legacy_{event['id']}"
        sources = [row[0] for row in conn.execute(
            "SELECT source_id FROM event_sources WHERE event_id = ? ORDER BY source_id", (event["id"],)
        )]
        evidence = json.loads(event["evidence_json"] or "[]")
        projected = [{**entry, "source_id": sources[0]} for entry in evidence] if sources else []
        match = json.loads(event["match_info_json"] or "{}")
        match.setdefault("time_conflict", "unknown")
        match.setdefault("eligibility_status", "unknown")
        match.setdefault("reasons", [])
        lifecycle = {"scheduled": "active", "cancelled": "cancelled", "ended": "ended"}.get(
            event["lifecycle_status"], "unknown"
        )
        cursor = conn.execute(
            """INSERT INTO items
               (id, kind, relevance, title, category, start_at, start_ts, end_at,
                due_at, due_ts, venue, eligibility_text, action_url, lifecycle_status,
                review_status, review_reasons_json, user_status, evidence_json,
                match_info_json, updated_at)
               VALUES (?, 'activity', 'opportunity', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 title = excluded.title, category = excluded.category,
                 start_at = excluded.start_at, start_ts = excluded.start_ts,
                 end_at = excluded.end_at, due_at = excluded.due_at,
                 due_ts = excluded.due_ts, venue = excluded.venue,
                 eligibility_text = excluded.eligibility_text, action_url = excluded.action_url,
                 lifecycle_status = excluded.lifecycle_status,
                 review_status = excluded.review_status,
                 review_reasons_json = excluded.review_reasons_json,
                 evidence_json = excluded.evidence_json,
                 match_info_json = excluded.match_info_json,
                 updated_at = excluded.updated_at,
                 revision = items.revision + 1
               WHERE items.title IS NOT excluded.title
                  OR items.category IS NOT excluded.category
                  OR items.start_at IS NOT excluded.start_at
                  OR items.end_at IS NOT excluded.end_at
                  OR items.due_at IS NOT excluded.due_at
                  OR items.venue IS NOT excluded.venue
                  OR items.eligibility_text IS NOT excluded.eligibility_text
                  OR items.action_url IS NOT excluded.action_url
                  OR items.lifecycle_status IS NOT excluded.lifecycle_status
                  OR items.review_status IS NOT excluded.review_status
                  OR items.review_reasons_json IS NOT excluded.review_reasons_json
                  OR items.evidence_json IS NOT excluded.evidence_json""",
            (item_id, event["title"], event["category"], event["start_at"], event["start_ts"],
             event["end_at"], event["registration_deadline"], _due_timestamp(event["registration_deadline"]),
             event["venue"], event["eligibility_text"], event["registration_url"], lifecycle,
             event["review_status"], event["review_reasons_json"], event["user_status"],
             json.dumps(projected, ensure_ascii=False), json.dumps(match, ensure_ascii=False),
             event["updated_at"]),
        )
        count += cursor.rowcount
        for source_id in sources:
            conn.execute("INSERT OR IGNORE INTO item_sources (item_id, source_id) VALUES (?, ?)",
                         (item_id, source_id))
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    protected = ("AND id NOT IN (SELECT item_id FROM schedule_entries WHERE item_id IS NOT NULL)"
                 if "schedule_entries" in names else "")
    conn.execute(
        "DELETE FROM items WHERE id LIKE 'item_legacy_%' "
        "AND substr(id, 13) NOT IN (SELECT id FROM events) " + protected
    )
    conn.commit()
    return count


def _due_timestamp(value: str | None) -> float | None:
    from .db import to_timestamp
    return to_timestamp(value)
