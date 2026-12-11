"""Adapter between the backend and C's extraction module (``app.extraction``).

C owns ``backend/app/extraction/**``. This adapter only imports the agreed
public entry points; when the module is absent or has no model configured, the
backend reports the failure instead of inventing items.

Two result shapes are accepted so the v0.2 ``items`` pipeline can be introduced
without breaking callers that still inject a v0.1 ``events`` extractor:

* v0.2: ``{"schema_version": "0.2", "source_id": ..., "items": [...], ...}``
* v0.1: ``{"schema_version": "0.1", "is_activity": bool, "events": [...], ...}``
"""

from __future__ import annotations

from typing import Any, Callable

Extractor = Callable[[dict[str, Any]], dict[str, Any]]

_injected: Extractor | None = None


class ExtractionUnavailable(RuntimeError):
    """The extraction module is missing or cannot reach a model."""

    code = "EXTRACTION_UNAVAILABLE"


class ExtractionFailed(RuntimeError):
    """The extraction module returned an unusable result."""

    code = "EXTRACTION_FAILED"


def set_extractor(extractor: Extractor | None) -> None:
    """Inject an extractor (tests and future integrations)."""
    global _injected
    _injected = extractor


def reset_extractor() -> None:
    global _injected
    _injected = None


def _load_module_extractor() -> Extractor:
    try:
        from app.extraction import ExtractionUnavailableError, ExtractionValidationError
        from app.extraction import extract_items
    except Exception as exc:  # ImportError or a broken module during development
        raise ExtractionUnavailable(
            "app.extraction is not available yet; C has not merged the extraction module"
        ) from exc

    def call(mail: dict[str, Any]) -> dict[str, Any]:
        try:
            return extract_items(mail)
        except ExtractionUnavailableError as exc:
            raise ExtractionUnavailable(str(exc) or "extraction model unavailable") from exc
        except ExtractionValidationError as exc:
            raise ExtractionFailed(str(exc) or "extraction result failed validation") from exc

    return call


def get_extractor() -> Extractor:
    if _injected is not None:
        return _injected
    return _load_module_extractor()


def validate_result(result: Any) -> dict[str, Any]:
    """Legacy v0.1 shape check; kept for callers that still use events."""
    if not isinstance(result, dict):
        raise ExtractionFailed("extraction result must be an object")
    events = result.get("events")
    if events is None:
        events = []
    if not isinstance(events, list):
        raise ExtractionFailed("events must be a list")
    is_activity = result.get("is_activity")
    if not isinstance(is_activity, bool):
        raise ExtractionFailed("is_activity must be a boolean")
    if is_activity and not events:
        raise ExtractionFailed("is_activity is true but events is empty")
    if not is_activity and events:
        raise ExtractionFailed("is_activity is false but events is not empty")
    return {
        "is_activity": is_activity,
        "events": events,
        "warnings": list(result.get("warnings") or []),
        "schema_version": result.get("schema_version", "0.1"),
    }


def validate_items_result(result: Any) -> dict[str, Any]:
    """v0.2 shape check performed by B before any row is written.

    Field-level validation is C's responsibility; B only checks the envelope so
    a malformed response becomes a reported failure rather than empty success.
    """
    if not isinstance(result, dict):
        raise ExtractionFailed("extraction result must be an object")
    items = result.get("items")
    if not isinstance(items, list):
        raise ExtractionFailed("items must be a list")
    if any(not isinstance(item, dict) for item in items):
        raise ExtractionFailed("every item must be an object")
    warnings = result.get("warnings") or []
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        raise ExtractionFailed("warnings must be a list of strings")
    return {
        "schema_version": result.get("schema_version", "0.2"),
        "source_id": result.get("source_id"),
        "items": items,
        "warnings": list(warnings),
    }


def classify_result(result: Any) -> tuple[str, dict[str, Any]]:
    """Return ``("items", payload)`` for v0.2 or ``("events", payload)`` for v0.1."""
    if not isinstance(result, dict):
        raise ExtractionFailed("extraction result must be an object")
    if "items" in result:
        return "items", validate_items_result(result)
    return "events", validate_result(result)
