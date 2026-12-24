"""HTTP API (first round: list, detail, source, sync trigger/status)."""

from __future__ import annotations

import json
import sqlite3
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .assistant_adapter import (
    AssistantDisabled,
    AssistantInvalid,
    AssistantUnavailable,
    available as assistant_available,
)
from .assistant_service import chat as assistant_chat, recommend as assistant_recommend
from .capabilities import capabilities as capability_snapshot, connections as connection_snapshot
from .change_candidates import ChangeDecisionError, decide_change
from .db import connect, check_db_mode, to_timestamp
from .items import KINDS, RELEVANCES, USER_STATUSES, get_item, list_items, set_user_status
from .personal_time import (InputError, ConflictError, cancel_schedule, create_schedule,
                            get_preferences, list_schedule, patch_preferences, update_schedule)
from .reminders import (
    ReminderConflict,
    ReminderError,
    cancel_reminder,
    create_reminder,
    list_notifications,
    list_reminders,
    mark_read,
)
from .store import (
    active_run,
    event_as_dict,
    get_event,
    get_source,
    last_success_at,
    latest_run,
    list_events,
    pending_count,
    source_as_mail,
)
from .sync import (
    CONNECTIONS,
    SyncConflict,
    SyncConnectionNotFound,
    SyncDisabled,
    start_sync,
)
from .web_push import (
    PushSubscriptionError,
    delete_subscription as delete_push_subscription,
    list_subscriptions as list_push_subscriptions,
    push_ready,
    upsert_subscription as upsert_push_subscription,
)

router = APIRouter(prefix="/api")


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path)
    try:
        check_db_mode(conn, request.app.state.settings.mode)
        yield conn
    finally:
        conn.close()


def api_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code, "message": message}})


def _sync_status_payload(
    conn: sqlite3.Connection, request: Request, connection_id: str | None = None
) -> dict:
    settings = request.app.state.settings
    # Derive both values from the same row. Reading the latest run and asking
    # separately whether anything is running lets the worker's final commit land
    # in between: the snapshot still says "running" while no active row exists,
    # which used to be reported as failed with no recorded error code
    # (synthesised as SYNC_FAILED).
    run = latest_run(conn) if connection_id is None else latest_run(conn, connection_id)
    if connection_id is not None and connection_id.endswith("-file"):
        from .local_sources import current_run

        run = current_run(conn, connection_id.removesuffix("-file"))
    elif connection_id is not None and connection_id.endswith("-auto"):
        from .auto_sources import current_run

        run = current_run(conn, connection_id.removesuffix("-auto"))
    running = run if run is not None and run["status"] == "running" else None
    if running is not None:
        status = "running"
    elif run is None:
        status = "idle"
    else:
        status = "succeeded" if run["status"] == "succeeded" else "failed"
    error = None
    if status == "failed" and run is not None:
        if run["error_code"]:
            error = {"code": run["error_code"], "message": run["error_message"] or ""}
        else:
            # A failed run must never be reported without a reason: clients use
            # the presence of `error` to tell "failed" from "no sync yet".
            error = {"code": "SYNC_FAILED", "message": "sync failed without a recorded reason"}
    reason_connection = connection_id or "email-primary"
    if run is not None:
        try:
            reason_connection = run["connection_id"]
        except (KeyError, IndexError):
            pass
    success = last_success_at(conn) if connection_id is None else last_success_at(conn, connection_id)
    if connection_id is not None and connection_id.endswith("-file"):
        from .local_sources import current_success

        success = current_success(conn, connection_id.removesuffix("-file"))
    elif connection_id is not None and connection_id.endswith("-auto"):
        from .auto_sources import current_success

        success = current_success(conn, connection_id.removesuffix("-auto"))
    result = {
        "status": status,
        "last_success_at": success,
        "pending_count": pending_count(conn),
        "error": error,
        "mode": settings.mode,
        "demo_reference_at": settings.demo_reference_at,
        "job_id": running["id"] if running is not None else (run["id"] if run else None),
        "connection_id": reason_connection,
        "sources_seen": dict(run).get("sources_seen", 0) if run else 0,
        "items_written": dict(run).get("events_written", 0) if run else 0,
    }
    if reason_connection.endswith("-file"):
        from .local_sources import schedule_snapshot

        result["schedule"] = schedule_snapshot(conn, reason_connection.removesuffix("-file"), run)
    elif reason_connection.endswith("-auto"):
        from .auto_sources import schedule_snapshot

        result["schedule"] = schedule_snapshot(conn, reason_connection.removesuffix("-auto"), run)
    return result


@router.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@router.get("/capabilities")
def get_capabilities(request: Request) -> dict:
    return capability_snapshot(request.app.state.settings)


@router.get("/connections")
def get_connections(
    request: Request, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    return connection_snapshot(conn, request.app.state.settings)


@router.get("/items")
def items(
    request: Request,
    kind: str | None = Query(default=None),
    relevance: str | None = Query(default=None),
    user_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    if kind is not None and kind not in KINDS:
        raise api_error(422, "INVALID_KIND", "kind is invalid")
    if relevance is not None and relevance not in RELEVANCES:
        raise api_error(422, "INVALID_RELEVANCE", "relevance is invalid")
    if user_status is not None and user_status not in USER_STATUSES:
        raise api_error(422, "INVALID_USER_STATUS", "user_status is invalid")
    for name, value in (("from", from_), ("to", to)):
        if value is not None and to_timestamp(value) is None:
            raise api_error(422, "INVALID_TIME_RANGE", f"{name} must be an ISO 8601 date-time")
    if from_ is not None and to is not None and to_timestamp(from_) >= to_timestamp(to):
        raise api_error(422, "INVALID_TIME_RANGE", "from must be before to")
    result = list_items(conn, kind=kind, relevance=relevance, user_status=user_status,
                        q=q, start_from=from_, start_to=to, include_inactive=include_inactive)
    return {"items": result, "total": len(result), "last_sync_at": last_success_at(conn),
            "data_mode": request.app.state.settings.mode}


@router.get("/items/{item_id}")
def item_detail(item_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    item = get_item(conn, item_id)
    if item is None:
        raise api_error(404, "ITEM_NOT_FOUND", "item not found")
    return item


@router.patch("/items/{item_id}/user-status")
def update_item_status(item_id: str, payload: dict, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    status = payload.get("user_status") if isinstance(payload, dict) else None
    if status not in USER_STATUSES:
        raise api_error(422, "INVALID_USER_STATUS", "user_status is invalid")
    item = set_user_status(conn, item_id, status)
    if item is None:
        raise api_error(404, "ITEM_NOT_FOUND", "item not found")
    return item


@router.post("/items/{item_id}/change-decision")
def decide_item_change(
    item_id: str, payload: dict, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    try:
        return decide_change(conn, item_id, payload)
    except ChangeDecisionError as exc:
        detail = {"error": {"code": exc.code, "message": str(exc)}, **exc.extra}
        raise HTTPException(status_code=exc.http_status, detail=detail) from exc


def _personal_error(exc: InputError | ConflictError) -> HTTPException:
    if isinstance(exc, ConflictError):
        return api_error(409, "SCHEDULE_CONFLICT", str(exc))
    return api_error(422, "INVALID_PERSONAL_TIME", str(exc))


@router.get("/preferences")
def preferences(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return get_preferences(conn)


@router.patch("/preferences")
def update_preferences(payload: dict, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        return patch_preferences(conn, payload)
    except InputError as exc:
        raise _personal_error(exc) from exc


@router.get("/schedule")
def schedule(
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    try:
        return {"items": list_schedule(conn, from_, to)}
    except InputError as exc:
        raise _personal_error(exc) from exc


@router.post("/schedule", status_code=201)
def add_schedule(payload: dict, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        return create_schedule(conn, payload)
    except (InputError, ConflictError) as exc:
        raise _personal_error(exc) from exc


@router.patch("/schedule/{entry_id}")
def edit_schedule(entry_id: str, payload: dict, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        entry = update_schedule(conn, entry_id, payload)
    except (InputError, ConflictError) as exc:
        raise _personal_error(exc) from exc
    if entry is None:
        raise api_error(404, "SCHEDULE_NOT_FOUND", "schedule entry not found")
    return entry


@router.delete("/schedule/{entry_id}", status_code=204)
def remove_schedule(entry_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        found = cancel_schedule(conn, entry_id)
    except (InputError, ConflictError) as exc:
        raise _personal_error(exc) from exc
    if not found:
        raise api_error(404, "SCHEDULE_NOT_FOUND", "schedule entry not found")


def _reminder_error(exc: ReminderError | ReminderConflict) -> HTTPException:
    if isinstance(exc, ReminderConflict):
        return api_error(409, "REMINDER_CONFLICT", str(exc))
    return api_error(422, "INVALID_REMINDER", str(exc))


@router.get("/reminders")
def reminders(
    item_id: str | None = Query(default=None),
    schedule_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    try:
        return {"items": list_reminders(conn, item_id=item_id, schedule_id=schedule_id, status=status)}
    except ReminderError as exc:
        raise _reminder_error(exc) from exc


@router.post("/reminders")
def add_reminder(
    request: Request, payload: dict, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    from fastapi.responses import JSONResponse

    try:
        reminder, created = create_reminder(conn, payload)
    except (ReminderError, ReminderConflict) as exc:
        raise _reminder_error(exc) from exc
    return JSONResponse(status_code=201 if created else 200, content=reminder)


@router.delete("/reminders/{reminder_id}", status_code=204)
def remove_reminder(reminder_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        found = cancel_reminder(conn, reminder_id)
    except ReminderConflict as exc:
        raise _reminder_error(exc) from exc
    if not found:
        raise api_error(404, "REMINDER_NOT_FOUND", "reminder not found")


@router.get("/web-push/config")
def web_push_config(request: Request) -> dict:
    settings = request.app.state.settings
    if not push_ready(settings):
        raise api_error(503, "PUSH_NOT_CONFIGURED", "web push is not configured on this server")
    return {"public_key": settings.vapid_public_key}


@router.post("/web-push/subscriptions")
def add_web_push_subscription(
    request: Request, payload: dict, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    from fastapi.responses import JSONResponse

    settings = request.app.state.settings
    if not push_ready(settings):
        raise api_error(503, "PUSH_NOT_CONFIGURED", "web push is not configured on this server")
    try:
        subscription, created = upsert_push_subscription(conn, payload)
    except PushSubscriptionError as exc:
        raise api_error(422, "INVALID_PUSH_SUBSCRIPTION", str(exc)) from exc
    return JSONResponse(
        status_code=201 if created else 200, content={"subscription": subscription}
    )


@router.get("/web-push/subscriptions")
def web_push_subscriptions(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    items = list_push_subscriptions(conn)
    return {"items": items, "total": len(items)}


@router.delete("/web-push/subscriptions/{subscription_id}", status_code=204)
def remove_web_push_subscription(
    subscription_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> None:
    # Idempotent: an absent subscription is already unsubscribed.
    delete_push_subscription(conn, subscription_id)


@router.get("/notifications")
def notifications(
    unread_only: bool = Query(default=False),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    items = list_notifications(conn, unread_only=unread_only)
    return {"items": items, "total": len(items)}


@router.patch("/notifications/{notification_id}/read")
def read_notification(notification_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    payload = mark_read(conn, notification_id)
    if payload is None:
        raise api_error(404, "NOTIFICATION_NOT_FOUND", "notification not found")
    return payload


@router.get("/events")
def events(
    request: Request,
    q: str | None = Query(default=None, description="case-insensitive substring of title or venue"),
    category: str | None = Query(default=None, description="exact category match"),
    from_: str | None = Query(default=None, alias="from", description="inclusive ISO 8601 start bound"),
    to: str | None = Query(default=None, description="exclusive ISO 8601 start bound"),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    reference = request.app.state.settings.demo_reference_at
    items = list_events(
        conn, q=q, category=category, start_from=from_, start_to=to,
        now_ts=to_timestamp(reference) if reference else None,
    )
    return {
        "items": items,
        "total": len(items),
        "last_sync_at": last_success_at(conn),
        "mode": request.app.state.settings.mode,
        "demo_reference_at": reference,
    }


@router.get("/events/{event_id}")
def event_detail(event_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    event = get_event(conn, event_id)
    if event is None:
        raise api_error(404, "EVENT_NOT_FOUND", "event not found")
    return event


@router.get("/sources/{source_id}")
def source_detail(
    source_id: str, request: Request, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    row = get_source(conn, source_id)
    if row is None:
        raise api_error(404, "SOURCE_NOT_FOUND", "source not found")
    settings = request.app.state.settings
    mail = source_as_mail(row, data_mode=settings.mode)
    mail.update(
        {
            "folder": row["folder"],
            "uidvalidity": row["uidvalidity"],
            "uid": row["uid"],
            "attachments": [json.loads(value[0]) for value in conn.execute("SELECT metadata_json FROM mail_attachments WHERE source_id=? ORDER BY attachment_id", (source_id,))],
            "source_type": row["source_type"],
            "external_id": row["external_id"],
            "channel_label": row["channel_label"],
            "synced_at": row["synced_at"],
            "coverage_note": row["coverage_note"],
            "extract_status": row["extract_status"],
            "extract_error": row["extract_error"],
            "imported_at": row["imported_at"],
        }
    )
    return mail


@router.post("/assistant/recommend")
def ask_recommendation(
    request: Request, payload: dict, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    settings = request.app.state.settings
    _require_assistant(settings)
    allowed = {"query", "window_start", "window_end", "max_results", "ranking_mode"}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise api_error(422, "INVALID_REQUEST", "recommend body may only contain query, "
                                                 "window_start, window_end, max_results and ranking_mode")
    query = payload.get("query", "")
    if not isinstance(query, str) or len(query) > 500:
        raise api_error(422, "INVALID_REQUEST", "query must be a string up to 500 characters")
    if payload.get("ranking_mode", "rule") not in ("rule", "model"):
        raise api_error(422, "INVALID_REQUEST", "ranking_mode must be rule or model")
    limit = payload.get("max_results", 5)
    if type(limit) is not int or not 1 <= limit <= 20:
        raise api_error(422, "INVALID_REQUEST", "max_results must be an integer from 1 to 20")
    for name in ("window_start", "window_end"):
        value = payload.get(name)
        if value is not None and (not isinstance(value, str) or to_timestamp(value) is None):
            raise api_error(422, "INVALID_REQUEST", f"{name} must be an ISO 8601 date-time")
    try:
        return assistant_recommend(conn, settings, payload)
    except (AssistantInvalid, AssistantUnavailable, AssistantDisabled) as exc:
        raise _assistant_error(exc) from exc


@router.post("/assistant/chat")
def ask_question(
    request: Request, payload: dict, conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    settings = request.app.state.settings
    _require_assistant(settings)
    if not isinstance(payload, dict) or set(payload) != {"message"}:
        raise api_error(422, "INVALID_REQUEST", "chat body must contain only message")
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > 500:
        raise api_error(422, "INVALID_REQUEST", "message must be a nonempty string up to 500 characters")
    try:
        return assistant_chat(conn, settings, payload)
    except (AssistantInvalid, AssistantUnavailable, AssistantDisabled) as exc:
        raise _assistant_error(exc) from exc


def _require_assistant(settings) -> None:
    if not settings.assistant_enabled:
        raise _assistant_error(AssistantDisabled(
            "assistant endpoints are off until C's rule baseline is accepted "
            "(set CAMPUS_RADAR_ASSISTANT=on to enable)"
        ))
    if not assistant_available():
        raise _assistant_error(AssistantUnavailable(
            "app.assistant is not available yet; C has not merged the assistant module"
        ))


def _assistant_error(exc: AssistantInvalid | AssistantUnavailable | AssistantDisabled) -> HTTPException:
    if isinstance(exc, AssistantInvalid):
        return api_error(422, exc.code, str(exc))
    return api_error(503, exc.code, str(exc))


@router.post("/sync", status_code=202)
def trigger_sync(request: Request, payload: dict | None = None) -> dict:
    settings = request.app.state.settings
    if payload is None:
        connection_id = "email-primary"
    else:
        if not isinstance(payload, dict) or set(payload) - {"connection_id"}:
            raise api_error(422, "INVALID_SYNC_REQUEST", "sync body may only contain connection_id")
        connection_id = payload.get("connection_id", "email-primary")
        if not isinstance(connection_id, str) or not connection_id.strip():
            raise api_error(422, "INVALID_SYNC_REQUEST", "connection_id must be a nonempty string")
    try:
        if connection_id.endswith(("-file", "-auto")):
            from .local_account import check_local_request, require_owner

            check_local_request(request)
            require_owner(request)
        job_id = start_sync(settings, connection_id)
    except SyncConnectionNotFound as exc:
        raise api_error(404, exc.code, str(exc)) from exc
    except SyncDisabled as exc:
        raise api_error(409, SyncDisabled.code, str(exc)) from exc
    except SyncConflict as exc:
        conn = connect(settings.db_path)
        try:
            check_db_mode(conn, settings.mode)
            actual_connection = exc.connection_id
            if actual_connection is None:
                active = active_run(conn)
                actual_connection = active["connection_id"] if active is not None else None
            status = _sync_status_payload(conn, request, actual_connection)
        finally:
            conn.close()
        status["job_id"] = exc.job_id
        status["status"] = "running"
        return status
    return {"job_id": job_id, "status": "running", "connection_id": connection_id}


@router.get("/sync/status")
def sync_status(
    request: Request,
    connection_id: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    if connection_id is not None and connection_id not in CONNECTIONS:
        raise api_error(404, "CONNECTION_NOT_FOUND", f"unknown source connection: {connection_id}")
    return _sync_status_payload(conn, request, connection_id)


@router.get("/source-groups")
def source_groups(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    from .source_groups import list_groups
    return {"items": list_groups(conn), "scope": "imported_group_catalog"}


@router.put("/source-groups")
def update_source_groups(payload: dict, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    from .source_groups import save_groups
    ids = payload.get("selected_ids")
    if set(payload) != {"selected_ids"} or not isinstance(ids, list) or len(ids) > 5000 or any(not isinstance(value, str) for value in ids):
        raise api_error(422, "INVALID_GROUP_SELECTION", "群聊选择格式无效")
    try:
        return {"items": save_groups(conn, ids), "saved": True}
    except ValueError as exc:
        raise api_error(409, "GROUPS_CHANGED", str(exc)) from None
