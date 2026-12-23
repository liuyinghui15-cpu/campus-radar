"""Database access for sources, events and sync runs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Iterable, Sequence

from .db import SHANGHAI, to_timestamp, utc_now_iso
from .sources import (
    source_content_hash,
    source_id_for_message,
    validate_message,
)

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


def database_mode(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute("SELECT mode FROM database_mode WHERE singleton = 1").fetchone()
    except sqlite3.OperationalError:
        return None
    return row["mode"] if row is not None else None


def upsert_source_message(
    conn: sqlite3.Connection,
    *,
    source_type: str,
    account: str,
    folder: str,
    external_id: str,
    channel_label: str,
    subject: str,
    sent_at: str | None,
    received_at: str | None,
    body_text: str,
    links: Sequence[str],
    coverage_note: str = "",
    synced_at: str | None = None,
    uidvalidity: int = 0,
    uid: int = 0,
    attachments: list[dict] | None = None,
) -> sqlite3.Row:
    """Insert/update one normalised source; content changes reset extraction."""
    data = validate_message(
        source_type=source_type, account=account, folder=folder, external_id=external_id,
        channel_label=channel_label, subject=subject, sent_at=sent_at, received_at=received_at,
        body_text=body_text, links=list(links), coverage_note=coverage_note,
    )
    source_id = source_id_for_message(
        source_type, account, folder, external_id, uidvalidity=uidvalidity, uid=uid
    )
    hash_fields = dict(
        subject=subject, sent_at=sent_at, received_at=received_at,
        body_text=body_text, links=data["links"], channel_label=channel_label,
    )
    digest = source_content_hash(**hash_fields, coverage_note=coverage_note)
    legacy_digest = source_content_hash(**hash_fields)
    # Upgrade an unchanged legacy digest without resetting extraction. A changed
    # coverage note, including an OCR marker, still requires re-extraction.
    content_changed = """sources.content_hash IS NOT excluded.content_hash AND
        (sources.content_hash IS NOT ? OR sources.coverage_note IS NOT excluded.coverage_note)"""
    with conn:
        conn.execute(
            f"""
            INSERT INTO sources (source_id, account, folder, uidvalidity, uid, source_type,
                                 external_id, channel_label, subject, sent_at, received_at,
                                 synced_at, body_text, links_json, coverage_note, content_hash,
                                 imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source_type, account, folder, external_id) DO UPDATE SET
                channel_label = excluded.channel_label,
                subject = excluded.subject,
                sent_at = excluded.sent_at,
                received_at = excluded.received_at,
                synced_at = excluded.synced_at,
                body_text = excluded.body_text,
                links_json = excluded.links_json,
                coverage_note = excluded.coverage_note,
                extract_status = CASE WHEN {content_changed}
                                      THEN 'pending' ELSE sources.extract_status END,
                extract_error = CASE WHEN {content_changed}
                                     THEN NULL ELSE sources.extract_error END,
                extracted_at = CASE WHEN {content_changed}
                                    THEN NULL ELSE sources.extracted_at END,
                content_hash = excluded.content_hash
            """,
            (
                source_id, account, folder, uidvalidity, uid, source_type, external_id,
                channel_label, subject, sent_at, received_at, synced_at, body_text,
                json.dumps(data["links"], ensure_ascii=False), coverage_note, digest,
                utc_now_iso(),
                legacy_digest, legacy_digest, legacy_digest,
            ),
        )
        if attachments is not None:
            conn.execute("DELETE FROM mail_attachments WHERE source_id=?", (source_id,))
            conn.executemany(
                "INSERT INTO mail_attachments(source_id,attachment_id,metadata_json) VALUES (?,?,?)",
                [(source_id, value["id"], json.dumps(value, ensure_ascii=False)) for value in attachments],
            )
    row = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
    assert row is not None
    return row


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
    attachments: list[dict] | None = None,
) -> sqlite3.Row:
    """Insert/update one source mail; mail IDs and old fields stay compatible."""
    return upsert_source_message(
        conn,
        source_type="email",
        account=account,
        folder=folder,
        uidvalidity=uidvalidity,
        uid=uid,
        external_id=f"{uidvalidity}:{uid}",
        channel_label=f"邮箱/{folder}",
        subject=subject,
        sent_at=sent_at,
        received_at=received_at,
        body_text=body_text,
        links=links,
        coverage_note="",
        attachments=attachments,
        synced_at=utc_now_iso() if database_mode(conn) == "real" else None,
    )


def pending_sources(
    conn: sqlite3.Connection, limit: int = 50, *, source_ids: Sequence[str] | None = None,
) -> list[sqlite3.Row]:
    if source_ids is not None and not source_ids:
        return []
    sql = (
        "SELECT s.* FROM sources s WHERE s.extract_status IN ('pending', 'failed') "
        "AND (NOT EXISTS (SELECT 1 FROM group_scopes q WHERE q.source_type=s.source_type AND q.account=s.account) "
        "OR EXISTS (SELECT 1 FROM source_groups g WHERE g.source_type=s.source_type AND g.account=s.account "
        "AND g.folder=s.folder AND g.selected=1))"
    )
    params: list[Any] = []
    if source_ids is not None:
        sql += " AND s.source_id IN (" + ",".join("?" for _ in source_ids) + ")"
        params.extend(source_ids)
    sql += " ORDER BY s.imported_at, s.uid LIMIT ?"
    params.append(limit)
    return list(conn.execute(sql, params))


def pending_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM sources s WHERE s.extract_status IN ('pending', 'failed') "
        "AND (NOT EXISTS (SELECT 1 FROM group_scopes q WHERE q.source_type=s.source_type AND q.account=s.account) "
        "OR EXISTS (SELECT 1 FROM source_groups g WHERE g.source_type=s.source_type AND g.account=s.account "
        "AND g.folder=s.folder AND g.selected=1))"
    ).fetchone()
    return int(row["n"])


def get_source(conn: sqlite3.Connection, source_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()


def source_as_mail(row: sqlite3.Row, data_mode: str | None = None) -> dict[str, Any]:
    keys = set(row.keys())
    data: dict[str, Any] = {
        "source_id": row["source_id"],
        "subject": row["subject"],
        "sent_at": row["sent_at"],
        "received_at": row["received_at"],
        "body_text": row["body_text"],
        "links": json.loads(row["links_json"] or "[]"),
        "source_type": row["source_type"] if "source_type" in keys else "email",
        "external_id": row["external_id"] if "external_id" in keys else "",
        "channel_label": row["channel_label"] if "channel_label" in keys else "",
        "synced_at": row["synced_at"] if "synced_at" in keys else None,
        "coverage_note": row["coverage_note"] if "coverage_note" in keys else "",
    }
    if data_mode is not None:
        data["data_mode"] = data_mode
    return data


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


def last_success_at(conn: sqlite3.Connection, connection_id: str | None = None) -> str | None:
    sql = (
        "SELECT finished_at FROM sync_runs WHERE status = 'succeeded' AND mode = 'real' "
    )
    params: tuple[object, ...] = ()
    if connection_id is not None:
        sql += "AND connection_id = ? "
        params = (connection_id,)
    sql += "ORDER BY finished_at DESC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    return row["finished_at"] if row else None


def create_run(conn: sqlite3.Connection, mode: str, connection_id: str = "email-primary") -> str:
    run_id = f"job_{uuid.uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO sync_runs (id, mode, connection_id, status, started_at) "
        "VALUES (?, ?, ?, 'running', ?)",
        (run_id, mode, connection_id, utc_now_iso()),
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


def recover_interrupted_runs(
    conn: sqlite3.Connection,
    connection_id: str | None = None,
) -> int:
    """On single-process startup, retire work whose in-memory thread died."""
    where = "status = 'running'"
    params: tuple[str, ...] = ()
    if connection_id is not None:
        where += " AND connection_id = ?"
        params = (connection_id,)
    cursor = conn.execute(
        "UPDATE sync_runs SET status = 'failed', finished_at = ?, "
        "error_code = 'SYNC_INTERRUPTED', "
        "error_message = 'sync interrupted by process restart; retry is available' "
        f"WHERE {where}",
        (utc_now_iso(), *params),
    )
    conn.commit()
    return cursor.rowcount


def active_run(conn: sqlite3.Connection, connection_id: str | None = None) -> sqlite3.Row | None:
    sql = "SELECT * FROM sync_runs WHERE status = 'running' "
    params: tuple[object, ...] = ()
    if connection_id is not None:
        sql += "AND connection_id = ? "
        params = (connection_id,)
    sql += "ORDER BY rowid DESC LIMIT 1"
    return conn.execute(sql, params).fetchone()


def latest_run(conn: sqlite3.Connection, connection_id: str | None = None) -> sqlite3.Row | None:
    sql = "SELECT * FROM sync_runs "
    params: tuple[object, ...] = ()
    if connection_id is not None:
        sql += "WHERE connection_id = ? "
        params = (connection_id,)
    sql += "ORDER BY rowid DESC LIMIT 1"
    return conn.execute(sql, params).fetchone()
