"""Bridge between the backend and C's ``app.assistant`` module.

C owns ``backend/app/assistant/**``. B only supplies candidates, sources and
context, then validates the envelope before returning it. No row is written
here: recommendations and answers are never persisted.
"""

from __future__ import annotations

from typing import Any, Callable

Recommend = Callable[[dict[str, Any], list[dict[str, Any]], dict[str, Any]], dict[str, Any]]
Answer = Callable[
    [dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]],
    dict[str, Any],
]


class AssistantUnavailable(RuntimeError):
    """The assistant module is missing or cannot serve the request."""

    code = "ASSISTANT_UNAVAILABLE"


class AssistantInvalid(RuntimeError):
    """The request or the returned envelope is unusable."""

    code = "ASSISTANT_INVALID_REQUEST"


class AssistantDisabled(RuntimeError):
    """The feature flag is off; the baseline has not been accepted yet."""

    code = "ASSISTANT_DISABLED"


_injected: tuple[Recommend, Answer] | None = None


def set_assistant(recommend: Recommend, answer: Answer) -> None:
    """Inject an assistant implementation (tests and future integrations)."""
    global _injected
    _injected = (recommend, answer)


def reset_assistant() -> None:
    global _injected
    _injected = None


def available() -> bool:
    if _injected is not None:
        return True
    try:
        import app.assistant  # noqa: F401
    except Exception:
        return False
    return True


def _load() -> tuple[Recommend, Answer]:
    if _injected is not None:
        return _injected
    try:
        from app.assistant import (
            AssistantUnavailableError,
            AssistantValidationError,
            answer_question,
            recommend_items,
        )
    except Exception as exc:
        raise AssistantUnavailable(
            "app.assistant is not available yet; C has not merged the assistant module"
        ) from exc

    def recommend(request, items, context):
        try:
            return recommend_items(request, items, context)
        except AssistantUnavailableError as exc:
            raise AssistantUnavailable(str(exc) or "assistant unavailable") from exc
        except AssistantValidationError as exc:
            raise AssistantInvalid(str(exc) or "assistant request is invalid") from exc

    def answer(request, items, sources, context):
        try:
            return answer_question(request, items, sources, context)
        except AssistantUnavailableError as exc:
            raise AssistantUnavailable(str(exc) or "assistant unavailable") from exc
        except AssistantValidationError as exc:
            raise AssistantInvalid(str(exc) or "assistant request is invalid") from exc

    return recommend, answer


def run_recommend(
    request: dict[str, Any], items: list[dict[str, Any]], context: dict[str, Any]
) -> dict[str, Any]:
    recommend, _ = _load()
    return recommend(request, items, context)


def run_answer(
    request: dict[str, Any],
    items: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    context: dict[str, Any],
) -> dict[str, Any]:
    _, answer = _load()
    return answer(request, items, sources, context)
