"""Owner-managed auto sync connections for local WeChat/WeCom readers.

This phase exposes the product contract and lifecycle only.  Real local readers
are connected behind the same ``read_rows`` boundary in a later change; until a
reader is registered, starting/cataloguing fails closed instead of inventing
data or privileges.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Request

from .db import SHANGHAI, connect, utc_now_iso
from .local_account import check_local_request, require_owner

router = APIRouter(prefix="/api/auto-sources")
SOURCE_TYPES = ("wechat", "wecom")
CONFIG_FIELDS = {
    "wechat": {"wechat_dir", "self_wxid", "lookback_hours", "poster_ocr_conversations", "node"},
    "wecom": {
        "account_dir", "expected_self_id", "expected_corp_id", "expected_corp_name",
        "groups_only", "allowed_conversations", "lookback_hours", "poster_ocr_conversations",
    },
}


class AutoSourceError(RuntimeError):
    """A safe, user-visible auto-reader failure."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# Tests and the later real adapter register a reader.  The default is absent:
# no local process is touched and no capability is advertised in production.
_reader = None


def set_auto_reader(reader):
    global _reader
    _reader = reader


def reset_auto_reader():
    global _reader
    _reader = None


def reader_available() -> bool:
    return _reader is not None


def connection_id(source_type: str) -> str:
    return source_type + "-auto"


def account_id(source_type: str) -> str:
    return source_type + "-local"


def configured(conn, source_type: str):
    return conn.execute(
        "SELECT * FROM auto_source_connections WHERE source_type=?", (source_type,)
    ).fetchone()


def current_run(conn, source_type: str):
    config = configured(conn, source_type)
    return conn.execute(
        "SELECT * FROM sync_runs WHERE connection_id=? AND rowid>? ORDER BY rowid DESC LIMIT 1",
        (connection_id(source_type), config["run_floor"] if config else 0),
    ).fetchone()


def current_success(conn, source_type: str):
    config = configured(conn, source_type)
    row = conn.execute(
        "SELECT finished_at FROM sync_runs WHERE connection_id=? AND rowid>? AND status='succeeded' ORDER BY rowid DESC LIMIT 1",
        (connection_id(source_type), config["run_floor"] if config else 0),
    ).fetchone()
    return row[0] if row else None


def schedule_snapshot(conn, source_type: str, run):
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


def _valid_string(value, max_length=2000):
    return (isinstance(value, str) and value.strip() and len(value) <= max_length
            and not any(char in value for char in ("\0", "\r", "\n")))


def config_object(source_type: str, payload) -> dict:
    if source_type not in SOURCE_TYPES or not isinstance(payload, dict):
        raise ValueError("invalid configuration")
    if set(payload) != CONFIG_FIELDS[source_type]:
        raise ValueError("invalid configuration fields")
    hours = payload["lookback_hours"]
    if type(hours) is not int or not 1 <= hours <= 720:
        raise ValueError("invalid lookback")
    if source_type == "wechat":
        path = payload["wechat_dir"]
        if (not _valid_string(path) or not Path(path).is_absolute()
                or not _valid_string(payload["self_wxid"], 200)
                or not _valid_string(payload["node"], 500)
                or not isinstance(payload["poster_ocr_conversations"], list)
                or any(not _valid_string(value, 200) or not (value == "*" or value.endswith("@chatroom"))
                       for value in payload["poster_ocr_conversations"])):
            raise ValueError("invalid wechat configuration")
    else:
        if (not _valid_string(payload["account_dir"]) or not Path(payload["account_dir"]).is_absolute()
                or not _valid_string(payload["expected_self_id"], 200)
                or not _valid_string(payload["expected_corp_id"], 200)
                or not _valid_string(payload["expected_corp_name"], 200)
                or payload["groups_only"] is not True
                or not isinstance(payload["allowed_conversations"], list)
                or any(not _valid_string(value, 200) or not (value == "*" or value.startswith("R:"))
                       for value in payload["allowed_conversations"])
                or not isinstance(payload["poster_ocr_conversations"], list)
                or any(not _valid_string(value, 200) or not (value == "*" or any(char in value for char in ("@chatroom", "R:")))
                       for value in payload["poster_ocr_conversations"])):
            raise ValueError("invalid wecom configuration")
    return payload


def selected_folders(conn, source_type: str):
    """Return saved selected folders, None when no scope has been saved yet."""
    account = account_id(source_type)
    if conn.execute(
        "SELECT 1 FROM group_scopes WHERE source_type=? AND account=?", (source_type, account)
    ).fetchone() is None:
        return None
    return [
        row[0] for row in conn.execute(
            "SELECT folder FROM source_groups WHERE source_type=? AND account=? AND selected=1 "
            "ORDER BY folder",
            (source_type, account),
        )
    ]


def read_rows(source_type: str, config: dict, settings, *, allowed_folders=None):
    """Read through the registered adapter; never touch local clients by default.

    ``allowed_folders`` is None before a scope is saved (all authorized groups),
    or the exact selected group list; an empty list means no group messages may
    be read. The adapter, not the worker, must apply this boundary.
    """
    config_object(source_type, config)
    if _reader is None:
        raise AutoSourceError(
            "AUTO_SOURCE_ADAPTER_UNAVAILABLE",
            "本机自动读取适配器尚未接入，当前不会读取 WeChat/WXWork 或申请密钥",
        )
    return _reader(source_type, config, settings, allowed_folders=allowed_folders)


def public_connection(conn, settings, source_type: str):
    row = configured(conn, source_type)
    run = current_run(conn, source_type) if row else None
    success = current_success(conn, source_type) if row else None
    automatic = bool(row["automatic"]) if row else False
    total = selected = 0
    saved = False
    if row:
        account = account_id(source_type)
        total = conn.execute(
            "SELECT COUNT(*) FROM source_groups WHERE source_type=? AND account=?",
            (source_type, account),
        ).fetchone()[0]
        selected = conn.execute(
            "SELECT COUNT(*) FROM source_groups WHERE source_type=? AND account=? AND selected=1",
            (source_type, account),
        ).fetchone()[0]
        saved = conn.execute(
            "SELECT 1 FROM group_scopes WHERE source_type=? AND account=?",
            (source_type, account),
        ).fetchone() is not None
    if row is None:
        readiness = "not_configured"
    elif settings.fixture_mode:
        readiness = "not_implemented"
    elif not reader_available():
        readiness = "adapter_unavailable"
    elif run is not None and run["status"] == "running":
        readiness = "syncing"
    elif run is not None and run["error_code"] == "SYNC_INTERRUPTED":
        readiness = "recovering"
    elif not automatic:
        readiness = "paused"
    elif run is not None and run["status"] == "failed":
        readiness = "error"
    elif success is not None:
        readiness = "connected"
    else:
        # Both B1 and B2 require the administrator helper; this state is only
        # reachable once a reader exists (no-reader is adapter_unavailable).
        readiness = "needs_admin"
    return {
        "source_type": source_type,
        "connection_id": connection_id(source_type),
        "mode": "auto",
        "config": json.loads(row["config_json"]) if row else {},
        "configured": row is not None,
        "supported": not settings.fixture_mode,
        "readiness": readiness,
        "automatic": automatic,
        "interval_seconds": row["interval_seconds"] if row else 300,
        "revision": row["revision"] if row else 0,
        "updated_at": row["updated_at"] if row else None,
        "access": {
            "client": "weixin" if source_type == "wechat" else "wxwork",
            "requires_admin": True,
            "key_scan": "admin_helper_only",
            "adapter_available": reader_available(),
        },
        "group_scope": {"total": total, "selected": selected, "saved": saved},
        "schedule": schedule_snapshot(conn, source_type, run) if row else None,
        "run": {
            "status": run["status"],
            "job_id": run["id"],
            "sources_seen": run["sources_seen"],
            "items_written": run["events_written"],
            "error_code": run["error_code"],
        } if run else None,
        "last_success_at": success,
    }


def _owner(request):
    from .api import api_error

    check_local_request(request)
    require_owner(request)
    if request.app.state.settings.fixture_mode:
        raise api_error(409, "SYNC_DISABLED", "请在真实本机实例配置本机自动读取")


@router.get("")
def list_connections(request: Request):
    _owner(request)
    conn = connect(request.app.state.settings.db_path)
    try:
        return {
            "items": [public_connection(conn, request.app.state.settings, kind) for kind in SOURCE_TYPES],
            "data_mode": "real",
        }
    finally:
        conn.close()


@router.put("/{source_type}")
def save_connection(source_type: str, request: Request, payload: dict):
    from .api import api_error
    from .store import active_run

    _owner(request)
    if source_type not in SOURCE_TYPES:
        raise api_error(404, "CONNECTION_NOT_FOUND", "未知本机自动来源")
    if set(payload) != {"config", "automatic", "interval_seconds", "revision", "consent"}:
        raise api_error(422, "INVALID_AUTO_SOURCE", "请提交完整的本机自动来源配置")
    config = payload["config"]
    if (not isinstance(config, dict)
            or type(payload["automatic"]) is not bool or payload["consent"] is not True
            or type(payload["interval_seconds"]) is not int or not 60 <= payload["interval_seconds"] <= 86400
            or type(payload["revision"]) is not int or payload["revision"] < 0
            or len(json.dumps(config)) > 16000):
        raise api_error(422, "INVALID_AUTO_SOURCE", "请核对本机配置、60 至 86400 秒间隔及来源授权")
    try:
        config_object(source_type, config)
    except (ValueError, TypeError):
        raise api_error(422, "INVALID_AUTO_SOURCE", "请核对本机目录、账号标识、群范围和 OCR 配置") from None
    if payload["automatic"] and not reader_available():
        raise api_error(409, "AUTO_SOURCE_ADAPTER_UNAVAILABLE", "本机读取器尚未接入，不能开启自动同步")
    conn = connect(request.app.state.settings.db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        previous = configured(conn, source_type)
        revision = previous["revision"] if previous else 0
        if revision != payload["revision"]:
            raise api_error(409, "AUTO_SOURCE_CHANGED", "配置已变化，请重新读取后保存")
        if active_run(conn, connection_id(source_type)):
            raise api_error(409, "SYNC_RUNNING", "请先停止并等待当前同步结束，再修改配置")
        run_floor = conn.execute(
            "SELECT COALESCE(MAX(rowid),0) FROM sync_runs WHERE connection_id=?",
            (connection_id(source_type),),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO auto_source_connections"
            "(source_type,config_json,automatic,interval_seconds,revision,updated_at,run_floor) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(source_type) DO UPDATE SET "
            "config_json=excluded.config_json,automatic=excluded.automatic,"
            "interval_seconds=excluded.interval_seconds,revision=excluded.revision,"
            "updated_at=excluded.updated_at,run_floor=excluded.run_floor",
            (source_type, json.dumps(config, ensure_ascii=False), int(payload["automatic"]),
             payload["interval_seconds"], revision + 1, utc_now_iso(), run_floor),
        )
        conn.commit()
        return public_connection(conn, request.app.state.settings, source_type)
    finally:
        conn.close()


@router.post("/{source_type}/stop")
def stop_connection(source_type: str, request: Request, payload: dict):
    from .api import api_error
    from .sync import stop_auto_sync

    _owner(request)
    if source_type not in SOURCE_TYPES or set(payload) != {"job_id"} or (
        payload["job_id"] is not None and not isinstance(payload["job_id"], str)
    ):
        raise api_error(422, "INVALID_AUTO_SOURCE", "停止请求需要当前任务标识")
    return stop_auto_sync(request.app.state.settings, source_type, payload["job_id"])


@router.post("/{source_type}/catalog")
def discover_groups(source_type: str, request: Request):
    from .api import api_error
    from .source_groups import register_group

    _owner(request)
    if source_type not in SOURCE_TYPES:
        raise api_error(404, "CONNECTION_NOT_FOUND", "未知本机自动来源")
    conn = connect(request.app.state.settings.db_path)
    try:
        row = configured(conn, source_type)
        if row is None:
            raise api_error(409, "AUTO_SOURCE_MISSING", "请先保存本机自动来源配置")
        config, revision = json.loads(row["config_json"]), row["revision"]
        allowed = selected_folders(conn, source_type)
        try:
            _rows, report, rooms = read_rows(
                source_type, config, request.app.state.settings, allowed_folders=allowed
            )
        except AutoSourceError as exc:
            raise api_error(503, exc.code, str(exc)) from None
        except (OSError, ValueError, TypeError):
            raise api_error(422, "AUTO_SOURCE_READ_FAILED", "请核对客户端、账号、密钥和读取权限") from None
        conn.execute("BEGIN IMMEDIATE")
        if configured(conn, source_type)["revision"] != revision:
            raise api_error(409, "AUTO_SOURCE_CHANGED", "配置已变化，请重新读取群目录")
        account = account_id(source_type)
        for folder, label in rooms.items():
            register_group(conn, source_type, account, folder, label)
        conn.commit()
        return {"source_type": source_type, "groups": len(rooms), "data_mode": "real", **report}
    finally:
        conn.close()
