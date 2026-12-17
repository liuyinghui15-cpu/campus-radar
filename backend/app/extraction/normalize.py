"""Input normalization shared by the v0.2 and legacy entry points."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .errors import ExtractionValidationError


def normalize_source(source: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(source, dict):
        raise ExtractionValidationError("source must be an object")
    source_id = source.get("source_id")
    body = source.get("body_text")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ExtractionValidationError("source_id must be a non-empty string")
    if not isinstance(body, str):
        raise ExtractionValidationError("body_text must be a string")
    sent_at = source.get("sent_at")
    if sent_at is not None:
        if not isinstance(sent_at, str):
            raise ExtractionValidationError("sent_at must be an ISO8601 string or null")
        try:
            sent_dt = datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ExtractionValidationError("sent_at is not valid ISO8601") from exc
        if sent_dt.tzinfo is None or sent_dt.utcoffset() is None:
            raise ExtractionValidationError("sent_at must include a timezone offset")
    links = source.get("links", [])
    if not isinstance(links, list) or any(not isinstance(x, str) for x in links):
        raise ExtractionValidationError("links must be a list of strings")
    return {
        "source_id": source_id,
        "source_type": source.get("source_type", "email"),
        "subject": source.get("subject", "") if isinstance(source.get("subject", ""), str) else "",
        "sent_at": source.get("sent_at"),
        "channel_label": str(source.get("channel_label") or "")[:300],
        "coverage_note": str(source.get("coverage_note") or "")[:1000],
        "body_text": body,
        "links": links,
        "data_mode": source.get("data_mode", "unknown"),
    }
