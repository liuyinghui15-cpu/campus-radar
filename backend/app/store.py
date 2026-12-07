"""Database access for sources, events and sync runs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Iterable, Sequence

from .db import SHANGHAI, to_timestamp, utc_now_iso

KNOWN_LIFECYCLES = {"scheduled", "cancelled", "ended", "unknown"}
EVENT_FIELDS = (
    "title",
    "category",
    "start_at",
    "end_at",
    "registration_deadline",
    "venue",
    "eligibility_text",
    "registration_url",
    "review_status",
    "review_reasons",
    "evidence",
)


def _stable_id(prefix: str, *parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def source_id_for(account: str, folder: str, uidvalidity: int, uid: int) -> str:
    return _stable_id("src", account, folder, uidvalidity, uid)


def upsert_source(
    conn: sqlite3.Connection,
    *,
    account: str,
    folder: str,
    uidvalidity: int,
    uid: int,
    subject: str,
    sent_at: str | None,
    received_at: str | None,
    body_text: str,
    links: Sequence[str],
) -> sqlite3.Row:
    """Insert one source mail; a repeat of the same IMAP message is a no-op."""
    source_id = source_id_for(account, folder, uidvalidity, uid)
    conn.execute(
        """
        INSERT INTO sources (source_id, account, folder, uidvalidity, uid, subject,
                             sent_at, received_at, body_text, links_json, imported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (account, folder, uidvalidity, uid) DO UPDATE SET
            subject = excluded.subject,
            body_text = excluded.body_text,
            links_json = excluded.links_json
        """,
        (
            source_id,
            account,
            folder,
            uidvalidity,
            uid,
            subject,
            sent_at,
            received_at,
            body_text,
            json.dumps(list(links), ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
    assert row is not None
    return row


def pending_sources(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    rows = conn.execute(
        "SELECT * FROM sources WHERE extract_status IN ('pending', 'failed') "
        "ORDER BY imported_at, uid LIMIT ?",
        (limit,),
    ).fetchall()
    return list(rows)


def pending_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM sources WHERE extract_status IN ('pending', 'failed')"
    ).fetchone()
    return int(row["n"])


def get_source(conn: sqlite3.Connection, source_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()


def source_as_mail(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "source_id": row["source_id"],
        "subject": row["subject"],
        "sent_at": row["sent_at"],
        "received_at": row["received_at"],
        "body_text": row["body_text"],
        "links": json.loads(row["links_json"] or "[]"),
    }


def normalize_event(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Validate one extraction candidate; return None when unusable."""
    if not isinstance(raw, dict):
        return None
    title = (raw.get("title") or "").strip()
    if not title:
        return None
    lifecycle = (raw.get("lifecycle_status") or "scheduled").strip()
    if lifecycle not in KNOWN_LIFECYCLES:
        lifecycle = "unknown"
    review_status = raw.get("review_status") or "ready"
    if review_status not in ("ready", "needs_review"):
        review_status = "needs_review"
    start_at = raw.get("start_at") or None
    return {
        "title": title,
        "category": raw.get("category") or None,
        "start_at": start_at,
        "start_ts": to_timestamp(start_at),
        "end_at": raw.get("end_at") or None,
        "registration_deadline": raw.get("registration_deadline") or None,
        "venue": raw.get("venue") or None,
        "eligibility_text": raw.get("eligibility_text") or None,
        "registration_url": raw.get("registration_url") or None,
        "review_status": review_status,
        "review_reasons": list(raw.get("review_reasons") or []),
        "lifecycle_status": lifecycle,
        "evidence": list(raw.get("evidence") or []),
        "match_info": raw.get("match_info") or {},
    }


def save_events_for_source(
    conn: sqlite3.Connection,
    source_id: str,
    candidates: Iterable[dict[str, Any]],
) -> tuple[int, int]:
    """Persist candidates for one source without duplicating earlier rows.

    Returns (written, skipped). A retry of the same source updates the same
    event ids because ids are derived from the source and the candidate order.
    """
    normalized = [normalize_event(item) for item in candidates]
    valid = [item for item in normalized if item is not None]
    skipped = len(normalized) - len(valid)

    keep_ids: list[str] = []
    now = utc_now_iso()
    for index, item in enumerate(valid):
        event_id = _stable_id("evt", source_id, index, item["title"], item["start_at"])
        keep_ids.append(event_id)
        conn.execute(
            """
            INSERT INTO events (id, title, category, start_at, start_ts, end_at,
                                registration_deadline, venue, eligibility_text,
                                registration_url, review_status, review_reasons_json,
                                lifecycle_status, evidence_json, match_info_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (id) DO UPDATE SET
                title = excluded.title,
                category = excluded.category,
                start_at = excluded.start_at,
                start_ts = excluded.start_ts,
                end_at = excluded.end_at,
                registration_deadline = excluded.registration_deadline,
                venue = excluded.venue,
                eligibility_text = excluded.eligibility_text,
                registration_url = excluded.registration_url,
                review_status = excluded.review_status,
                review_reasons_json = excluded.review_reasons_json,
                lifecycle_status = excluded.lifecycle_status,
                evidence_json = excluded.evidence_json,
                match_info_json = excluded.match_info_json,
                updated_at = excluded.updated_at
            """,
            (
                event_id,
                item["title"],
                item["category"],
                item["start_at"],
                item["start_ts"],
                item["end_at"],
                item["registration_deadline"],
                item["venue"],
                item["eligibility_text"],
                item["registration_url"],
                item["review_status"],
                json.dumps(item["review_reasons"], ensure_ascii=False),
                item["lifecycle_status"],
                json.dumps(item["evidence"], ensure_ascii=False),
                json.dumps(item["match_info"], ensure_ascii=False),
                now,
            ),
        )
        conn.execute(
            "INSERT OR IGNORE INTO event_sources (event_id, source_id) VALUES (?, ?)",
            (event_id, source_id),
        )

    # Drop events this source no longer produces (e.g. a re-run after a fix).
    placeholders = ",".join("?" for _ in keep_ids) or "''"
    conn.execute(
        f"DELETE FROM event_sources WHERE source_id = ? AND event_id NOT IN ({placeholders})",
        (source_id, *keep_ids),
    )
    conn.execute(
        "DELETE FROM events WHERE id NOT IN (SELECT event_id FROM event_sources)"
    )
    conn.commit()
    from .item_migration import migrate_legacy_events

    migrate_legacy_events(conn)
    return len(valid), skipped


def mark_source_success(conn: sqlite3.Connection, source_id: str, is_activity: bool) -> None:
    conn.execute(
        "UPDATE sources SET extract_status = ?, extract_error = NULL, extracted_at = ? "
        "WHERE source_id = ?",
        ("succeeded" if is_activity else "not_activity", utc_now_iso(), source_id),
    )
    conn.commit()


def mark_source_failed(conn: sqlite3.Connection, source_id: str, message: str) -> None:
    conn.execute(
        "UPDATE sources SET extract_status = 'failed', extract_error = ?, extracted_at = ? "
        "WHERE source_id = ?",
        (message[:500], utc_now_iso(), source_id),
    )
    conn.commit()


def event_as_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    source_ids = [
        item["source_id"]
        for item in conn.execute(
            "SELECT source_id FROM event_sources WHERE event_id = ? ORDER BY source_id",
            (row["id"],),
        ).fetchall()
    ]
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "start_at": row["start_at"],
        "end_at": row["end_at"],
        "registration_deadline": row["registration_deadline"],
        "venue": row["venue"],
        "eligibility_text": row["eligibility_text"],
        "registration_url": row["registration_url"],
        "review_status": row["review_status"],
        "review_reasons": json.loads(row["review_reasons_json"] or "[]"),
        "lifecycle_status": row["lifecycle_status"],
        "user_status": row["user_status"],
        "source_ids": source_ids,
        "evidence": json.loads(row["evidence_json"] or "[]"),
        "match_info": json.loads(row["match_info_json"] or "{}"),
        "updated_at": row["updated_at"],
    }


def get_event(conn: sqlite3.Connection, event_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    return event_as_dict(conn, row) if row else None


def list_events(
    conn: sqlite3.Connection,
    *,
    q: str | None = None,
    category: str | None = None,
    start_from: str | None = None,
    start_to: str | None = None,
    now_ts: float | None = None,
) -> list[dict[str, Any]]:
    """Return events following the first-round contract ordering rules."""
    explicit_range = bool(start_from or start_to)
    where: list[str] = []
    params: list[Any] = []

    if q:
        like = f"%{q.lower()}%"
        where.append("(LOWER(title) LIKE ? OR LOWER(COALESCE(venue, '')) LIKE ?)")
        params.extend([like, like])
    if category:
        where.append("category = ?")
        params.append(category)
    if start_from:
        where.append("start_ts IS NOT NULL AND start_ts >= ?")
        params.append(to_timestamp(start_from))
    if start_to:
        where.append("start_ts IS NOT NULL AND start_ts < ?")
        params.append(to_timestamp(start_to))
    if not explicit_range:
        where.append(
            "(start_ts IS NULL OR start_ts >= ?) AND lifecycle_status NOT IN ('cancelled','ended')"
        )
        params.append(now_ts if now_ts is not None else datetime.now(SHANGHAI).timestamp())

    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY (start_ts IS NULL), start_ts ASC, id ASC"
    rows = conn.execute(sql, params).fetchall()
    return [event_as_dict(conn, row) for row in rows]


def last_success_at(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT finished_at FROM sync_runs WHERE status = 'succeeded' AND mode = 'real' "
        "ORDER BY finished_at DESC LIMIT 1"
    ).fetchone()
    return row["finished_at"] if row else None


def create_run(conn: sqlite3.Connection, mode: str) -> str:
    run_id = f"job_{uuid.uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO sync_runs (id, mode, status, started_at) VALUES (?, ?, 'running', ?)",
        (run_id, mode, utc_now_iso()),
    )
    conn.commit()
    return run_id


def finish_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    status: str,
    error_code: str | None = None,
    error_message: str | None = None,
    sources_seen: int = 0,
    events_written: int = 0,
) -> None:
    conn.execute(
        "UPDATE sync_runs SET status = ?, finished_at = ?, error_code = ?, "
        "error_message = ?, sources_seen = ?, events_written = ? WHERE id = ?",
        (
            status,
            utc_now_iso(),
            error_code,
            error_message,
            sources_seen,
            events_written,
            run_id,
        ),
    )
    conn.commit()


def recover_interrupted_runs(conn: sqlite3.Connection) -> int:
    """On single-process startup, retire work whose in-memory thread died."""
    cursor = conn.execute(
        "UPDATE sync_runs SET status = 'failed', finished_at = ?, "
        "error_code = 'SYNC_INTERRUPTED', "
        "error_message = 'sync interrupted by process restart; retry is available' "
        "WHERE status = 'running'",
        (utc_now_iso(),),
    )
    conn.commit()
    return cursor.rowcount


def active_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM sync_runs WHERE status = 'running' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()


def latest_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM sync_runs ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
