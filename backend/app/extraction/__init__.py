"""Evidence-grounded extraction for Campus Radar v0.2.

The module is independent of the backend's database, source connectors, and
API. Inject a synchronous client with :func:`set_model_client`; without a
client or explicit model configuration, extraction fails closed.
"""
from __future__ import annotations

from typing import Any

from .client import ModelClient, create_configured_client
from .errors import ExtractionUnavailableError, ExtractionValidationError
from .normalize import normalize_source
from .prompt import build_prompt
from .validation import validate_payload

_model_client: ModelClient | None = None


def set_model_client(client: ModelClient | None) -> None:
    """Inject a synchronous ``prompt -> JSON text/dict`` model client."""
    global _model_client
    _model_client = client


def reset_model_client() -> None:
    """Remove an injected model client (primarily useful for tests)."""
    set_model_client(None)


def _get_client() -> ModelClient:
    if _model_client is not None:
        return _model_client
    return create_configured_client()


def extract_items(source: dict[str, Any]) -> dict[str, Any]:
    """Extract v0.2 item drafts from one Source-shaped input."""
    normalized = normalize_source(source)
    # These exact adapter placeholders contain no recoverable announcement text.
    # Substantive messages, even short ones, still go through model + validation.
    if normalized["source_type"] in {"wechat", "wecom"} and normalized["body_text"].strip() in {
        "[微信图片消息]", "[图片]", "[语音]", "[视频]", "[动画表情]", "[表情]",
    }:
        return {"schema_version": "0.2", "source_id": normalized["source_id"], "items": [],
                "warnings": ["媒体占位没有可提取正文，需人工核查原消息"]}
    try:
        raw = _get_client()(build_prompt(normalized))
    except ExtractionUnavailableError:
        raise
    except Exception as exc:
        # Client exceptions describe service/transport failure, never an empty result.
        raise ExtractionUnavailableError(
            f"configured extraction client failed ({type(exc).__name__})"
        ) from None
    return validate_payload(raw, normalized)


def extract_events(mail: dict[str, Any]) -> dict[str, Any]:
    """Legacy v0.1 projection; only activity drafts become events."""
    result = extract_items(mail)
    events: list[dict[str, Any]] = []
    for item in result["items"]:
        if item["kind"] != "activity":
            continue
        events.append({
            "title": item["title"],
            "category": item["category"],
            "start_at": item["start_at"],
            "end_at": item["end_at"],
            "registration_deadline": item["due_at"],
            "venue": item["venue"],
            "eligibility_text": item["eligibility_text"],
            "registration_url": item["action_url"],
            "review_status": item["review_status"],
            "review_reasons": list(item["review_reasons"]),
            "evidence": [{"field": e["field"], "quote": e["quote"]} for e in item["evidence"]],
        })
    return {
        "schema_version": "0.1",
        "source_id": result["source_id"],
        "is_activity": bool(events),
        "events": events,
        "warnings": list(result["warnings"]),
    }


__all__ = [
    "extract_items", "extract_events", "set_model_client", "reset_model_client",
    "ExtractionUnavailableError", "ExtractionValidationError",
]
