"""Strict local validation and canonicalization for model JSON output."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .errors import ExtractionValidationError

TZ = ZoneInfo("Asia/Shanghai")
KINDS = {"activity", "learning_task", "teaching_change", "campus_affair", "general_notice"}
RELEVANCE = {"action_required", "opportunity", "informational", "unknown"}
FIELDS = {
    "kind", "relevance", "title", "summary", "category", "start_at", "end_at", "due_at",
    "venue", "eligibility_text", "action_url", "review_status", "review_reasons", "evidence", "change_info",
}
DATE_FIELDS = {"start_at", "end_at", "due_at"}


def _decode(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raise ExtractionValidationError("model response must be a JSON object or string")
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ExtractionValidationError("model response is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ExtractionValidationError("model JSON root must be an object")
    return value


def _date(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ExtractionValidationError(f"{field} must be an ISO8601 string or null")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExtractionValidationError(f"{field} is not valid ISO8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ExtractionValidationError(f"{field} must include a timezone offset")
    return parsed.astimezone(TZ).isoformat(timespec="minutes" if parsed.second == 0 and parsed.microsecond == 0 else "seconds")


def _valid_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and not parsed.username and not parsed.password
    except ValueError:
        return False


_URL_IN_TEXT = re.compile(r'''https?://[^\s<>"']+''', re.IGNORECASE)
_URL_TRAILING_PUNCTUATION = ".,;:!?，。；：！？"


def _source_urls(body: str) -> set[str]:
    """Return complete URL tokens from body text, not arbitrary substrings."""
    return {
        html.unescape(match.rstrip(_URL_TRAILING_PUNCTUATION))
        for match in _URL_IN_TEXT.findall(body)
    }


def validate_payload(raw: Any, source: dict[str, Any]) -> dict[str, Any]:
    data = _decode(raw)
    items = data.get("items")
    warnings = data.get("warnings", [])
    if not isinstance(items, list):
        raise ExtractionValidationError("items must be a list")
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        raise ExtractionValidationError("warnings must be a list of strings")
    body = source["body_text"]
    subject = source.get("subject", "")
    source_id = source["source_id"]
    source_links = {html.unescape(link) for link in source["links"]}
    clean_items: list[dict[str, Any]] = []

    for index, item in enumerate(items):
        prefix = f"items[{index}]"
        if not isinstance(item, dict):
            raise ExtractionValidationError(f"{prefix} must be an object")
        if set(item) - FIELDS:
            raise ExtractionValidationError(f"{prefix} contains unsupported fields")
        kind = item.get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            raise ExtractionValidationError(f"{prefix}.kind is invalid")
        relevance = item.get("relevance", "unknown")
        if not isinstance(relevance, str) or relevance not in RELEVANCE:
            raise ExtractionValidationError(f"{prefix}.relevance is invalid")
        for name in ("title", "summary", "category"):
            if not isinstance(item.get(name, ""), str):
                raise ExtractionValidationError(f"{prefix}.{name} must be a string")
        for name in ("venue", "eligibility_text"):
            if item.get(name) is not None and not isinstance(item[name], str):
                raise ExtractionValidationError(f"{prefix}.{name} must be a string or null")
        if not item.get("title", "").strip():
            raise ExtractionValidationError(f"{prefix}.title must not be empty")

        dates = {name: _date(item.get(name), f"{prefix}.{name}") for name in DATE_FIELDS}
        if dates["start_at"] and dates["end_at"]:
            if datetime.fromisoformat(dates["end_at"]) < datetime.fromisoformat(dates["start_at"]):
                raise ExtractionValidationError(f"{prefix}.end_at is earlier than start_at")

        reasons = item.get("review_reasons", [])
        if not isinstance(reasons, list) or any(not isinstance(reason, str) for reason in reasons):
            raise ExtractionValidationError(f"{prefix}.review_reasons must be a list of strings")
        review_status = item.get("review_status", "needs_review")
        if not isinstance(review_status, str) or review_status not in {"ready", "needs_review"}:
            raise ExtractionValidationError(f"{prefix}.review_status is invalid")
        if kind == "activity" and dates["start_at"] is None:
            review_status = "needs_review"
            if "缺少可确认的活动开始时间" not in reasons:
                reasons.append("缺少可确认的活动开始时间")
        if kind == "learning_task" and dates["due_at"] is None:
            review_status = "needs_review"
            if "缺少可确认的任务截止时间" not in reasons:
                reasons.append("缺少可确认的任务截止时间")
        if kind == "teaching_change":
            review_status = "needs_review"
            if "教学变更需与现有安排核对" not in reasons:
                reasons.append("教学变更需与现有安排核对")

        evidence = item.get("evidence", [])
        if not isinstance(evidence, list) or not evidence:
            raise ExtractionValidationError(f"{prefix}.evidence must be a non-empty list")
        clean_evidence = []
        for evidence_index, entry in enumerate(evidence):
            if not isinstance(entry, dict) or set(entry) != {"source_id", "field", "quote"}:
                raise ExtractionValidationError(f"{prefix}.evidence[{evidence_index}] has invalid shape")
            quote = entry["quote"]
            field = entry["field"]
            if entry["source_id"] != source_id:
                raise ExtractionValidationError(f"{prefix}.evidence[{evidence_index}] references another source")
            if not isinstance(field, str) or field not in FIELDS:
                raise ExtractionValidationError(f"{prefix}.evidence[{evidence_index}].field is invalid")
            if not isinstance(quote, str) or not quote.strip() or (quote not in body and quote not in subject):
                raise ExtractionValidationError(f"{prefix}.evidence[{evidence_index}] quote is not present in source body or subject")
            clean_evidence.append({"source_id": source_id, "field": field, "quote": quote})

        # Dates and concrete claims must be anchored to a corresponding source quote.
        evidence_fields = {entry["field"] for entry in clean_evidence}
        for field in DATE_FIELDS | {"venue", "eligibility_text"}:
            value = dates.get(field) if field in DATE_FIELDS else item.get(field)
            if value is not None and field not in evidence_fields:
                raise ExtractionValidationError(f"{prefix}.{field} has no matching evidence")

        relative_date = re.compile(r"(?:今天|明天|后天|大后天|本周|下周|下下周|周[一二三四五六日天]|星期[一二三四五六日天])")
        if not source.get("sent_at"):
            for field in DATE_FIELDS:
                relative_quotes = [e["quote"] for e in clean_evidence if e["field"] == field and relative_date.search(e["quote"])]
                if relative_quotes and dates[field] is not None:
                    dates[field] = None
                    review_status = "needs_review"
                    reason = "相对日期缺少 sent_at 参照，时间保持未知"
                    if reason not in reasons:
                        reasons.append(reason)

        action_url = item.get("action_url")
        if action_url is not None:
            if not isinstance(action_url, str):
                raise ExtractionValidationError(f"{prefix}.action_url must be a valid http(s) URL or null")
            # Link messages may carry HTML-escaped URLs (&amp;). Compare and
            # store the entity-decoded form; no other URL is admitted.
            action_url = html.unescape(action_url)
            if not _valid_http_url(action_url):
                raise ExtractionValidationError(f"{prefix}.action_url must be a valid http(s) URL or null")
            if action_url not in source_links and action_url not in _source_urls(body):
                raise ExtractionValidationError(f"{prefix}.action_url is not traceable to source text or links")

        change_info = item.get("change_info")
        if change_info is not None:
            if not isinstance(change_info, dict):
                raise ExtractionValidationError(f"{prefix}.change_info must be an object or null")
            change_type = change_info.get("change_type")
            if not isinstance(change_type, str):
                raise ExtractionValidationError(f"{prefix}.change_info.change_type is invalid")
            related_ids = change_info.get("related_item_ids", [])
            change_reasons = change_info.get("reasons", [])
            if change_type not in {"update", "cancellation"}:
                raise ExtractionValidationError(f"{prefix}.change_info.change_type is invalid")
            if related_ids != []:
                raise ExtractionValidationError(f"{prefix}.change_info cannot guess related item IDs")
            if not isinstance(change_reasons, list) or any(not isinstance(x, str) for x in change_reasons):
                raise ExtractionValidationError(f"{prefix}.change_info.reasons must be strings")
            change_info = {"change_type": change_type, "related_item_ids": [], "reasons": change_reasons}
            review_status = "needs_review"
            if "尚未关联原事项，需人工核对" not in reasons:
                reasons.append("尚未关联原事项，需人工核对")

        if "本机识别，需人工核对" in body or "本机 OCR 识别" in source.get("coverage_note", ""):
            review_status = "needs_review"
            if "本机识别，需人工核对" not in reasons:
                reasons.append("本机识别，需人工核对")

        clean_items.append({
            "kind": kind,
            "relevance": relevance,
            "title": item["title"].strip(),
            "summary": item.get("summary", "").strip(),
            "category": item.get("category", "").strip(),
            **dates,
            "venue": item.get("venue"),
            "eligibility_text": item.get("eligibility_text"),
            "action_url": action_url,
            "review_status": review_status,
            "review_reasons": reasons,
            "evidence": clean_evidence,
            "change_info": change_info,
        })

    return {"schema_version": "0.2", "source_id": source_id, "items": clean_items, "warnings": warnings}
