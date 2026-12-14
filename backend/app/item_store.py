"""Persist v0.2 item drafts and keep the legacy ``events`` projection in sync.

C's ``extract_items`` returns business drafts only. B owns IDs, revisions,
source links and user status:

* item identity is matched against the rows this source already produced
  (kind + title, refined by start/due), so retries, reordering and new
  insertions keep the same id and therefore the same ``user_status``;
* ``revision`` increases only when source content changes, never for user
  status or read activity;
* every ``activity`` item is mirrored into ``events`` with the *same* id so the
  legacy ``/api/events`` endpoints keep returning it without a second copy.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable

from .changes import record_change
from .db import to_timestamp, utc_now_iso

KINDS = {"activity", "learning_task", "teaching_change", "campus_affair", "general_notice"}
RELEVANCES = {"action_required", "opportunity", "informational", "unknown"}
REVIEW_STATUSES = {"ready", "needs_review"}

# Columns compared to decide whether a revision bump is warranted.
_CONTENT_COLUMNS = (
    "kind", "relevance", "title", "summary", "category", "start_at", "end_at",
    "due_at", "venue", "eligibility_text", "action_url", "lifecycle_status",
    "review_status", "review_reasons_json", "evidence_json", "change_info_json",
)


def _new_item_id(
    source_id: str, item: dict[str, Any], taken: set[str]
) -> str:
    """Deterministic id for a draft this source has not produced before."""
    raw = "|".join((
        source_id, item["kind"], item["title"],
        item["start_at"] or "", item["due_at"] or "",
    ))
    base = "item_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    candidate, suffix = base, 2
    while candidate in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    taken.add(candidate)
    return candidate


def _assign_rows(
    normalized: list[dict[str, Any]], existing: list[sqlite3.Row]
) -> dict[int, sqlite3.Row]:
    """Match the whole batch to existing rows, strongest identity first.

    Matching per draft in order lets an earlier changed draft steal a row that
    a later untouched draft matches exactly, which swaps ids and personal
    status. Pass 1 therefore reserves every exact match before any weak
    association is considered; a weak association is only used when exactly one
    row qualifies, never "the first one".
    """
    assigned: dict[int, sqlite3.Row] = {}
    unclaimed = list(existing)

    def claim(index: int, predicate, allow_duplicates: bool = False) -> None:
        candidates = [row for row in unclaimed if predicate(row)]
        if not candidates or (len(candidates) > 1 and not allow_duplicates):
            return
        candidates.sort(key=lambda row: row["id"])
        chosen = candidates[0]
        assigned[index] = chosen
        unclaimed.remove(chosen)

    def same_time(row: sqlite3.Row, item: dict[str, Any]) -> bool:
        return (
            row["title"] == item["title"]
            and row["start_at"] == item["start_at"]
            and row["due_at"] == item["due_at"]
        )

    # 1. Exact identity, including the kind.
    for index, item in enumerate(normalized):
        claim(
            index,
            lambda row, item=item: same_time(row, item) and row["kind"] == item["kind"],
            allow_duplicates=True,
        )
    # 2. Same title and time but reclassified (activity <-> learning_task).
    for index, item in enumerate(normalized):
        if index not in assigned:
            claim(index, lambda row, item=item: same_time(row, item))
    # 3. Same kind and title, time corrected.
    for index, item in enumerate(normalized):
        if index not in assigned:
            claim(
                index,
                lambda row, item=item: row["kind"] == item["kind"] and row["title"] == item["title"],
            )
    # 4. Same title only, when that is unambiguous.
    for index, item in enumerate(normalized):
        if index not in assigned:
            claim(index, lambda row, item=item: row["title"] == item["title"])
    return assigned


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _optional_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def normalize_item(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Validate one draft; return None when it cannot become an item."""
    if not isinstance(raw, dict):
        return None
    title = _text(raw.get("title"))
    if not title:
        return None
    kind = raw.get("kind")
    if kind not in KINDS:
        return None
    relevance = raw.get("relevance")
    if relevance not in RELEVANCES:
        relevance = "unknown"
    review_status = raw.get("review_status")
    if review_status not in REVIEW_STATUSES:
        review_status = "needs_review"
    reasons = raw.get("review_reasons") or []
    if not isinstance(reasons, list) or any(not isinstance(reason, str) for reason in reasons):
        reasons = []
    evidence = raw.get("evidence") or []
    if not isinstance(evidence, list):
        evidence = []
    clean_evidence = [
        {
            "source_id": entry["source_id"],
            "field": entry["field"],
            "quote": entry["quote"],
        }
        for entry in evidence
        if isinstance(entry, dict)
        and isinstance(entry.get("source_id"), str)
        and isinstance(entry.get("field"), str)
        and isinstance(entry.get("quote"), str)
    ]
    change_info = raw.get("change_info")
    if change_info is not None and not isinstance(change_info, dict):
        change_info = None
    start_at = _optional_text(raw.get("start_at"))
    end_at = _optional_text(raw.get("end_at"))
    due_at = _optional_text(raw.get("due_at"))
    return {
        "kind": kind,
        "relevance": relevance,
        "title": title,
        "summary": _text(raw.get("summary")),
        "category": _optional_text(raw.get("category")),
        "start_at": start_at,
        "start_ts": to_timestamp(start_at),
        "end_at": end_at,
        "due_at": due_at,
        "due_ts": to_timestamp(due_at),
        "venue": _optional_text(raw.get("venue")),
        "eligibility_text": _optional_text(raw.get("eligibility_text")),
        "action_url": _optional_text(raw.get("action_url")),
        "lifecycle_status": "active",
        "review_status": review_status,
        "review_reasons": reasons,
        "evidence": clean_evidence,
        "change_info": change_info,
    }


def _match_info(raw_change: dict[str, Any] | None) -> dict[str, Any]:
    """Unknown stays unknown; B never invents a free slot or eligibility."""
    return {
        "time_conflict": "unknown",
        "eligibility_status": "unknown",
        "reasons": ["尚未与个人时间及资格资料核对"],
    }


def _upsert_item(
    conn: sqlite3.Connection, item_id: str, source_id: str, item: dict[str, Any]
) -> bool:
    """Insert or update one item. Returns True when a row was written."""
    now = utc_now_iso()
    reasons_json = json.dumps(item["review_reasons"], ensure_ascii=False)
    evidence_json = json.dumps(item["evidence"], ensure_ascii=False)
    change_json = (
        json.dumps(item["change_info"], ensure_ascii=False)
        if item["change_info"] is not None else None
    )
    match_json = json.dumps(_match_info(item["change_info"]), ensure_ascii=False)
    conn.execute(
        """
        INSERT INTO items (id, revision, kind, relevance, title, summary, category,
                           start_at, start_ts, end_at, due_at, due_ts, venue,
                           eligibility_text, action_url, lifecycle_status,
                           review_status, review_reasons_json, evidence_json,
                           change_info_json, match_info_json, updated_at)
        VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            kind = excluded.kind,
            relevance = excluded.relevance,
            title = excluded.title,
            summary = excluded.summary,
            category = excluded.category,
            start_at = excluded.start_at,
            start_ts = excluded.start_ts,
            end_at = excluded.end_at,
            due_at = excluded.due_at,
            due_ts = excluded.due_ts,
            venue = excluded.venue,
            eligibility_text = excluded.eligibility_text,
            action_url = excluded.action_url,
            review_status = excluded.review_status,
            review_reasons_json = excluded.review_reasons_json,
            evidence_json = excluded.evidence_json,
            change_info_json = excluded.change_info_json,
            match_info_json = excluded.match_info_json,
            updated_at = excluded.updated_at,
            revision = items.revision + 1
        WHERE items.kind IS NOT excluded.kind
           OR items.relevance IS NOT excluded.relevance
           OR items.title IS NOT excluded.title
           OR items.summary IS NOT excluded.summary
           OR items.category IS NOT excluded.category
           OR items.start_at IS NOT excluded.start_at
           OR items.end_at IS NOT excluded.end_at
           OR items.due_at IS NOT excluded.due_at
           OR items.venue IS NOT excluded.venue
           OR items.eligibility_text IS NOT excluded.eligibility_text
           OR items.action_url IS NOT excluded.action_url
           OR items.review_status IS NOT excluded.review_status
           OR items.review_reasons_json IS NOT excluded.review_reasons_json
           OR items.evidence_json IS NOT excluded.evidence_json
           OR items.change_info_json IS NOT excluded.change_info_json
        """,
        (
            item_id, item["kind"], item["relevance"], item["title"], item["summary"],
            item["category"], item["start_at"], item["start_ts"], item["end_at"],
            item["due_at"], item["due_ts"], item["venue"], item["eligibility_text"],
            item["action_url"], "active", item["review_status"], reasons_json,
            evidence_json, change_json, match_json, now,
        ),
    )
    conn.execute(
        "INSERT OR IGNORE INTO item_sources (item_id, source_id) VALUES (?, ?)",
        (item_id, source_id),
    )
    return True


def _upsert_legacy_event(
    conn: sqlite3.Connection, item_id: str, source_id: str, item: dict[str, Any]
) -> None:
    """Mirror an activity into the legacy table, reusing the item id.

    A projection that is rebuilt after a reclassification starts from the item's
    current personal status, not the column default, so completed/interested is
    not silently lost.
    """
    row = conn.execute("SELECT user_status FROM items WHERE id = ?", (item_id,)).fetchone()
    user_status = row["user_status"] if row is not None else "undecided"
    conn.execute(
        """
        INSERT INTO events (id, title, category, start_at, start_ts, end_at,
                            registration_deadline, venue, eligibility_text,
                            registration_url, review_status, review_reasons_json,
                            lifecycle_status, user_status, evidence_json,
                            match_info_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?, ?, ?)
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
            item_id, item["title"], item["category"], item["start_at"], item["start_ts"],
            item["end_at"], item["due_at"], item["venue"], item["eligibility_text"],
            item["action_url"], item["review_status"],
            json.dumps(item["review_reasons"], ensure_ascii=False), user_status,
            json.dumps(item["evidence"], ensure_ascii=False),
            json.dumps(_match_info(item["change_info"]), ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    conn.execute(
        "INSERT OR IGNORE INTO event_sources (event_id, source_id) VALUES (?, ?)",
        (item_id, source_id),
    )


def save_items_for_source(
    conn: sqlite3.Connection, source_id: str, drafts: Iterable[dict[str, Any]]
) -> tuple[int, int]:
    """Persist one source's drafts. Returns (written, skipped).

    A rejected replacement (every draft unusable) leaves previous rows intact so
    a bad extraction never destroys good data; a genuinely empty result does
    clear this source's items. All writes happen in one transaction.
    """
    normalized: list[dict[str, Any]] = []
    skipped = 0
    for raw in drafts:
        item = normalize_item(raw)
        if item is None:
            skipped += 1
            continue
        normalized.append(item)

    if not normalized and skipped:
        return 0, skipped

    existing = [
        row for row in conn.execute(
            "SELECT i.* FROM items i JOIN item_sources s ON s.item_id = i.id "
            "WHERE s.source_id = ? ORDER BY i.id",
            (source_id,),
        )
    ]
    taken = {row[0] for row in conn.execute("SELECT id FROM items")}
    matched = _assign_rows(normalized, existing)
    assignments: list[tuple[str, dict[str, Any]]] = []
    for index, item in enumerate(normalized):
        claimed = matched.get(index)
        item_id = claimed["id"] if claimed is not None else _new_item_id(source_id, item, taken)
        assignments.append((item_id, item))
    keep = [item_id for item_id, _ in assignments]

    protected = _protected_item_ids(conn, keep)
    try:
        written = 0
        for item_id, item in assignments:
            before = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            _upsert_item(conn, item_id, source_id, item)
            if before is not None:
                revision = conn.execute(
                    "SELECT revision FROM items WHERE id = ?", (item_id,)
                ).fetchone()["revision"]
                if revision != before["revision"]:
                    # Same transaction: a rolled back write leaves no orphan notice.
                    record_change(conn, item_id, before, item, revision)
            if item["kind"] == "activity":
                _upsert_legacy_event(conn, item_id, source_id, item)
            else:
                # A reclassified item must not keep an activity projection.
                conn.execute("DELETE FROM events WHERE id = ?", (item_id,))
            written += 1
        _drop_stale_rows(conn, source_id, keep, protected)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return written, skipped


def _protected_item_ids(conn: sqlite3.Connection, keep: list[str]) -> set[str]:
    """Ids a confirmed schedule still references must survive cleanup."""
    if not _has_schedule(conn):
        return set()
    return {
        row[0]
        for row in conn.execute("SELECT DISTINCT item_id FROM schedule_entries WHERE item_id IS NOT NULL")
    } - set(keep)


def _drop_stale_rows(
    conn: sqlite3.Connection, source_id: str, keep: list[str], protected: set[str]
) -> None:
    """Remove rows this source no longer produces, including old v0.1 leftovers."""
    placeholders = ",".join("?" for _ in keep) or "''"
    stale_items = [
        row[0]
        for row in conn.execute(
            f"SELECT item_id FROM item_sources WHERE source_id = ? AND item_id NOT IN ({placeholders})",
            (source_id, *keep),
        )
    ]
    stale_events = [
        row[0]
        for row in conn.execute(
            f"SELECT event_id FROM event_sources WHERE source_id = ? AND event_id NOT IN ({placeholders})",
            (source_id, *keep),
        )
    ]
    doomed = {item_id for item_id in stale_items + stale_events if item_id not in protected}
    legacy = {
        f"item_legacy_{event_id}"
        for event_id in stale_events
        if f"item_legacy_{event_id}" not in protected
    }
    if doomed:
        marks = ",".join("?" for _ in doomed)
        conn.execute(f"DELETE FROM events WHERE id IN ({marks})", list(doomed))
        conn.execute(f"DELETE FROM items WHERE id IN ({marks})", list(doomed))
    if legacy:
        marks = ",".join("?" for _ in legacy)
        conn.execute(f"DELETE FROM items WHERE id IN ({marks})", list(legacy))


def _has_schedule(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schedule_entries'"
    ).fetchone() is not None
