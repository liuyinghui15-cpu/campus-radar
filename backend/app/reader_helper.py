"""Administrator reader helper for B1/B2 real local readers.

Run only in an authorized Windows administrator PowerShell. The helper takes a
temporary read-only snapshot, applies the caller's explicit group scope, and
returns a sanitized count report. It never writes the product database, never
persists keys, and never emits message bodies unless the operator explicitly
writes a private local rows file for the product bridge.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from .db import SHANGHAI


class HelperError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _load_config(source: str, config_path: Path):
    if source == "wechat":
        from .wechat_local import load_config
    elif source == "wecom":
        from .wecom_local import load_config
    else:
        raise HelperError("INVALID_SOURCE", "source must be wechat or wecom")
    try:
        return load_config(config_path)
    except Exception as exc:
        raise HelperError("INVALID_CONFIG", f"cannot load {source} config") from exc


def _validate_scope(source: str, allowed_folders: list[str] | None) -> list[str]:
    if not allowed_folders:
        raise HelperError("SCOPE_REQUIRED", "explicit --allowed-folder is required; no groups read")
    folders = [folder.strip() for folder in allowed_folders if isinstance(folder, str) and folder.strip()]
    if not folders or len(folders) != len(set(folders)):
        raise HelperError("INVALID_SCOPE", "allowed folders must be unique nonempty strings")
    for folder in folders:
        if any(char in folder for char in ("\0", "\r", "\n")):
            raise HelperError("INVALID_SCOPE", "invalid group folder")
        if source == "wechat" and not folder.endswith("@chatroom"):
            raise HelperError("INVALID_SCOPE", "WeChat helper only accepts @chatroom groups")
        if source == "wecom" and not folder.startswith("R:"):
            raise HelperError("INVALID_SCOPE", "WeCom helper only accepts R: groups")
    return folders


def _read_source_rows(source: str, config, allowed_folders: list[str]):
    if source == "wechat":
        from .wechat_local import read_source_rows

        return read_source_rows(config, allowed_folders=allowed_folders)
    from .wecom_local import read_source_rows

    return read_source_rows(config, allowed_folders=allowed_folders)


def status(source: str, config_path: Path) -> dict:
    admin = is_admin()
    result = {"source": source, "requires_admin": True, "admin": admin, "ready": False}
    if not admin:
        result["error"] = {"code": "ADMIN_REQUIRED", "message": "run in administrator PowerShell"}
        return result
    _load_config(source, config_path)
    result["ready"] = True
    return result


def read(
    source: str,
    config_path: Path,
    allowed_folders: list[str] | None,
    *,
    rows_out: Path | None = None,
) -> dict:
    if not is_admin():
        raise HelperError("ADMIN_REQUIRED", "run in administrator PowerShell")
    folders = _validate_scope(source, allowed_folders)
    if rows_out is not None and not rows_out.is_absolute():
        raise HelperError("INVALID_OUTPUT", "rows output must be an absolute local path")
    config = _load_config(source, config_path)
    try:
        rows, report, _rooms = _read_source_rows(source, config, folders)
    except Exception as exc:
        text = str(exc).lower()
        if "key" in text or "administrator" in text:
            code = "KEY_UNAVAILABLE"
        else:
            code = "READER_FAILED"
        raise HelperError(code, "reader failed; check authorized client, config and administrator session") from exc
    if rows_out is not None:
        try:
            rows_out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            raise HelperError(
                "OUTPUT_WRITE_FAILED",
                "could not write private rows output; no raw rows were returned on stdout",
            ) from exc
    account = getattr(config, "self_wxid", None) if source == "wechat" else getattr(config, "expected_self_id", None)
    snapshot = report.get("snapshot_integrity") or {}
    audit = {
        "account_alias_hash": hashlib.sha256(f"{source}\0{account or ''}".encode()).hexdigest()[:16],
        "scope_count": len(folders),
        "scope_hashes": sorted(hashlib.sha256(f"{source}\0{folder}".encode()).hexdigest()[:16] for folder in folders),
        "files_read": len(snapshot),
        "messages_seen": report.get("messages_seen", 0),
        "errors": report.get("errors", 0),
        "wal_integrity": snapshot,
    }
    return {
        "source": source,
        "audit": audit,
        "report": report,
        "rows_out": str(rows_out) if rows_out is not None else None,
        "rows_written": len(rows) if rows_out is not None else 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.reader_helper")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("status", "read"):
        item = sub.add_parser(command)
        item.add_argument("--source", required=True, choices=("wechat", "wecom"))
        item.add_argument("--config", required=True, type=Path)
        if command == "read":
            item.add_argument("--allowed-folder", action="append", default=None)
            item.add_argument("--rows-out", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = status(args.source, args.config)
            print(json.dumps(result, ensure_ascii=False, indent=1))
            return 0 if result.get("ready") else 2
        result = read(args.source, args.config, args.allowed_folder, rows_out=args.rows_out)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    except HelperError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
