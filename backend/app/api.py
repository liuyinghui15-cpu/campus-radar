"""HTTP API (first round: list, detail, source, sync trigger/status)."""

from __future__ import annotations

import sqlite3
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .capabilities import capabilities as capability_snapshot, connections as connection_snapshot
from .db import connect, check_db_mode, to_timestamp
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
from .sync import SyncConflict, SyncDisabled, start_sync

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


def _sync_status_payload(conn: sqlite3.Connection, request: Request) -> dict:
    settings = request.app.state.settings
    run = latest_run(conn)
    running = active_run(conn)
    if running is not None:
        status = "running"
    elif run is None:
        status = "idle"
    else:
        status = "succeeded" if run["status"] == "succeeded" else "failed"
    error = None
    if status == "failed" and run is not None and run["error_code"]:
        error = {"code": run["error_code"], "message": run["error_message"] or ""}
    return {
        "status": status,
        "last_success_at": last_success_at(conn),
        "pending_count": pending_count(conn),
        "error": error,
        "mode": settings.mode,
        "demo_reference_at": settings.demo_reference_at,
        "job_id": running["id"] if running is not None else (run["id"] if run else None),
    }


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
def source_detail(source_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    row = get_source(conn, source_id)
    if row is None:
        raise api_error(404, "SOURCE_NOT_FOUND", "source not found")
    mail = source_as_mail(row)
    mail.update(
        {
            "folder": row["folder"],
            "uidvalidity": row["uidvalidity"],
            "uid": row["uid"],
            "extract_status": row["extract_status"],
            "extract_error": row["extract_error"],
            "imported_at": row["imported_at"],
        }
    )
    return mail


@router.post("/sync", status_code=202)
def trigger_sync(request: Request) -> dict:
    settings = request.app.state.settings
    try:
        job_id = start_sync(settings)
    except SyncDisabled as exc:
        raise api_error(409, SyncDisabled.code, str(exc)) from exc
    except SyncConflict as exc:
        conn = connect(settings.db_path)
        try:
            check_db_mode(conn, settings.mode)
            status = _sync_status_payload(conn, request)
        finally:
            conn.close()
        status["job_id"] = exc.job_id
        status["status"] = "running"
        return status
    return {"job_id": job_id, "status": "running"}


@router.get("/sync/status")
def sync_status(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return _sync_status_payload(conn, request)
