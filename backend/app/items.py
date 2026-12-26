"""v0.2 item reads and user-status updates; no invented extraction or scheduling."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .change_candidates import candidate_for_item
from .db import to_timestamp, utc_now_iso

KINDS = {"activity", "learning_task", "teaching_change", "campus_affair", "general_notice"}
RELEVANCES = {"action_required", "opportunity", "informational", "unknown"}
USER_STATUSES = {"undecided", "interested", "ignored", "completed"}


def as_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    source_summaries = [dict(entry) for entry in conn.execute(
        "SELECT s.source_id, s.source_type, s.sent_at FROM sources s "
        "JOIN item_sources i ON i.source_id = s.source_id "
        "WHERE i.item_id = ? ORDER BY s.source_id", (row["id"],)
    )]
    source_ids = [source["source_id"] for source in source_summaries]
    return {
        "id": row["id"], "revision": row["revision"], "kind": row["kind"],
        "relevance": row["relevance"], "title": row["title"], "summary": row["summary"],
        "category": row["category"], "start_at": row["start_at"], "end_at": row["end_at"],
        "due_at": row["due_at"], "venue": row["venue"],
        "eligibility_text": row["eligibility_text"], "action_url": row["action_url"],
        "lifecycle_status": row["lifecycle_status"], "review_status": row["review_status"],
        "review_reasons": json.loads(row["review_reasons_json"]),
        "user_status": row["user_status"], "source_ids": source_ids,
        "source_summaries": source_summaries,
        "evidence": json.loads(row["evidence_json"]),
        "change_info": json.loads(row["change_info_json"]) if row["change_info_json"] else None,
        "change_candidate": candidate_for_item(conn, row["id"]),
        "match_info": json.loads(row["match_info_json"]), "updated_at": row["updated_at"],
    }


def get_item(conn: sqlite3.Connection, item_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return as_item(conn, row) if row else None


def list_items(conn: sqlite3.Connection, *, kind: str | None = None,
               relevance: str | None = None, user_status: str | None = None,
               q: str | None = None, start_from: str | None = None,
               start_to: str | None = None, include_inactive: bool = False) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    for field, value in (("kind", kind), ("relevance", relevance), ("user_status", user_status)):
        if value:
            where.append(f"{field} = ?")
            params.append(value)
    if q:
        # INSTR treats percent and underscore as ordinary characters, not wildcards.
        where.append("(INSTR(LOWER(title), ?) > 0 OR INSTR(LOWER(summary), ?) > 0 "
                     "OR INSTR(LOWER(COALESCE(venue,'')), ?) > 0)")
        params.extend([q.lower()] * 3)
    if not include_inactive:
        where.append("lifecycle_status NOT IN ('cancelled','ended')")
    key = "CASE WHEN kind IN ('learning_task','campus_affair') AND start_ts IS NULL "
    key += "THEN due_ts ELSE COALESCE(start_ts,due_ts) END"
    if start_from:
        where.append(f"{key} >= ?")
        params.append(to_timestamp(start_from))
    if start_to:
        where.append(f"{key} < ?")
        params.append(to_timestamp(start_to))
    sql = "SELECT * FROM items" + (" WHERE " + " AND ".join(where) if where else "")
    sql += f" ORDER BY ({key} IS NULL), {key}, id"
    return [as_item(conn, row) for row in conn.execute(sql, params)]


def set_user_status(conn: sqlite3.Connection, item_id: str, status: str) -> dict[str, Any] | None:
    cursor = conn.execute("UPDATE items SET user_status = ?, updated_at = ? WHERE id = ? AND user_status != ?",
                          (status, utc_now_iso(), item_id, status))
    if cursor.rowcount:
        # Preserve the item revision: it describes source content, not user preference.
        # Activity items share their id with the legacy event projection, so the
        # same personal status must be visible from both endpoints.
        conn.execute("UPDATE events SET user_status = ? WHERE id = ?", (status, item_id))
        if item_id.startswith("item_legacy_"):
            conn.execute(
                "UPDATE events SET user_status = ? WHERE id = ?",
                (status, item_id.removeprefix("item_legacy_")),
            )
        conn.commit()
    return get_item(conn, item_id)
