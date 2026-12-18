"""Owner-managed local chat connections and their public configuration."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Request

from .db import SHANGHAI, connect, utc_now_iso
from .local_account import check_local_request, require_owner

router = APIRouter(prefix="/api/local-sources")
SOURCE_TYPES = ("wechat", "wecom")
LABELS = {"wechat": "微信导出文件", "wecom": "企业微信导出文件"}
CONFIG_FIELDS = {
    "wechat": {"import_path", "account_alias", "lookback_hours"},
    "wecom": {"import_path", "account_alias", "lookback_hours"},
}


def connection_id(source_type):
    return source_type + "-file"


def configured(conn, source_type):
    return conn.execute("SELECT * FROM local_source_connections WHERE source_type=?", (source_type,)).fetchone()


def current_run(conn, source_type):
    config = configured(conn, source_type)
    return conn.execute(
        "SELECT * FROM sync_runs WHERE connection_id=? AND rowid>? ORDER BY rowid DESC LIMIT 1",
        (connection_id(source_type), config["run_floor"] if config else 0),
    ).fetchone()


def current_success(conn, source_type):
    config = configured(conn, source_type)
    row = conn.execute(
        "SELECT finished_at FROM sync_runs WHERE connection_id=? AND rowid>? AND status='succeeded' ORDER BY rowid DESC LIMIT 1",
        (connection_id(source_type), config["run_floor"] if config else 0),
    ).fetchone()
    return row[0] if row else None


def schedule_snapshot(conn, source_type, run):
    row = configured(conn, source_type)
    if row is None:
        return None
    automatic = bool(row["automatic"])
    next_at = None
    if automatic and (run is None or run["status"] != "running"):
        if run is not None:
            next_at = (
                datetime.fromisoformat(run["started_at"])
                + timedelta(seconds=row["interval_seconds"])
            ).isoformat()
        else:
            next_at = (datetime.now(SHANGHAI) + timedelta(seconds=5)).isoformat()
    return {
        "automatic": automatic,
        "interval_seconds": row["interval_seconds"],
        "revision": row["revision"],
        "next_check_at": next_at,
    }


def account_id(source_type, config):
    identity = config["account_alias"]
    return source_type + "-file-" + hashlib.sha256(identity.encode()).hexdigest()[:20]


def config_object(source_type, payload):
    if source_type not in SOURCE_TYPES or set(payload) != CONFIG_FIELDS[source_type]:
        raise ValueError("invalid configuration fields")
    path = payload["import_path"]
    alias = payload["account_alias"]
    hours = payload["lookback_hours"]
    if (not isinstance(path, str) or len(path) > 2000 or any(value in path for value in ("\0", "\r", "\n"))
            or not Path(path).is_absolute() or Path(path).suffix.lower() != ".json"
            or not isinstance(alias, str) or not alias.strip() or len(alias) > 80
            or any(value in alias for value in ("\0", "\r", "\n"))
            or type(hours) is not int or not 1 <= hours <= 720):
        raise ValueError("invalid path, account alias or lookback")
    return payload


def public_connection(conn, settings, source_type):
    row = configured(conn, source_type)
    return {
        "source_type": source_type,
        "connection_id": connection_id(source_type),
        "config": json.loads(row["config_json"]) if row else {},
        "configured": row is not None,
        "automatic": bool(row["automatic"]) if row else False,
        "interval_seconds": row["interval_seconds"] if row else 300,
        "revision": row["revision"] if row else 0,
        "updated_at": row["updated_at"] if row else None,
        "supported": not settings.fixture_mode,
    }


def feature_state(settings, source_type):
    if settings.fixture_mode:
        return "not_implemented"
    conn = connect(settings.db_path)
    try:
        return "ready" if configured(conn, source_type) else "unavailable"
    finally:
        conn.close()


def read_rows(source_type, config):
    """Read only explicitly supplied normalized exports, never client databases."""
    from .sources import export_message

    config_object(source_type, config)
    path = Path(config["import_path"])
    with path.open("rb") as file:
        before = os.fstat(file.fileno())
        if before.st_size > 20_000_000:
            raise ValueError("export exceeds 20 MB")
        raw = file.read(20_000_001)
        after = os.fstat(file.fileno())
    current = path.stat()
    if (len(raw) > 20_000_000 or (before.st_size, before.st_mtime_ns, before.st_ino)
            != (after.st_size, after.st_mtime_ns, after.st_ino)
            or (after.st_size, after.st_mtime_ns, after.st_ino)
            != (current.st_size, current.st_mtime_ns, current.st_ino)):
        raise ValueError("export changed while reading")
    payload = json.loads(raw.decode("utf-8-sig"))
    entries = payload if isinstance(payload, list) else payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or len(entries) > 20000:
        raise ValueError("export must contain at most 20000 messages")
    rows, rooms, identities = [], {}, {}
    outside_window = 0
    missing_time = 0
    duplicates = 0
    now = datetime.now(SHANGHAI)
    since = now - timedelta(hours=config["lookback_hours"])
    for entry in entries:
        row = export_message(entry, source_type)
        folder = row["folder"]
        if not (folder.endswith("@chatroom") if source_type == "wechat" else folder.startswith("R:")):
            raise ValueError("only authorized group conversations are accepted")
        rooms[folder] = row["channel_label"]
        if row["sent_at"]:
            sent = datetime.fromisoformat(row["sent_at"].replace("Z", "+00:00"))
            if sent.tzinfo is None:
                raise ValueError("sent_at requires a timezone offset")
            if not since <= sent <= now:
                outside_window += 1
                continue
        row["account"] = account_id(source_type, config)
        identity = (row["folder"], row["external_id"])
        if identity in identities:
            if identities[identity] != row:
                raise ValueError("conflicting duplicate external_id")
            duplicates += 1
            continue
        identities[identity] = dict(row)
        row["coverage_note"] = (f"本机规范化导出文件，回看 {config['lookback_hours']} 小时；"
                                "内容覆盖取决于用户提供的导出，文件更新后同步。 " + row["coverage_note"])
        if row["sent_at"] is None:
            missing_time += 1
            row["coverage_note"] += " 原始发送时间未提供，该条按导出内容纳入，时间覆盖需核对。"
        rows.append(row)
    return rows, {
        "messages_seen": len(entries),
        "messages_in_window": len(rows),
        "messages_outside_window": outside_window,
        "messages_without_time": missing_time,
        "messages_duplicate": duplicates,
    }, rooms


def connection_snapshot(conn, settings, source_type):
    config = public_connection(conn, settings, source_type)
    run = current_run(conn, source_type)
    success = current_success(conn, source_type)
    status = "not_configured"
    if config["configured"]:
        status = "disconnected"
        if run is not None:
            status = {"running": "syncing", "succeeded": "connected", "failed": "error"}[run["status"]]
    count = 0
    if config["configured"]:
        account = account_id(source_type, config["config"])
        count = conn.execute("SELECT COUNT(*) FROM sources WHERE source_type=? AND account=?", (source_type, account)).fetchone()[0]
    hours = config["config"].get("lookback_hours", 72)
    coverage = f"本机规范化导出文件，回看 {hours} 小时；按已保存的群范围入库与提取。已保存 {count} 条来源。"
    coverage += f" 每 {config['interval_seconds']} 秒自动同步。" if config["automatic"] else " 自动同步已暂停，可手动同步。"
    coverage += " 覆盖范围取决于用户提供的导出内容；电脑休眠或服务停止期间暂停。"
    if source_type == "wechat":
        coverage += " 微信 V2 图片及部分媒体当前无法解析，详情以来源覆盖说明为准。"
    else:
        coverage += " 仅 R: 群，导出的 OCR 文本需带人工核对标记。"
    if run is not None and run["error_message"]:
        coverage += " 最近任务：" + run["error_message"]
    return {"id": config["connection_id"], "source_type": source_type, "label": LABELS[source_type],
            "status": status, "last_success_at": success, "coverage_note": coverage}


def _owner(request):
    from .api import api_error

    check_local_request(request)
    require_owner(request)
    if request.app.state.settings.fixture_mode:
        raise api_error(409, "SYNC_DISABLED", "请在真实本机实例配置群聊来源")


@router.get("")
def list_connections(request: Request):
    _owner(request)
    conn = connect(request.app.state.settings.db_path)
    try:
        return {"items": [public_connection(conn, request.app.state.settings, kind) for kind in SOURCE_TYPES], "data_mode": "real"}
    finally:
        conn.close()


@router.put("/{source_type}")
def save_connection(source_type: str, request: Request, payload: dict):
    from .api import api_error
    from .store import active_run

    _owner(request)
    if source_type not in SOURCE_TYPES:
        raise api_error(404, "CONNECTION_NOT_FOUND", "未知本地来源")
    if set(payload) != {"config", "automatic", "interval_seconds", "revision", "consent"}:
        raise api_error(422, "INVALID_LOCAL_SOURCE", "请提交完整的本地来源配置")
    config = payload["config"]
    if (not isinstance(config, dict) or set(config) - CONFIG_FIELDS[source_type]
            or type(payload["automatic"]) is not bool or payload["consent"] is not True
            or type(payload["interval_seconds"]) is not int or not 60 <= payload["interval_seconds"] <= 86400
            or type(payload["revision"]) is not int or payload["revision"] < 0
            or len(json.dumps(config)) > 16000):
        raise api_error(422, "INVALID_LOCAL_SOURCE", "请核对账号、读取范围、60 至 86400 秒间隔及来源授权")
    try:
        config_object(source_type, config)
    except (ValueError, TypeError):
        raise api_error(422, "INVALID_LOCAL_SOURCE", "请核对本机目录、账号标识及群聊范围") from None
    conn = connect(request.app.state.settings.db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        previous = configured(conn, source_type)
        revision = previous["revision"] if previous else 0
        if revision != payload["revision"]:
            raise api_error(409, "LOCAL_SOURCE_CHANGED", "配置已变化，请重新读取后保存")
        if active_run(conn, connection_id(source_type)):
            raise api_error(409, "SYNC_RUNNING", "请先停止并等待当前同步结束，再修改配置")
        run_floor = conn.execute("SELECT COALESCE(MAX(rowid),0) FROM sync_runs WHERE connection_id=?", (connection_id(source_type),)).fetchone()[0]
        conn.execute(
            "INSERT INTO local_source_connections(source_type,config_json,automatic,interval_seconds,revision,updated_at,run_floor) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(source_type) DO UPDATE SET config_json=excluded.config_json,"
            "automatic=excluded.automatic,interval_seconds=excluded.interval_seconds,revision=excluded.revision,updated_at=excluded.updated_at,run_floor=excluded.run_floor",
            (source_type, json.dumps(config, ensure_ascii=False), int(payload["automatic"]), payload["interval_seconds"], revision + 1, utc_now_iso(), run_floor),
        )
        conn.commit()
        return public_connection(conn, request.app.state.settings, source_type)
    finally:
        conn.close()


@router.post("/{source_type}/stop")
def stop_connection(source_type: str, request: Request, payload: dict):
    from .api import api_error
    from .sync import stop_local_sync

    _owner(request)
    if source_type not in SOURCE_TYPES or set(payload) != {"job_id"} or (payload["job_id"] is not None and not isinstance(payload["job_id"], str)):
        raise api_error(422, "INVALID_LOCAL_SOURCE", "停止请求需要当前任务标识")
    return stop_local_sync(request.app.state.settings, source_type, payload["job_id"])


@router.post("/{source_type}/catalog")
def discover_groups(source_type: str, request: Request):
    from .api import api_error
    from .source_groups import register_group

    _owner(request)
    if source_type not in SOURCE_TYPES:
        raise api_error(404, "CONNECTION_NOT_FOUND", "未知本地来源")
    conn = connect(request.app.state.settings.db_path)
    try:
        row = configured(conn, source_type)
        if row is None:
            raise api_error(409, "LOCAL_SOURCE_MISSING", "请先保存文件连接配置")
        config, revision = json.loads(row["config_json"]), row["revision"]
        try:
            _rows, report, rooms = read_rows(source_type, config)
        except (OSError, ValueError, TypeError):
            raise api_error(422, "LOCAL_SOURCE_READ_FAILED", "请核对导出文件路径、格式、读取权限及群会话") from None
        conn.execute("BEGIN IMMEDIATE")
        if configured(conn, source_type)["revision"] != revision:
            raise api_error(409, "LOCAL_SOURCE_CHANGED", "配置已变化，请重新读取群目录")
        for folder, label in rooms.items():
            register_group(conn, source_type, account_id(source_type, config), folder, label)
        conn.commit()
        return {"source_type": source_type, "groups": len(rooms), "data_mode": "real", **report}
    finally:
        conn.close()
