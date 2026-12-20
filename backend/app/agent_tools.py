"""Owner-scoped local Agent tools that orchestrate existing export APIs."""

from __future__ import annotations

import json

from fastapi import APIRouter, Request

from .db import connect
from .local_account import check_local_request, require_owner
from .local_sources import (
    SOURCE_TYPES,
    account_id,
    catalog_source,
    configured,
    connection_id,
    export_paths,
    public_connection,
    read_rows,
    save_connection_record,
)
from .source_groups import list_groups_for_account, save_groups_for_source
from .sync import SyncConflict, SyncDisabled, start_sync

router = APIRouter(prefix="/api/agent/wechat")


def _owner(request: Request) -> None:
    from .api import api_error

    check_local_request(request)
    require_owner(request)
    if request.app.state.settings.fixture_mode:
        raise api_error(409, "SYNC_DISABLED", "请在真实本机实例配置群聊来源")


def _error(code: str, message: str, status: int = 422):
    from .api import api_error

    return api_error(status, code, message)


def _state(request: Request) -> dict:
    settings = request.app.state.settings
    conn = connect(settings.db_path)
    try:
        row = configured(conn, "wechat")
        if row is None:
            return {"configured": False, "source_type": "wechat", "connection_id": connection_id("wechat"), "next_action": "choose_authorized_json_file_or_folder"}
        config = json.loads(row["config_json"])
        groups = list_groups_for_account(conn, "wechat", account_id("wechat", config))
        return {
            "configured": True,
            "source_type": "wechat",
            "connection_id": connection_id("wechat"),
            "revision": row["revision"],
            "config": config,
            "connection": public_connection(conn, settings, "wechat"),
            "groups": groups,
            "selected_ids": [group["id"] for group in groups if group["selected"]],
        }
    finally:
        conn.close()


@router.get("/status")
def status(request: Request):
    _owner(request)
    state = _state(request)
    if not state["configured"]:
        return state
    try:
        conn = connect(request.app.state.settings.db_path)
        try:
            row = configured(conn, "wechat")
            config = json.loads(row["config_json"])
            rows, report, rooms = read_rows("wechat", config)
            paths = export_paths(config["import_path"])
            timestamps = sorted(item["sent_at"] for item in rows if item.get("sent_at"))
            report = {**report, "files_seen": len(paths), "file_names": [path.name for path in paths],
                      "time_start": timestamps[0] if timestamps else None, "time_end": timestamps[-1] if timestamps else None}
        finally:
            conn.close()
        state["discovery"] = {"groups": len(rooms), **report}
        state["next_action"] = "select_groups_then_confirm_sync"
    except (OSError, ValueError, TypeError) as exc:
        state["discovery_error"] = {"code": "LOCAL_SOURCE_READ_FAILED", "message": str(exc)}
        state["next_action"] = "choose_or_replace_authorized_export"
    return state


@router.put("/config")
def configure(request: Request, payload: dict):
    _owner(request)
    try:
        if set(payload) != {"config", "automatic", "interval_seconds", "revision", "consent"}:
            raise ValueError("请提交 config、automatic、interval_seconds、revision、consent")
        result = save_connection_record(request.app.state.settings, "wechat", payload)
    except RuntimeError as exc:
        raise _error(str(exc), "配置已变化或同步正在运行，请重新读取状态", 409) from None
    except (ValueError, TypeError) as exc:
        raise _error("INVALID_LOCAL_SOURCE", str(exc)) from None
    return {"connection": result, "next_action": "read_catalog_then_select_groups"}


@router.post("/catalog")
def catalog(request: Request):
    _owner(request)
    try:
        result = catalog_source(request.app.state.settings, "wechat", include_agent_stats=True)
    except RuntimeError as exc:
        raise _error(str(exc), "请先配置微信群导出文件或文件夹", 409) from None
    except (OSError, ValueError, TypeError) as exc:
        raise _error("LOCAL_SOURCE_READ_FAILED", str(exc)) from None
    groups = _state(request)["groups"]
    return {**result, "groups_detail": groups, "next_action": "select_groups_then_confirm_sync"}


@router.put("/groups")
def groups(request: Request, payload: dict):
    _owner(request)
    selected = payload.get("selected_ids") if isinstance(payload, dict) else None
    revision = payload.get("revision") if isinstance(payload, dict) else None
    if (set(payload) != {"selected_ids", "revision"} or not isinstance(selected, list)
            or any(not isinstance(item, str) for item in selected)
            or type(revision) is not int or revision < 0):
        raise _error("INVALID_GROUP_SELECTION", "selected_ids 必须是群目录中的字符串列表，并提交当前 revision")
    conn = connect(request.app.state.settings.db_path)
    try:
        try:
            row = configured(conn, "wechat")
            if row is None:
                raise _error("LOCAL_SOURCE_MISSING", "请先配置微信群导出文件或文件夹", 409)
            config = json.loads(row["config_json"])
            result, new_revision = save_groups_for_source(
                conn, "wechat", account_id("wechat", config), selected,
                expected_revision=revision,
            )
        except ValueError as exc:
            raise _error("GROUPS_CHANGED", str(exc), 409) from None
    finally:
        conn.close()
    return {"items": result, "selected_ids": selected, "revision": new_revision,
            "confirmed_required": True, "next_action": "confirm_then_sync"}


@router.post("/sync")
def sync(request: Request, payload: dict):
    _owner(request)
    if set(payload) != {"confirmed", "revision"} or payload.get("confirmed") is not True or type(payload.get("revision")) is not int:
        raise _error("CONFIRMATION_REQUIRED", "用户确认后才会开始同步；需要 confirmed=true 和当前 revision")
    conn = connect(request.app.state.settings.db_path)
    try:
        row = configured(conn, "wechat")
        if row is None:
            raise _error("LOCAL_SOURCE_MISSING", "请先配置微信群导出文件或文件夹", 409)
        if row["revision"] != payload["revision"]:
            raise _error("LOCAL_SOURCE_CHANGED", "配置版本已变化，请重新检查来源", 409)
    finally:
        conn.close()
    try:
        job_id = start_sync(request.app.state.settings, "wechat-file")
    except SyncConflict as exc:
        raise _error("SYNC_CONFLICT", "已有同步任务正在运行，请先读取当前任务状态", 409) from None
    except SyncDisabled as exc:
        raise _error("SYNC_DISABLED", str(exc), 409) from None
    except Exception as exc:
        raise _error("SYNC_FAILED", str(exc), 422) from None
    return {"job_id": job_id, "status": "running", "connection_id": "wechat-file", "next_action": "poll_sync_status"}


@router.get("/sync-status")
def sync_status(request: Request):
    _owner(request)
    from .api import _sync_status_payload

    conn = connect(request.app.state.settings.db_path)
    try:
        return _sync_status_payload(conn, request, "wechat-file")
    finally:
        conn.close()
