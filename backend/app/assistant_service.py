"""Assemble assistant inputs from local data and validate C's response envelope.

Read-only: nothing here writes to the database. Candidate scope, source scope
and the response boundary are enforced by B so a stale or invented reference
can never reach the client.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .assistant_adapter import AssistantInvalid, run_answer, run_recommend
from .config import Settings
from .db import utc_now_iso

MAX_CANDIDATES = 50
MAX_SOURCES = 50

INSUFFICIENT_EVIDENCE_ANSWER = (
    "现有来源证据未能通过服务端核对，无法给出可核查的答案；请打开相关原文核对。"
)
UNVERIFIED_CITATION_WARNING = "回答中的引文均未通过服务端核对，已改为证据不足回复，且未展示任何操作建议。"
GREETING_ANSWER = "你好，我是 Muse。你可以告诉我事项名称和想了解的问题，例如「校园创意讲座在哪举行」；也可以点击「查看推荐事项」寻找相关来信。"
_GREETINGS = {"你好", "您好", "嗨", "哈喽", "早上好", "下午好", "晚上好", "hello", "hi", "hey"}
_SCHEDULE_WARNING = "答案来自用户手动录入日程，不是邮件或微信群原文。"

_ITEM_FIELDS = (
    "id", "kind", "relevance", "title", "summary", "category", "start_at", "end_at",
    "due_at", "venue", "eligibility_text", "lifecycle_status", "review_status",
    "review_reasons", "source_ids", "evidence", "match_info",
)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    ).fetchone() is not None


def _reference_now(settings: Settings) -> str:
    return settings.demo_reference_at if settings.fixture_mode else utc_now_iso()


def load_candidates(conn: sqlite3.Connection, limit: int = MAX_CANDIDATES) -> list[dict[str, Any]]:
    """Only active items, newest-source-agnostic, capped so the prompt stays bounded."""
    rows = conn.execute(
        "SELECT * FROM items WHERE lifecycle_status = 'active' ORDER BY id LIMIT ?", (limit,)
    ).fetchall()
    if not rows:
        return []
    ids = [row["id"] for row in rows]
    marks = ",".join("?" for _ in ids)
    links: dict[str, list[str]] = {item_id: [] for item_id in ids}
    for item_id, source_id in conn.execute(
        f"SELECT item_id, source_id FROM item_sources WHERE item_id IN ({marks}) ORDER BY source_id", ids
    ):
        links[item_id].append(source_id)
    return [
        {
            "id": row["id"],
            "kind": row["kind"],
            "relevance": row["relevance"],
            "title": row["title"],
            "summary": row["summary"],
            "category": row["category"],
            "start_at": row["start_at"],
            "end_at": row["end_at"],
            "due_at": row["due_at"],
            "venue": row["venue"],
            "eligibility_text": row["eligibility_text"],
            "lifecycle_status": row["lifecycle_status"],
            "review_status": row["review_status"],
            "review_reasons": json.loads(row["review_reasons_json"] or "[]"),
            "source_ids": links[row["id"]],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "match_info": json.loads(row["match_info_json"] or "{}"),
        }
        for row in rows
    ]


def load_context(conn: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    preferences: dict[str, Any] = {"interests": [], "goals": []}
    timezone = "Asia/Shanghai"
    if _has_table(conn, "preferences"):
        row = conn.execute("SELECT * FROM preferences WHERE singleton = 1").fetchone()
        if row is not None:
            preferences = {
                "interests": json.loads(row["interests_json"] or "[]"),
                "goals": json.loads(row["goals_json"] or "[]"),
                "background_text": row["background_text"],
            }
            timezone = row["timezone"] or timezone
    entries: list[dict[str, Any]] = []
    if _has_table(conn, "schedule_entries"):
        entries = [
            {
                "id": row["id"],
                "item_id": row["item_id"],
                "entry_type": row["entry_type"],
                "title": row["title"],
                "start_at": row["start_at"],
                "end_at": row["end_at"],
                "status": row["status"],
            }
            for row in conn.execute(
                "SELECT * FROM schedule_entries WHERE status != 'cancelled' ORDER BY start_ts"
            )
        ]
    return {
        "now": _reference_now(settings),
        "timezone": timezone,
        "preferences": preferences,
        "schedule_entries": entries,
    }


def load_sources(
    conn: sqlite3.Connection, source_ids: set[str], limit: int = MAX_SOURCES
) -> list[dict[str, Any]]:
    """Full body text for the candidates' own sources only."""
    if not source_ids:
        return []
    ids = sorted(source_ids)[:limit]
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT source_id, subject, sent_at, body_text FROM sources WHERE source_id IN ({marks})",
        ids,
    ).fetchall()
    return [
        {
            "source_id": row["source_id"],
            "subject": row["subject"],
            "sent_at": row["sent_at"],
            "body_text": row["body_text"],
        }
        for row in rows
    ]


def _schedule_query_score(message: str, title: str) -> int:
    """Match a question to a saved schedule title."""
    def normalize(value: str) -> str:
        return re.sub(r"[^\w\u3400-\u9fff]+", "", value.casefold())

    query, name = normalize(message), normalize(title)
    if not query or not name:
        return 0
    name = re.sub(r"^合成", "", name)
    if name and name in query:
        return 100
    if query in name and len(query) >= 2:
        return 80
    grams = {name[index:index + 2] for index in range(len(name) - 1)}
    hits = sum(gram in query for gram in grams)
    return hits * 5 if hits >= 2 else 0


def _schedule_answer(message: str, context: dict[str, Any]) -> dict[str, Any] | None:
    entries = context.get("schedule_entries")
    if not isinstance(entries, list):
        return None
    ranked = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("status") == "cancelled":
            continue
        title = entry.get("title")
        start_raw, end_raw = entry.get("start_at"), entry.get("end_at")
        if not isinstance(title, str) or not isinstance(start_raw, str) or not isinstance(end_raw, str):
            continue
        score = _schedule_query_score(message, title)
        if score:
            ranked.append((score, entry))
    ranked.sort(key=lambda value: (-value[0], value[1]["start_at"], value[1]["id"]))
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    entry = ranked[0][1]
    try:
        timezone = ZoneInfo(context.get("timezone") or "Asia/Shanghai")
        start = datetime.fromisoformat(entry["start_at"].replace("Z", "+00:00")).astimezone(timezone)
        end = datetime.fromisoformat(entry["end_at"].replace("Z", "+00:00")).astimezone(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        return None
    display_title = re.sub(r"^\[合成\]\s*", "", entry["title"])
    quote = f"{display_title} · {start:%Y-%m-%d %H:%M}–{end:%H:%M}"
    answer_time = f"{start.year}年{start.month}月{start.day}日 {start:%H:%M}–{end:%H:%M}"
    source_note = (
        _SCHEDULE_WARNING
        if entry.get("entry_type") in {"course", "personal"}
        else "答案来自个人日程中已确认的事项安排。"
    )
    return {
        "answer": f"{display_title}安排在 {answer_time}。",
        "citations": [],
        "schedule_citations": [{"schedule_id": entry["id"], "quote": quote}],
        "suggestions": [],
        "warnings": [source_note],
    }


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _clean_suggestions(raw: Any, candidate_ids: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    if not isinstance(raw, list):
        raise AssistantInvalid("assistant response must contain a suggestions list")
    cleaned: list[dict[str, Any]] = []
    dropped = 0
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            dropped += 1
            continue
        item_id = entry.get("item_id")
        if not isinstance(item_id, str) or item_id not in candidate_ids or item_id in seen:
            dropped += 1
            continue
        start, end = entry.get("proposed_start_at"), entry.get("proposed_end_at")
        if start is not None and _instant(start) is None:
            dropped += 1
            continue
        if end is not None and _instant(end) is None:
            dropped += 1
            continue
        if start is not None and end is not None and _instant(start) >= _instant(end):
            dropped += 1
            continue
        reasons = entry.get("review_reasons") or []
        if not isinstance(reasons, list) or any(not isinstance(reason, str) for reason in reasons):
            dropped += 1
            continue
        reason = entry.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            dropped += 1
            continue
        seen.add(item_id)
        cleaned.append({
            "item_id": item_id,
            "reason": reason,
            "proposed_start_at": start,
            "proposed_end_at": end,
            "review_reasons": list(reasons),
        })
    warnings = []
    if dropped:
        warnings.append(f"有 {dropped} 条建议未通过服务端核对，已隐藏。")
    return cleaned, warnings


def _clean_citations(
    raw: Any, source_ids: set[str], sources: list[dict[str, Any]]
) -> tuple[list[dict[str, str]], list[str]]:
    if not isinstance(raw, list):
        raise AssistantInvalid("assistant response must contain a citations list")
    bodies = {source["source_id"]: source["body_text"] for source in sources}
    subjects = {source["source_id"]: source.get("subject") or "" for source in sources}
    cleaned: list[dict[str, str]] = []
    dropped = 0
    for entry in raw:
        if not isinstance(entry, dict):
            dropped += 1
            continue
        source_id, quote = entry.get("source_id"), entry.get("quote")
        if (
            not isinstance(source_id, str) or source_id not in source_ids
            or not isinstance(quote, str) or not quote.strip()
            or (
                quote not in bodies.get(source_id, "")
                and quote not in subjects.get(source_id, "")
            )
        ):
            dropped += 1
            continue
        cleaned.append({"source_id": source_id, "quote": quote})
    warnings = []
    if dropped:
        warnings.append(f"有 {dropped} 条引文未通过服务端核对，已隐藏。")
    return cleaned, warnings


def _warnings(raw: Any) -> list[str]:
    values = raw or []
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise AssistantInvalid("assistant warnings must be a list of strings")
    return list(values)


def recommend(
    conn: sqlite3.Connection, settings: Settings, request: dict[str, Any]
) -> dict[str, Any]:
    candidates = load_candidates(conn)
    context = load_context(conn, settings)
    result = run_recommend(request, candidates, context)
    if not isinstance(result, dict):
        raise AssistantInvalid("assistant response must be an object")
    suggestions, warnings = _clean_suggestions(result.get("suggestions"), {item["id"] for item in candidates})
    baseline = {
        "data_mode": settings.mode,
        "suggestions": suggestions,
        "warnings": _warnings(result.get("warnings")) + warnings,
    }
    if request.get("ranking_mode", "rule") == "model":
        from .recommendation_model import rerank

        suggested_ids = {suggestion["item_id"] for suggestion in suggestions}
        selected = [item for item in candidates if item["id"] in suggested_ids]
        sources = load_sources(conn, {sid for item in selected for sid in item["source_ids"]})
        return {"data_mode": settings.mode, **rerank(request, baseline, selected, sources)}
    return {**baseline, "ranking": {"requested_mode": "rule", "used_mode": "rule", "status": "rule"}}


def chat(
    conn: sqlite3.Connection, settings: Settings, request: dict[str, Any]
) -> dict[str, Any]:
    greeting = re.sub(r"[\s，。！？、,.!?~～]+", "", request.get("message", "")).casefold()
    if greeting in _GREETINGS:
        return {
            "data_mode": settings.mode,
            "response_kind": "greeting",
            "answer": GREETING_ANSWER,
            "citations": [],
            "suggestions": [],
            "warnings": [],
        }
    candidates = load_candidates(conn)
    context = load_context(conn, settings)
    schedule_answer = _schedule_answer(request.get("message", ""), context)
    if schedule_answer is not None:
        return {"data_mode": settings.mode, **schedule_answer}
    source_ids = {sid for item in candidates for sid in item["source_ids"]}
    sources = load_sources(conn, source_ids)
    result = run_answer(request, candidates, sources, context)
    if not isinstance(result, dict):
        raise AssistantInvalid("assistant response must be an object")

    answer = result.get("answer")
    if not isinstance(answer, str):
        raise AssistantInvalid("assistant response must contain an answer string")
    raw_citations = result.get("citations") or []
    citations, citation_warnings = _clean_citations(raw_citations, source_ids, sources)
    suggestions, suggestion_warnings = _clean_suggestions(
        result.get("suggestions") or [], {item["id"] for item in candidates}
    )
    warnings = _warnings(result.get("warnings")) + citation_warnings + suggestion_warnings

    # Every citation C offered failed B's check: the factual answer is no longer
    # backed by anything the server can verify, so it must not be shown as an
    # answer, and actions that leaned on that evidence must be withdrawn. C's own
    # "evidence insufficient" reply (no citations supplied) is kept as-is.
    if raw_citations and not citations:
        return {
            "data_mode": settings.mode,
            "answer": INSUFFICIENT_EVIDENCE_ANSWER,
            "citations": [],
            "suggestions": [],
            "warnings": warnings + [UNVERIFIED_CITATION_WARNING],
        }
    return {
        "data_mode": settings.mode,
        "answer": answer,
        "citations": citations,
        "suggestions": suggestions,
        "warnings": warnings,
    }
