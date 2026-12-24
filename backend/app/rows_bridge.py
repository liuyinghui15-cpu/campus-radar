"""Bring private helper rows into the existing auto-source sync/extraction chain.

Rows files are produced locally by ``app.reader_helper``. This module never
reads client databases, never touches credentials, and never prints message
bodies. It registers a rows-file reader for ``auto_sources`` and drives the
normal worker, run status, group boundary, pause and recovery paths.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from .auto_sources import (
    AutoSourceError,
    config_object,
    configured,
    reset_auto_reader,
    set_auto_reader,
)
from .config import Settings
from .db import connect, init_db, utc_now_iso
from .store import active_run, create_run, recover_interrupted_runs
from .sync import SyncConflict, start_sync, stop_auto_sync

CONFIG_FIELDS = {
    "wechat": ("wechat_dir", "self_wxid", "lookback_hours", "poster_ocr_conversations", "node"),
    "wecom": (
        "account_dir", "expected_self_id", "expected_corp_id", "expected_corp_name",
        "groups_only", "allowed_conversations", "lookback_hours", "poster_ocr_conversations",
    ),
}


def _settings(db_path: str | Path) -> Settings:
    return Settings(
        mode="real", db_path=Path(db_path).resolve(), imap_host="", imap_port=993,
        mail_address=None, mail_password=None, mail_folder="INBOX",
        lookback_days=None, max_messages=None, api_host="127.0.0.1", api_port=0,
    )


def _extract_auto_config(source: str, config_path: str | Path) -> dict:
    payload = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("config must be a JSON object")
    config = {field: payload[field] for field in CONFIG_FIELDS[source] if field in payload}
    config_object(source, config)
    return config


def _validate_scope(source: str, allowed_folders, *, allow_empty: bool = False) -> list[str]:
    if source not in ("wechat", "wecom"):
        raise AutoSourceError("INVALID_SOURCE", "source must be wechat or wecom")
    if not isinstance(allowed_folders, list):
        raise AutoSourceError("INVALID_SCOPE", "allowed folders must be a list")
    if not allowed_folders and not allow_empty:
        raise AutoSourceError("SCOPE_REQUIRED", "explicit allowed folders are required")
    folders = []
    for folder in allowed_folders:
        if not isinstance(folder, str) or not folder.strip() or any(c in folder for c in "\0\r\n"):
            raise AutoSourceError("INVALID_SCOPE", "invalid group folder")
        if source == "wechat" and not folder.strip().endswith("@chatroom"):
            raise AutoSourceError("INVALID_SCOPE", "WeChat rows bridge only accepts @chatroom groups")
        if source == "wecom" and not folder.strip().startswith("R:"):
            raise AutoSourceError("INVALID_SCOPE", "WeCom rows bridge only accepts R: groups")
        folders.append(folder.strip())
    if len(folders) != len(set(folders)):
        raise AutoSourceError("INVALID_SCOPE", "allowed folders must be unique")
    return folders


def _ensure_auto_config(settings: Settings, source: str, config_path: str | Path | None, revision: int | None = None) -> None:
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        if config_path is None:
            if configured(conn, source) is None:
                raise AutoSourceError("AUTO_SOURCE_MISSING", "auto-source config is missing; pass --config")
            return
        config = _extract_auto_config(source, config_path)
        conn.execute("BEGIN IMMEDIATE")
        previous = configured(conn, source)
        if previous is None:
            conn.execute(
                "INSERT INTO auto_source_connections"
                "(source_type,config_json,automatic,interval_seconds,revision,updated_at,run_floor) "
                "VALUES (?,?,?,?,?,?,?)",
                (source, json.dumps(config, ensure_ascii=False), 0, 60, 1, utc_now_iso(), 0),
            )
            conn.commit()
            return
        if json.loads(previous["config_json"]) == config:
            conn.commit()
            return
        if active_run(conn, source + "-auto"):
            raise AutoSourceError("SYNC_RUNNING", "cannot change rows-bridge config while a sync is running")
        if revision is None or revision != previous["revision"]:
            raise AutoSourceError("AUTO_SOURCE_CHANGED", "auto-source config changed; pass the current revision")
        conn.execute(
            "UPDATE auto_source_connections SET config_json=?,revision=revision+1,updated_at=? WHERE source_type=?",
            (json.dumps(config, ensure_ascii=False), utc_now_iso(), source),
        )
        conn.commit()
    finally:
        conn.close()


def load_rows(source: str, rows_path: str | Path, allowed_folders: list[str], *, allow_empty: bool = False) -> tuple[list[dict], dict, dict]:
    folders = _validate_scope(source, allowed_folders, allow_empty=allow_empty)
    payload = json.loads(Path(rows_path).read_text(encoding="utf-8-sig"))
    rows = payload.get("rows") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("rows file must be a JSON array or an object with a rows array")
    allowed = set(folders)
    scoped = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("source_type") not in (None, source):
            continue
        if not row.get("folder") or not row.get("external_id") or not row.get("body_text"):
            continue
        if row["folder"] not in allowed:
            continue
        scoped.append(row)
    rooms = {row["folder"]: row.get("channel_label", row["folder"]) for row in scoped}
    return scoped, {
        "rows_seen": len(rows),
        "rows_in_scope": len(scoped),
        "groups": len(rooms),
    }, rooms


def make_reader(rows_path: str | Path, scope_folders: list[str], *, delay: float = 0, error_code: str | None = None):
    def reader(source_type, config, settings, *, allowed_folders=None):
        if error_code:
            raise AutoSourceError(error_code, "rows-bridge simulated reader failure")
        if delay:
            time.sleep(delay)
        scope = _validate_scope(source_type, scope_folders, allow_empty=True)
        if allowed_folders is not None:
            requested = set(allowed_folders)
            scope = [folder for folder in scope if folder in requested]
        rows, report, rooms = load_rows(source_type, rows_path, scope, allow_empty=True)
        return rows, report, rooms

    return reader


def _run_summary(settings: Settings, source: str) -> dict:
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        row = conn.execute(
            "SELECT * FROM sync_runs WHERE connection_id=? ORDER BY rowid DESC LIMIT 1",
            (source + "-auto",),
        ).fetchone()
        count = conn.execute(
            "SELECT COUNT(*) FROM sources WHERE source_type=? AND account=?",
            (source, source + "-local"),
        ).fetchone()[0]
        return {
            "status": row["status"] if row else "idle",
            "job_id": row["id"] if row else None,
            "sources_seen": row["sources_seen"] if row else 0,
            "items_written": row["events_written"] if row else 0,
            "error": ({"code": row["error_code"], "message": row["error_message"]}
                      if row and row["error_code"] else None),
            "source_count": count,
        }
    finally:
        conn.close()


def wait_for_run(settings: Settings, source: str, job_id: str, timeout: float | None = None) -> dict:
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        conn = connect(settings.db_path)
        try:
            row = conn.execute("SELECT status FROM sync_runs WHERE id=?", (job_id,)).fetchone()
        finally:
            conn.close()
        if row is not None and row["status"] != "running":
            return _run_summary(settings, source)
        if deadline is not None and time.monotonic() >= deadline:
            summary = _run_summary(settings, source)
            summary["run_status"] = summary.get("status", "running")
            summary["status"] = "timed_out"
            summary["job_id"] = job_id
            summary["timeout_seconds"] = timeout
            return summary
        time.sleep(0.05)


def run_once(
    settings: Settings,
    source: str,
    rows_path: str | Path,
    allowed_folders: list[str],
    *,
    config_path: str | Path | None = None,
    revision: int | None = None,
    delay: float = 0,
    error_code: str | None = None,
    timeout: float | None = None,
) -> dict:
    try:
        folders = _validate_scope(source, allowed_folders)
        _ensure_auto_config(settings, source, config_path, revision)
    except AutoSourceError as exc:
        return {"status": "failed", "error": {"code": exc.code, "message": str(exc)},
                "sources_seen": 0, "items_written": 0, "source_count": 0}
    set_auto_reader(make_reader(rows_path, folders, delay=delay, error_code=error_code))
    try:
        job_id = start_sync(settings, source + "-auto")
        result = wait_for_run(settings, source, job_id, timeout=timeout)
        if result.get("status") == "timed_out":
            try:
                stop_auto_sync(settings, source, job_id)
                result["stop_requested"] = True
            except Exception as exc:
                result["stop_requested"] = False
                result["stop_error"] = type(exc).__name__
            result["job_id"] = job_id
    except SyncConflict as exc:
        summary = _run_summary(settings, source)
        return {
            "status": "running",
            "job_id": exc.job_id,
            "run_status": summary.get("status", "running"),
            "error": {"code": "SYNC_RUNNING", "message": "a sync job is already running"},
            "sources_seen": summary.get("sources_seen", 0),
            "items_written": summary.get("items_written", 0),
            "source_count": summary.get("source_count", 0),
        }
    except Exception as exc:
        code = getattr(exc, "code", "SYNC_FAILED")
        return {"status": "failed", "error": {"code": code, "message": str(exc)},
                "sources_seen": 0, "items_written": 0, "source_count": _run_summary(settings, source)["source_count"]}
    finally:
        reset_auto_reader()
    return result


def acceptance(
    source: str,
    rows_path: str | Path,
    allowed_folders: list[str],
    config_path: str | Path,
    *,
    next_rows_path: str | Path | None = None,
) -> dict:
    try:
        folders = _validate_scope(source, allowed_folders)
    except AutoSourceError as exc:
        return {"source": source, "scope": allowed_folders, "status": "failed",
                "error": {"code": exc.code, "message": str(exc)}, "steps": []}
    with tempfile.TemporaryDirectory(prefix="rows-bridge-") as directory:
        settings = _settings(Path(directory) / "rows-bridge.db")
        steps = []

        first = run_once(settings, source, rows_path, folders, config_path=config_path)
        steps.append({"step": "initial", **first})

        second = run_once(
            settings, source, next_rows_path or rows_path, folders,
            config_path=config_path,
        )
        steps.append({"step": "incremental", **second})

        # Pause: a slow reader leaves the worker alive long enough for stop.
        set_auto_reader(make_reader(rows_path, folders, delay=0.4))
        try:
            job_id = start_sync(settings, source + "-auto")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if _run_summary(settings, source)["status"] == "running":
                    break
                time.sleep(0.01)
            stop_auto_sync(settings, source, job_id)
            paused = wait_for_run(settings, source, job_id)
        finally:
            reset_auto_reader()
        steps.append({"step": "pause", **paused})

        # Restart recovery is the existing startup DB recovery path.
        conn = connect(settings.db_path)
        try:
            interrupted_id = create_run(conn, "real", source + "-auto")
            recover_interrupted_runs(conn)
        finally:
            conn.close()
        steps.append({"step": "restart_recovery", **_run_summary(settings, source)})

        # Offline: reader fails before rows; existing sources stay.
        before = _run_summary(settings, source)["source_count"]
        offline = run_once(settings, source, rows_path, folders, config_path=config_path,
                           error_code="CLIENT_NOT_RUNNING")
        after = _run_summary(settings, source)["source_count"]
        steps.append({"step": "offline", "before_count": before, "after_count": after, **offline})

        retry = run_once(settings, source, rows_path, folders, config_path=config_path)
        steps.append({"step": "offline_retry", **retry})
        return {"source": source, "scope": allowed_folders, "steps": steps,
                "scope_note": "rows are local/private; report contains counts only"}


def recover(settings: Settings, source: str) -> dict:
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        active = active_run(conn, source + "-auto")
        recovered = recover_interrupted_runs(conn, source + "-auto")
        return {
            "source": source,
            "status": "recovered" if recovered else "clean",
            "recovered": recovered,
            "previous_job_id": active["id"] if active is not None else None,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.rows_bridge")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="import rows through the auto sync/extract chain")
    run.add_argument("--source", required=True, choices=("wechat", "wecom"))
    run.add_argument("--rows", required=True, type=Path)
    run.add_argument("--config", type=Path, default=None)
    run.add_argument("--revision", type=int, default=None)
    run.add_argument("--timeout", type=float, default=0, help="seconds to wait; 0 waits until completion")
    run.add_argument("--db", required=True, type=Path)
    run.add_argument("--allowed-folder", action="append", required=True)
    acceptance_parser = sub.add_parser("acceptance", help="run initial/incremental/pause/restart/offline sequence")
    acceptance_parser.add_argument("--source", required=True, choices=("wechat", "wecom"))
    acceptance_parser.add_argument("--rows", required=True, type=Path)
    acceptance_parser.add_argument("--next-rows", type=Path, default=None)
    acceptance_parser.add_argument("--config", required=True, type=Path)
    acceptance_parser.add_argument("--allowed-folder", action="append", required=True)
    recover_parser = sub.add_parser("recover", help="mark orphaned running syncs interrupted after process exit")
    recover_parser.add_argument("--source", required=True, choices=("wechat", "wecom"))
    recover_parser.add_argument("--db", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            result = run_once(
                _settings(args.db), args.source, args.rows, args.allowed_folder,
                config_path=args.config, revision=args.revision,
                timeout=(args.timeout if args.timeout and args.timeout > 0 else None),
            )
        elif args.command == "recover":
            result = recover(_settings(args.db), args.source)
        else:
            result = acceptance(
                args.source, args.rows, args.allowed_folder, args.config,
                next_rows_path=args.next_rows,
            )
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 2 if result.get("status") in ("failed", "timed_out") else 0
    except AutoSourceError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}, ensure_ascii=False))
        return 2
    except Exception as exc:
        print(json.dumps({"error": {"code": "BRIDGE_FAILED", "message": str(exc)}}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
