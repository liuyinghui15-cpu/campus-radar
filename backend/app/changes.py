"""Turn an item revision bump into one ``change`` message-centre entry.

The data contract says a source change must produce a notification instead of
silently rewriting an already confirmed schedule. B already bumps
``items.revision`` only when source content changes, so this module records
*what* changed as a short summary; the page keeps the full text.

Only user-visible fields produce a notification. A bump caused solely by
internal extraction detail (evidence quotes, review reasons, change info)
still increments the revision but does not notify, otherwise a re-extraction
with identical facts would fill the message centre.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import utc_now_iso

CHANGE_KIND = "change"

KIND_LABELS = {
    "activity": "活动",
    "learning_task": "学习任务",
    "teaching_change": "教学变更",
    "campus_affair": "校园事务",
    "general_notice": "通知",
}
RELEVANCE_LABELS = {
    "action_required": "需要行动",
    "opportunity": "机会",
    "informational": "信息",
    "unknown": "未知",
}
REVIEW_LABELS = {
    # `ready` means extraction/schema validation passed; it is NOT a human or
    # user verification, so the label must not read as "confirmed/reviewed".
    "ready": "已整理",
    "needs_review": "待核对",
}
LIFECYCLE_LABELS = {
    "active": "进行中",
    "cancelled": "已取消",
    "ended": "已结束",
    "unknown": "未知",
}

# Fields worth telling the user about, in reading order. Internal columns
# (evidence/review reasons/change info) are intentionally absent.
_VISIBLE_FIELDS = (
    ("title", "标题"),
    ("kind", "类型"),
    ("category", "分类"),
    ("relevance", "相关度"),
    ("start_at", "开始时间"),
    ("end_at", "结束时间"),
    ("due_at", "截止时间"),
    ("venue", "地点"),
    ("eligibility_text", "参与条件"),
    ("action_url", "链接"),
    ("summary", "摘要"),
    ("review_status", "审核状态"),
    ("lifecycle_status", "状态"),
)

_MAX_VALUE = 60
_MAX_LINES = 4


def _shown(field: str, value: Any) -> str:
    if value is None or value == "":
        return "（空）"
    if field == "kind":
        return KIND_LABELS.get(str(value), str(value))
    if field == "relevance":
        return RELEVANCE_LABELS.get(str(value), str(value))
    if field == "review_status":
        return REVIEW_LABELS.get(str(value), str(value))
    if field == "lifecycle_status":
        return LIFECYCLE_LABELS.get(str(value), str(value))
    text = " ".join(str(value).split())
    if len(text) > _MAX_VALUE:
        text = text[:_MAX_VALUE] + "…"
    return text


def diff_fields(before: sqlite3.Row, after: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Return ``(label, old, new)`` for every user-visible field that changed."""
    changes: list[tuple[str, str, str]] = []
    for field, label in _VISIBLE_FIELDS:
        old = before[field]
        new = after.get(field)
        if (old or "") != (new or ""):
            changes.append((label, _shown(field, old), _shown(field, new)))
    return changes


def notification_id(item_id: str, revision: int) -> str:
    """Deterministic id: one notification per item revision, so a retry cannot duplicate it."""
    return f"ntf_change_{item_id}_r{revision}"


def body_for(changes: list[tuple[str, str, str]]) -> str:
    lines = [f"{label}：{old} → {new}" for label, old, new in changes[:_MAX_LINES]]
    if len(changes) > _MAX_LINES:
        lines.append(f"等共 {len(changes)} 项变化")
    return "；".join(lines)


def record_change(
    conn: sqlite3.Connection,
    item_id: str,
    before: sqlite3.Row,
    after: dict[str, Any],
    revision: int,
) -> str | None:
    """Insert the ``change`` notification for this bump; return its id.

    No commit here: the caller keeps the item update, the legacy projection and
    the notification in one transaction. Returns ``None`` when nothing the user
    sees changed, or when this revision was already recorded.
    """
    changes = diff_fields(before, after)
    if not changes:
        return None
    title = after.get("title") or before["title"]
    body = body_for(changes)
    ident = notification_id(item_id, revision)
    cursor = conn.execute(
        "INSERT OR IGNORE INTO notifications (id, kind, item_id, title, body, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (ident, CHANGE_KIND, item_id, f"「{title}」有更新", body, utc_now_iso()),
    )
    return ident if cursor.rowcount else None
