"""Source-change candidates: generation, impact preview and user decisions.

The frozen contract lives in
``docs/tasks/B_变更候选接受拒绝_协议草案_2026-12-15.md``. Candidate generation
asks C's ``suggest_item_links``; this module never decides on its own and never
accepts a link without an explicit user decision. All decision side effects and
the candidate state change happen in one ``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

from .changes import record_change
from .db import utc_now_iso

LOGGER = logging.getLogger("campus_radar")

CANDIDATE_TYPES = {"update", "cancellation"}
CANDIDATE_STATUSES = {"pending", "accepted", "rejected", "superseded"}
POOL_LIMIT = 20

_SUGGEST_FIELDS = (
    "id", "kind", "title", "category", "start_at", "end_at", "due_at", "venue",
)
_CHANGE_WORDS = re.compile(r"(?:改期|更正|变更|取消|延期|补充|更新|通知|原定|调整)")
_CONSERVATIVE_MATCH = {
    "time_conflict": "unknown",
    "eligibility_status": "unknown",
    "reasons": ["尚未与个人时间及资格资料核对"],
}
_LIFECYCLE_FOR_EVENT = {
    "active": "scheduled",
    "cancelled": "cancelled",
    "ended": "ended",
    "unknown": "unknown",
}
_DECISION_FIELDS = {"candidate_id", "decision", "item_revision", "impact_token"}
_COPY_FIELDS = (
    "relevance", "title", "summary", "category", "start_at", "start_ts",
    "end_at", "due_at", "due_ts", "venue", "eligibility_text", "action_url",
    "review_status", "review_reasons_json",
)


class ChangeDecisionError(ValueError):
    """A user-facing decision failure that maps to one stable API error code."""

    def __init__(
        self, http_status: int, code: str, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.code = code
        self.extra = extra or {}


def backup_before_change_candidates_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "items" not in names or "change_candidates" in names:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-change-candidates-v03.bak")
    if target.exists():
        raise ValueError(
            f"change candidates migration backup already exists: {target}; inspect manually"
        )
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    return target


def _parse_list(text: Any) -> list:
    if not text:
        return []
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _load_change_info(row: sqlite3.Row) -> dict[str, Any] | None:
    try:
        value = json.loads(row["change_info_json"]) if row["change_info_json"] else None
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def candidate_id(item_id: str, revision: int, change_type: str, related_ids: list[str]) -> str:
    raw = json.dumps(
        [item_id, revision, change_type, sorted(set(related_ids))],
        ensure_ascii=False, separators=(",", ":"),
    )
    return "cand_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _title_key(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"^\s*\[[^\]]+\]\s*", "", value).casefold()
    text = _CHANGE_WORDS.sub("", text)
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def _candidate_pool(conn: sqlite3.Connection, item_row: sqlite3.Row) -> list[dict[str, Any]]:
    info = _load_change_info(item_row)
    explicit: list[str] = []
    if info and isinstance(info.get("related_item_ids"), list):
        explicit = [x for x in info["related_item_ids"] if isinstance(x, str) and x]
    selected: list[sqlite3.Row] = []
    seen: set[str] = set()
    if explicit:
        marks = ",".join("?" for _ in explicit)
        rows = conn.execute(
            f"SELECT * FROM items WHERE id IN ({marks}) AND id != ? "
            "AND lifecycle_status = 'active'",
            (*explicit, item_row["id"]),
        ).fetchall()
        by_id = {row["id"]: row for row in rows}
        for ident in explicit:
            row = by_id.get(ident)
            if row is not None and ident not in seen:
                selected.append(row)
                seen.add(ident)
    remaining = POOL_LIMIT - len(selected)
    if remaining > 0:
        rows = list(conn.execute(
            "SELECT * FROM items WHERE id != ? AND kind = ? AND lifecycle_status = 'active'",
            (item_row["id"], item_row["kind"]),
        ))
        target_key = _title_key(item_row["title"])
        our_ts = item_row["start_ts"] if item_row["start_ts"] is not None else item_row["due_ts"]

        def rank(row: sqlite3.Row) -> tuple[int, float]:
            same_title = 0 if target_key and _title_key(row["title"]) == target_key else 1
            other_ts = row["start_ts"] if row["start_ts"] is not None else row["due_ts"]
            distance = (
                abs(our_ts - other_ts)
                if our_ts is not None and other_ts is not None else float("inf")
            )
            return same_title, distance

        rows.sort(key=lambda row: row["updated_at"], reverse=True)
        rows.sort(key=rank)
        for row in rows:
            if len(selected) >= POOL_LIMIT:
                break
            if row["id"] in seen:
                continue
            selected.append(row)
            seen.add(row["id"])
    return [{field: row[field] for field in _SUGGEST_FIELDS} for row in selected[:POOL_LIMIT]]


def _draft(item_row: sqlite3.Row) -> dict[str, Any]:
    return {
        "kind": item_row["kind"], "title": item_row["title"],
        "category": item_row["category"], "start_at": item_row["start_at"],
        "end_at": item_row["end_at"], "due_at": item_row["due_at"],
        "venue": item_row["venue"], "change_info": _load_change_info(item_row),
        "review_status": item_row["review_status"],
    }


def _suggest(draft: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    try:
        from .matching import suggest_item_links
    except Exception:
        return None
    try:
        return suggest_item_links(draft, candidates)
    except Exception as exc:  # C's failure must not fail the source sync
        LOGGER.warning("change candidate suggestion failed: %s", type(exc).__name__)
        return None


def _refresh_item(conn: sqlite3.Connection, item_row: sqlite3.Row) -> None:
    pool = _candidate_pool(conn, item_row)
    result = _suggest(_draft(item_row), pool)
    if result is None:
        return
    now = utc_now_iso()
    new_id: str | None = None
    payload: tuple[str, list[str], list[str], str] | None = None
    if isinstance(result, dict):
        change_type = result.get("change_type")
        related_raw = result.get("related_item_ids")
        pool_ids = {candidate["id"] for candidate in pool}
        if (
            change_type in CANDIDATE_TYPES
            and isinstance(related_raw, list)
            and all(isinstance(x, str) and x for x in related_raw)
            and all(x in pool_ids for x in related_raw)
        ):
            related = list(dict.fromkeys(related_raw))
            reasons_raw = result.get("reasons")
            reasons = (
                [reason for reason in reasons_raw if isinstance(reason, str)]
                if isinstance(reasons_raw, list) else []
            )
            review = result.get("review_status")
            if review not in {"ready", "needs_review"}:
                review = "needs_review"
            new_id = candidate_id(item_row["id"], item_row["revision"], change_type, related)
            payload = (change_type, related, reasons, review)
    for row in conn.execute(
        "SELECT id, status FROM change_candidates WHERE item_id = ?", (item_row["id"],)
    ).fetchall():
        if row["id"] != new_id and row["status"] == "pending":
            conn.execute(
                "UPDATE change_candidates SET status = 'superseded', updated_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (now, row["id"]),
            )
    if new_id is None or payload is None:
        return
    change_type, related, reasons, review = payload
    existing = conn.execute(
        "SELECT status FROM change_candidates WHERE id = ?", (new_id,)
    ).fetchone()
    if existing is None:
        conn.execute(
            """INSERT INTO change_candidates
               (id, item_id, notice_item_revision, change_type, related_item_ids_json,
                reasons_json, review_status, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
            (
                new_id, item_row["id"], item_row["revision"], change_type,
                json.dumps(related, ensure_ascii=False),
                json.dumps(reasons, ensure_ascii=False), review, now, now,
            ),
        )
    elif existing["status"] == "pending":
        conn.execute(
            "UPDATE change_candidates SET reasons_json = ?, review_status = ?, updated_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (json.dumps(reasons, ensure_ascii=False), review, now, new_id),
        )


def refresh_candidates_for_source(conn: sqlite3.Connection, source_id: str) -> None:
    """Recompute suggestions for this source's items and commit.

    Existing terminal decisions are never overwritten; C failures leave prior
    candidate state untouched and never fail the source.
    """
    rows = conn.execute(
        "SELECT i.* FROM items i JOIN item_sources s ON s.item_id = i.id "
        "WHERE s.source_id = ? ORDER BY i.id",
        (source_id,),
    ).fetchall()
    for row in rows:
        try:
            _refresh_item(conn, row)
        except Exception as exc:
            LOGGER.warning("change candidate refresh failed: %s", type(exc).__name__)
    conn.commit()


def _candidate_row_for_item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM change_candidates WHERE item_id = ? "
        "ORDER BY notice_item_revision DESC, created_at DESC, id DESC LIMIT 1",
        (item_id,),
    ).fetchone()


def _impact(conn: sqlite3.Connection, target_id: str) -> tuple[list[str], list[str]]:
    schedule_ids = [
        row["id"] for row in conn.execute(
            "SELECT id FROM schedule_entries WHERE item_id = ? AND status != 'cancelled' "
            "ORDER BY id",
            (target_id,),
        )
    ]
    if schedule_ids:
        marks = ",".join("?" for _ in schedule_ids)
        rows = conn.execute(
            "SELECT id FROM reminders WHERE status IN ('pending', 'failed') AND "
            f"(schedule_id IN ({marks}) OR (schedule_id IS NULL AND item_id = ?)) ORDER BY id",
            (*schedule_ids, target_id),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM reminders WHERE status IN ('pending', 'failed') AND "
            "schedule_id IS NULL AND item_id = ? ORDER BY id",
            (target_id,),
        ).fetchall()
    return schedule_ids, sorted({row["id"] for row in rows})


def _impact_token(
    candidate_row: sqlite3.Row, item_row: sqlite3.Row, target_row: sqlite3.Row,
    schedule_ids: list[str], reminder_ids: list[str],
) -> str:
    payload = {
        "v": 1,
        "candidate_id": candidate_row["id"],
        "notice_item_id": item_row["id"],
        "notice_item_revision": item_row["revision"],
        "change_type": candidate_row["change_type"],
        "target_item_id": target_row["id"],
        "target_revision": target_row["revision"],
        "schedule_ids": sorted(schedule_ids),
        "reminder_ids": sorted(reminder_ids),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _evaluate(
    conn: sqlite3.Connection, item_row: sqlite3.Row, candidate_row: sqlite3.Row
) -> dict[str, Any]:
    evaluation: dict[str, Any] = {
        "acceptable": False, "impact_preview": None, "impact_token": None,
        "target": None, "schedule_ids": [], "reminder_ids": [],
    }
    if candidate_row["status"] != "pending":
        return evaluation
    if candidate_row["change_type"] not in CANDIDATE_TYPES:
        return evaluation
    if candidate_row["notice_item_revision"] != item_row["revision"]:
        return evaluation
    related = _parse_list(candidate_row["related_item_ids_json"])
    if len(related) != 1 or not isinstance(related[0], str):
        return evaluation
    if related[0] == item_row["id"]:
        return evaluation
    target = conn.execute("SELECT * FROM items WHERE id = ?", (related[0],)).fetchone()
    if (
        target is None or target["kind"] != item_row["kind"]
        or target["lifecycle_status"] != "active"
    ):
        return evaluation
    if candidate_row["change_type"] == "update":
        referenced = conn.execute(
            "SELECT 1 FROM schedule_entries WHERE item_id = ? LIMIT 1", (item_row["id"],)
        ).fetchone()
        if referenced is not None:
            return evaluation
    evaluation["acceptable"] = True
    evaluation["target"] = target
    if candidate_row["change_type"] == "cancellation":
        schedule_ids, reminder_ids = _impact(conn, target["id"])
        evaluation["schedule_ids"] = schedule_ids
        evaluation["reminder_ids"] = reminder_ids
        evaluation["impact_preview"] = {
            "schedule_ids": schedule_ids, "schedule_count": len(schedule_ids),
            "reminder_ids": reminder_ids, "reminder_count": len(reminder_ids),
        }
        evaluation["impact_token"] = _impact_token(
            candidate_row, item_row, target, schedule_ids, reminder_ids
        )
    return evaluation


def candidate_to_dict(
    conn: sqlite3.Connection, candidate_row: sqlite3.Row, item_row: sqlite3.Row,
    evaluation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    evaluation = evaluation or _evaluate(conn, item_row, candidate_row)
    return {
        "id": candidate_row["id"],
        "change_type": candidate_row["change_type"],
        "related_item_ids": _parse_list(candidate_row["related_item_ids_json"]),
        "reasons": _parse_list(candidate_row["reasons_json"]),
        "review_status": candidate_row["review_status"],
        "status": candidate_row["status"],
        "created_at": candidate_row["created_at"],
        "decided_at": candidate_row["decided_at"],
        "acceptable": evaluation["acceptable"],
        "impact_preview": evaluation["impact_preview"],
        "impact_token": evaluation["impact_token"],
    }


def candidate_for_item(conn: sqlite3.Connection, item_id: str) -> dict[str, Any] | None:
    item_row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item_row is None:
        return None
    candidate_row = _candidate_row_for_item(conn, item_id)
    if candidate_row is None:
        return None
    return candidate_to_dict(conn, candidate_row, item_row)


def _terminal_candidate(
    candidate_row: sqlite3.Row, status: str, decided_at: str
) -> dict[str, Any]:
    return {
        "id": candidate_row["id"],
        "change_type": candidate_row["change_type"],
        "related_item_ids": _parse_list(candidate_row["related_item_ids_json"]),
        "reasons": _parse_list(candidate_row["reasons_json"]),
        "review_status": candidate_row["review_status"],
        "status": status,
        "created_at": candidate_row["created_at"],
        "decided_at": decided_at,
        "acceptable": False,
        "impact_preview": None,
        "impact_token": None,
    }


def _write_event_projection(conn: sqlite3.Connection, item_after: dict[str, Any], now: str) -> None:
    ident = item_after["id"]
    if item_after["kind"] != "activity":
        conn.execute("DELETE FROM events WHERE id = ?", (ident,))
        return
    lifecycle = _LIFECYCLE_FOR_EVENT.get(item_after["lifecycle_status"], "unknown")
    conn.execute(
        """INSERT INTO events (id, title, category, start_at, start_ts, end_at,
                               registration_deadline, venue, eligibility_text,
                               registration_url, review_status, review_reasons_json,
                               lifecycle_status, user_status, evidence_json,
                               match_info_json, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (id) DO UPDATE SET
               title = excluded.title, category = excluded.category,
               start_at = excluded.start_at, start_ts = excluded.start_ts,
               end_at = excluded.end_at, registration_deadline = excluded.registration_deadline,
               venue = excluded.venue, eligibility_text = excluded.eligibility_text,
               registration_url = excluded.registration_url,
               review_status = excluded.review_status,
               review_reasons_json = excluded.review_reasons_json,
               lifecycle_status = excluded.lifecycle_status,
               evidence_json = excluded.evidence_json,
               match_info_json = excluded.match_info_json,
               updated_at = excluded.updated_at""",
        (
            ident, item_after["title"], item_after["category"], item_after["start_at"],
            item_after["start_ts"], item_after["end_at"], item_after["due_at"],
            item_after["venue"], item_after["eligibility_text"], item_after["action_url"],
            item_after["review_status"], item_after["review_reasons_json"], lifecycle,
            item_after["user_status"], item_after["evidence_json"],
            item_after["match_info_json"], now,
        ),
    )


def _apply_update(
    conn: sqlite3.Connection, item_row: sqlite3.Row, target_row: sqlite3.Row,
    candidate_row: sqlite3.Row,
) -> dict[str, Any]:
    from .item_store import _CONTENT_COLUMNS

    now = utc_now_iso()
    notice_id = item_row["id"]
    target_id = target_row["id"]
    after = dict(target_row)
    for field in _COPY_FIELDS:
        after[field] = item_row[field]
    after["evidence_json"] = "[]"
    after["change_info_json"] = None
    after["match_info_json"] = json.dumps(_CONSERVATIVE_MATCH, ensure_ascii=False)
    changed = any(
        (target_row[column] or "") != (after[column] or "") for column in _CONTENT_COLUMNS
    )
    revision = target_row["revision"] + 1 if changed else target_row["revision"]
    conn.execute(
        """UPDATE items SET relevance = ?, title = ?, summary = ?, category = ?,
               start_at = ?, start_ts = ?, end_at = ?, due_at = ?, due_ts = ?,
               venue = ?, eligibility_text = ?, action_url = ?, review_status = ?,
               review_reasons_json = ?, evidence_json = '[]', change_info_json = NULL,
               match_info_json = ?, revision = ?, updated_at = ? WHERE id = ?""",
        (
            after["relevance"], after["title"], after["summary"], after["category"],
            after["start_at"], after["start_ts"], after["end_at"], after["due_at"],
            after["due_ts"], after["venue"], after["eligibility_text"], after["action_url"],
            after["review_status"], after["review_reasons_json"], after["match_info_json"],
            revision, now, target_id,
        ),
    )
    notice_sources = [
        row["source_id"] for row in conn.execute(
            "SELECT source_id FROM item_sources WHERE item_id = ? ORDER BY source_id",
            (notice_id,),
        )
    ]
    for source_id in notice_sources:
        conn.execute(
            "INSERT OR IGNORE INTO item_sources (item_id, source_id) VALUES (?, ?)",
            (target_id, source_id),
        )
    _write_event_projection(conn, after, now)
    all_sources = [
        row["source_id"] for row in conn.execute(
            "SELECT source_id FROM item_sources WHERE item_id = ? ORDER BY source_id",
            (target_id,),
        )
    ]
    if after["kind"] == "activity":
        for source_id in all_sources:
            conn.execute(
                "INSERT OR IGNORE INTO event_sources (event_id, source_id) VALUES (?, ?)",
                (target_id, source_id),
            )
    conn.execute(
        "UPDATE notifications SET item_id = ? WHERE item_id = ?", (target_id, notice_id)
    )
    notice_reminders = [
        row["id"] for row in conn.execute(
            "SELECT id FROM reminders WHERE item_id = ? AND status IN ('pending', 'failed') "
            "ORDER BY id",
            (notice_id,),
        )
    ]
    if notice_reminders:
        marks = ",".join("?" for _ in notice_reminders)
        conn.execute(
            f"UPDATE reminders SET status = 'cancelled', updated_at = ? WHERE id IN ({marks})",
            (now, *notice_reminders),
        )
    conn.execute(
        "UPDATE change_candidates SET status = 'superseded', updated_at = ? "
        "WHERE item_id = ? AND status = 'pending' AND id != ?",
        (now, notice_id, candidate_row["id"]),
    )
    conn.execute("DELETE FROM events WHERE id = ?", (notice_id,))
    conn.execute("DELETE FROM item_sources WHERE item_id = ?", (notice_id,))
    conn.execute("DELETE FROM items WHERE id = ?", (notice_id,))
    notification_id = None
    if changed:
        after_visible = dict(after)
        after_visible["kind"] = target_row["kind"]
        after_visible["lifecycle_status"] = target_row["lifecycle_status"]
        notification_id = record_change(conn, target_id, target_row, after_visible, revision)
    return {
        "merged_into": target_id,
        "target_item_ids": [target_id],
        "schedule_ids_cancelled": [],
        "reminder_ids_cancelled": notice_reminders,
        "notification_id": notification_id,
    }


def _apply_cancellation(
    conn: sqlite3.Connection, item_row: sqlite3.Row, target_row: sqlite3.Row,
    evaluation: dict[str, Any],
) -> dict[str, Any]:
    now = utc_now_iso()
    target_id = target_row["id"]
    revision = target_row["revision"] + 1
    conn.execute(
        "UPDATE items SET lifecycle_status = 'cancelled', revision = ?, updated_at = ? "
        "WHERE id = ?",
        (revision, now, target_id),
    )
    after = dict(target_row)
    after["lifecycle_status"] = "cancelled"
    after["revision"] = revision
    _write_event_projection(conn, after, now)
    notification_id = record_change(conn, target_id, target_row, after, revision)
    schedule_ids = evaluation["schedule_ids"]
    for schedule_id in schedule_ids:
        conn.execute(
            "UPDATE schedule_entries SET status = 'cancelled', updated_at = ? "
            "WHERE id = ? AND status != 'cancelled'",
            (now, schedule_id),
        )
    reminder_ids = evaluation["reminder_ids"]
    if reminder_ids:
        marks = ",".join("?" for _ in reminder_ids)
        conn.execute(
            f"UPDATE reminders SET status = 'cancelled', updated_at = ? "
            f"WHERE id IN ({marks}) AND status IN ('pending', 'failed')",
            (now, *reminder_ids),
        )
    return {
        "merged_into": None,
        "target_item_ids": [target_id],
        "schedule_ids_cancelled": schedule_ids,
        "reminder_ids_cancelled": reminder_ids,
        "notification_id": notification_id,
    }


def decide_change(
    conn: sqlite3.Connection, item_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Apply one explicit accept/reject decision, idempotently."""
    if not isinstance(payload, dict) or set(payload) - _DECISION_FIELDS:
        raise ChangeDecisionError(
            422, "INVALID_CHANGE_DECISION", "change decision body contains invalid fields"
        )
    candidate_input = payload.get("candidate_id")
    decision = payload.get("decision")
    item_revision = payload.get("item_revision")
    token = payload.get("impact_token")
    if not isinstance(candidate_input, str) or not candidate_input.strip():
        raise ChangeDecisionError(
            422, "INVALID_CHANGE_DECISION", "candidate_id must be a nonempty string"
        )
    if decision not in ("accept", "reject"):
        raise ChangeDecisionError(
            422, "INVALID_CHANGE_DECISION", "decision must be accept or reject"
        )
    if type(item_revision) is not int or item_revision < 1:
        raise ChangeDecisionError(
            422, "INVALID_CHANGE_DECISION", "item_revision must be a positive integer"
        )
    if token is not None and (not isinstance(token, str) or not token.strip()):
        raise ChangeDecisionError(
            422, "INVALID_CHANGE_DECISION", "impact_token must be a nonempty string or null"
        )
    conn.execute("BEGIN IMMEDIATE")
    try:
        item_row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        candidate = conn.execute(
            "SELECT * FROM change_candidates WHERE id = ? AND item_id = ?",
            (candidate_input.strip(), item_id),
        ).fetchone()
        wanted_status = "accepted" if decision == "accept" else "rejected"
        if candidate is not None:
            if candidate["status"] in ("accepted", "rejected"):
                if candidate["status"] == wanted_status:
                    stored = candidate["result_json"]
                    conn.rollback()
                    return json.loads(stored) if stored else {}
                raise ChangeDecisionError(
                    409, "CANDIDATE_ALREADY_DECIDED",
                    "this change candidate already has the opposite decision",
                )
            if candidate["status"] == "superseded":
                raise ChangeDecisionError(
                    409, "CANDIDATE_SUPERSEDED", "this change candidate has been superseded"
                )
        if item_row is None:
            raise ChangeDecisionError(404, "ITEM_NOT_FOUND", "item not found")
        if candidate is None:
            raise ChangeDecisionError(404, "CANDIDATE_NOT_FOUND", "change candidate not found")
        if item_row["revision"] != item_revision or candidate["notice_item_revision"] != item_row["revision"]:
            raise ChangeDecisionError(
                409, "ITEM_REVISION_STALE",
                "refresh the item before deciding; its revision changed",
            )
        now = utc_now_iso()
        if decision == "reject":
            if token is not None:
                raise ChangeDecisionError(
                    422, "INVALID_CHANGE_DECISION",
                    "impact_token is only valid when accepting a cancellation",
                )
            response = {
                "candidate": _terminal_candidate(candidate, "rejected", now),
                "results": {
                    "merged_into": None, "target_item_ids": [],
                    "schedule_ids_cancelled": [], "reminder_ids_cancelled": [],
                    "notification_id": None,
                },
            }
            stored = json.dumps(response, ensure_ascii=False)
            cursor = conn.execute(
                "UPDATE change_candidates SET status = 'rejected', decided_at = ?, "
                "updated_at = ?, result_json = ? WHERE id = ? AND status = 'pending'",
                (now, now, stored, candidate["id"]),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("change candidate changed during decision")
            conn.commit()
            return json.loads(stored)
        evaluation = _evaluate(conn, item_row, candidate)
        if candidate["change_type"] == "update":
            if token is not None:
                raise ChangeDecisionError(
                    422, "INVALID_CHANGE_DECISION",
                    "impact_token is only valid when accepting a cancellation",
                )
            if not evaluation["acceptable"]:
                raise ChangeDecisionError(
                    409, "CANDIDATE_NOT_ACCEPTABLE",
                    "this candidate cannot be accepted; refresh and review the target item",
                )
            results = _apply_update(conn, item_row, evaluation["target"], candidate)
        else:
            if token is None:
                raise ChangeDecisionError(
                    422, "INVALID_CHANGE_DECISION",
                    "impact_token is required when accepting a cancellation",
                )
            if (
                not evaluation["acceptable"]
                or token != evaluation["impact_token"]
            ):
                fresh = candidate_to_dict(conn, candidate, item_row, evaluation)
                conn.rollback()
                raise ChangeDecisionError(
                    409, "IMPACT_CHANGED",
                    "the cancellation impact changed; review the new preview and confirm again",
                    {
                        "candidate": fresh,
                        "impact_preview": fresh["impact_preview"],
                        "impact_token": fresh["impact_token"],
                    },
                )
            results = _apply_cancellation(conn, item_row, evaluation["target"], evaluation)
        response = {
            "candidate": _terminal_candidate(candidate, wanted_status, now),
            "results": results,
        }
        stored = json.dumps(response, ensure_ascii=False)
        cursor = conn.execute(
            "UPDATE change_candidates SET status = ?, decided_at = ?, updated_at = ?, "
            "result_json = ? WHERE id = ? AND status = 'pending'",
            (wanted_status, now, now, stored, candidate["id"]),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("change candidate changed during decision")
        conn.commit()
        return json.loads(stored)
    except ChangeDecisionError:
        conn.rollback()
        raise
    except BaseException:
        conn.rollback()
        raise
