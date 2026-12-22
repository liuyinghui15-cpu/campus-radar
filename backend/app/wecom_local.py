"""B1 local, read-only WeCom (企业微信) source adapter.

This module is a CLI-only adapter. It reads an explicitly authorized local
WeCom account database (``WXWork.exe``), never the live client directory, and
feeds normalised ``SourceMessage`` rows into campus-radar. The server process
does not scan client processes or auto-sync this source.

The snapshot/WAL/SQLCipher and text-decoding logic follows the team-reviewed
reference implementation in the offline ``weixin-todo`` project. Its documented
algorithm references are jiebao776/wxwork-decrypt and
99Gaoxiaoqi/wecom-alert-suite; the reference project's licence review is
recorded in the B1 handoff. No key or decrypted database is persisted by this
module: the key exists in memory for one sync, and decrypted snapshots live in a
temporary directory removed on exit.

Scope confirmed by 覃: fixed 大湾区大学 account, all ``R:`` group conversations,
private chats / assistant / O: app conversations excluded. Group text may be
sent to DeepSeek for extraction/assistant as approved; this adapter itself never
uploads anything.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .config import Settings, load_settings
from .db import SHANGHAI, connect as db_connect, init_db, utc_now_iso
from .sources import WECOM_ACCOUNT, SourceInputError
from .store import upsert_source_message

MAGIC = b"SQLite format 3\0"
PAGE = 4096
TABLE_NAMES = ("message_table", "message_small_table", "kf_message_tableV1")
OCR_PS = Path(__file__).with_name("wecom_ocr.ps1")
IMAGE_NAME = re.compile(
    r"(?i)^-?([0-9a-f]{32})(?:_compress|_thumb|_t)?\.(?:jpg|jpeg|png|webp|gif)$"
)
IMAGE_REF = re.compile(
    rb"(?i)(?<![0-9a-f])([0-9a-f]{32})(?:_compress|_thumb|_t)?\.(?:jpg|jpeg|png|webp|gif)"
)
MAX_IMAGE_BYTES = 30 * 1024 * 1024
DAT_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8", b"BM")
COVERAGE_TEXT = (
    "企业微信本地只读（本机企业微信账号数据库快照）；仅群聊文本消息类型 0/2；"
    "图片/语音/文件/卡片及 OCR 未解析；回看 {hours} 小时；密钥仅内存使用、未持久化；"
    "未使用官方 API。"
)
COVERAGE_OCR = (
    "企业微信本地只读（本机企业微信账号数据库快照）；图片正文为本机 OCR 识别"
    "（本机识别，需人工核对），未联网取图；回看 {hours} 小时；"
    "密钥仅内存使用、未持久化；未使用官方 API。"
)


class WeComSourceError(RuntimeError):
    """A local WeCom source cannot be read/validated safely."""


@dataclass(frozen=True)
class WeComConfig:
    account_dir: Path
    expected_self_id: str
    expected_corp_id: str
    expected_corp_name: str
    groups_only: bool = True
    lookback_hours: int = 72
    allowed_conversations: tuple[str, ...] = ()
    poster_ocr_conversations: tuple[str, ...] = ("*",)
    enabled: bool = True


# ---------------------------------------------------------------------------
# Configuration


def _one_line(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceInputError(f"{name} must be a nonempty string")
    clean = re.sub(r"[\r\n]+", " ", value).strip()
    if not clean:
        raise SourceInputError(f"{name} must be a nonempty string")
    return clean


def _id_value(value: Any, name: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise SourceInputError(f"{name} must be an account/company id")
    text = str(value).strip()
    if not text:
        raise SourceInputError(f"{name} must be a nonempty id")
    return text


def _conversation_list(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise SourceInputError(f"{name} must be a list")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SourceInputError(f"{name} contains an empty conversation id")
        item = item.strip()
        if item != "*" and not item.startswith("R:"):
            raise SourceInputError(f"{name} only allows R: group conversations or '*'")
        if item not in result:
            result.append(item)
    return tuple(result)


def config_from_dict(payload: Any) -> WeComConfig:
    if not isinstance(payload, dict):
        raise SourceInputError("WeCom config must be a JSON object")
    if payload.get("enabled") is not True:
        raise SourceInputError("WeCom config is disabled (enabled must be true)")
    if payload.get("groups_only") is not True:
        raise SourceInputError("WeCom config must set groups_only=true; private chats are not allowed")
    try:
        lookback = int(payload.get("lookback_hours", 72))
    except (TypeError, ValueError):
        raise SourceInputError("lookback_hours must be an integer") from None
    if not 1 <= lookback <= 720:
        raise SourceInputError("lookback_hours must be between 1 and 720")
    account_dir = payload.get("account_dir")
    if not isinstance(account_dir, str) or not account_dir.strip():
        raise SourceInputError("account_dir must be a nonempty local path")
    return WeComConfig(
        account_dir=Path(account_dir).expanduser(),
        expected_self_id=_id_value(payload.get("expected_self_id"), "expected_self_id"),
        expected_corp_id=_id_value(payload.get("expected_corp_id"), "expected_corp_id"),
        expected_corp_name=_one_line(payload.get("expected_corp_name"), "expected_corp_name"),
        groups_only=True,
        lookback_hours=lookback,
        allowed_conversations=_conversation_list(
            payload.get("allowed_conversations", []), "allowed_conversations"
        ),
        poster_ocr_conversations=_conversation_list(
            payload.get("poster_ocr_conversations", ["*"]), "poster_ocr_conversations"
        ),
    )


def load_config(path: str | Path) -> WeComConfig:
    config_path = Path(path)
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise WeComSourceError("WeCom config could not be read") from exc
    except json.JSONDecodeError as exc:
        raise WeComSourceError("WeCom config is not valid JSON") from exc
    return config_from_dict(payload)


# ---------------------------------------------------------------------------
# Read-only snapshot / SQLCipher / WAL validation


def iv(page: int) -> bytes:
    value = page + 1
    block = b""
    for _ in range(4):
        quotient = value // 52774
        value = 40692 * (value - 52774 * quotient) - 3791 * quotient
        if value < 0:
            value += 2147483399
        block += struct.pack("<I", value & 0xFFFFFFFF)
    return hashlib.md5(block).digest()


def _aes_decrypt(key: bytes, page: int, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    page_key = hashlib.md5(key + struct.pack("<I", page) + b"sAlT").digest()
    decryptor = Cipher(algorithms.AES(page_key), modes.CBC(iv(page))).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def _matches_key(key: bytes, page_data: bytes) -> bool:
    return len(key) == 16 and len(page_data) >= 32 and _aes_decrypt(
        key, 1, page_data[8:16] + page_data[24:32]
    )[:8] == page_data[16:24]


def decrypt_page(key: bytes, page_data: bytes, page_number: int) -> bytes:
    if len(page_data) != PAGE:
        raise WeComSourceError("unaligned encrypted database page")
    if page_number == 1:
        decrypted = _aes_decrypt(key, page_number, page_data[8:16] + page_data[24:])
        if decrypted[:8] != page_data[16:24]:
            raise WeComSourceError("page 1 key validation failed")
        return MAGIC + decrypted
    return _aes_decrypt(key, page_number, page_data)


def _parse_tasklist_wecom_pids(output: str) -> list[int]:
    pids: list[int] = []
    for row in csv.reader(io.StringIO(output)):
        if len(row) > 1 and row[0].strip().lower() == "wxwork.exe":
            try:
                pids.append(int(row[1]))
            except ValueError:
                continue
    return pids


def _parse_powershell_pids(output: str) -> list[int]:
    pids: list[int] = []
    for line in output.splitlines():
        value = line.strip()
        if value.isdigit():
            pids.append(int(value))
    return pids


def _enum_wxwork_pids() -> list[int]:
    """Direct Windows process enumeration, independent of subprocess visibility.

    This is an experimental third fallback. It opens each candidate with
    PROCESS_QUERY_LIMITED_INFORMATION only to read its image name; it never
    reads process memory. C's DSH test showed EnumProcesses returned only 38
    PIDs and did not include WXWork.exe; even with a PID, VM_READ /
    QUERY_INFORMATION / ALL_ACCESS failed, so DSH cannot run find_key. Do not
    add further fallbacks (psutil has the same limitation).
    """
    if sys.platform != "win32":
        return []
    import ctypes as C
    from ctypes import wintypes

    psapi = C.WinDLL("psapi", use_last_error=True)
    kernel32 = C.WinDLL("kernel32", use_last_error=True)
    psapi.EnumProcesses.argtypes = [
        C.POINTER(wintypes.DWORD), wintypes.DWORD, C.POINTER(wintypes.DWORD)
    ]
    psapi.EnumProcesses.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, C.POINTER(wintypes.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    capacity = 4096
    pids: list[int] = []
    while capacity <= 65536:
        array = (wintypes.DWORD * capacity)()
        required = wintypes.DWORD()
        if not psapi.EnumProcesses(array, C.sizeof(array), C.byref(required)):
            return []
        count = required.value // C.sizeof(wintypes.DWORD)
        if count < capacity:
            for process_id in array[:count]:
                if not process_id:
                    continue
                handle = kernel32.OpenProcess(0x1000, False, int(process_id))
                if not handle:
                    continue
                try:
                    buffer = C.create_unicode_buffer(32768)
                    size = wintypes.DWORD(len(buffer))
                    if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, C.byref(size)):
                        if buffer.value.rsplit("\\", 1)[-1].lower() == "wxwork.exe":
                            pids.append(int(process_id))
                finally:
                    kernel32.CloseHandle(handle)
            break
        capacity *= 2
    return sorted(set(pids))


def wecom_process_ids() -> list[int]:
    """Find WXWork.exe PIDs, trying tasklist, PowerShell, then EnumProcesses.

    ``tasklist`` can hide an elevated WXWork.exe main process from a restricted
    Python shell while still showing WXWorkWeb.exe. C's DSH field check found
    that tasklist, powershell.exe and direct EnumProcesses all failed to expose
    WXWork.exe, and OpenProcess could not obtain process-memory access even for a
    known PID; DSH therefore cannot run find_key. Use an administrator PowerShell;
    stop adding more fallbacks (psutil has the same limitation).
    """
    attempts = (
        (
            ["tasklist", "/FI", "IMAGENAME eq WXWork.exe", "/FO", "CSV", "/NH"],
            _parse_tasklist_wecom_pids,
        ),
        (
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "Get-Process -Name WXWork -ErrorAction SilentlyContinue | ForEach-Object { $_.Id }"],
            _parse_powershell_pids,
        ),
    )
    for command, parser in attempts:
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, errors="replace", check=False, timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode != 0:
            continue
        pids = parser(result.stdout)
        if pids:
            return sorted(set(pids))
    return _enum_wxwork_pids()


def find_key(db_path: str | Path, seconds: int = 90) -> bytes:
    """Find the configured account's SQLCipher key in ``WXWork.exe`` memory.

    The key is returned to the caller only and is never written to disk or
    logged. Raises before reading any source database if WXWork is unavailable.
    """
    if sys.platform != "win32":
        raise WeComSourceError("WeCom key extraction is only available on Windows")
    import ctypes as C
    import ctypes.wintypes as W

    with Path(db_path).open("rb") as handle:
        page = handle.read(PAGE)
    if page[:16] == MAGIC:
        raise WeComSourceError("unexpected plaintext source database")

    api = C.WinDLL("kernel32", use_last_error=True)

    class MemoryInfo(C.Structure):
        _fields_ = [
            ("base", C.c_void_p),
            ("alloc", C.c_void_p),
            ("allocprot", W.DWORD),
            ("size", C.c_size_t),
            ("state", W.DWORD),
            ("protect", W.DWORD),
            ("type", W.DWORD),
        ]

    api.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    api.OpenProcess.restype = W.HANDLE
    api.VirtualQueryEx.argtypes = [W.HANDLE, C.c_void_p, C.POINTER(MemoryInfo), C.c_size_t]
    api.VirtualQueryEx.restype = C.c_size_t
    api.ReadProcessMemory.argtypes = [
        W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)
    ]
    api.ReadProcessMemory.restype = W.BOOL
    api.CloseHandle.argtypes = [W.HANDLE]

    pids = wecom_process_ids()
    if not pids:
        raise WeComSourceError(
            "WXWork.exe is not visible from this terminal; open the authorized "
            "account in WeCom and run from an administrator PowerShell "
            "(restricted shells may only show WXWorkWeb)"
        )
    pattern = re.compile(
        rb"[\x00\x01\x02]\x00\x00\x00(?:[\x01\x02]\x00\x00\x00|\x00[\x10\x20\x40]\x00\x00)"
    )
    seen: set[bytes] = set()
    started = time.monotonic()

    def check(candidate: bytes) -> bool:
        if len(candidate) != 16 or candidate in seen or len(set(candidate)) < 6:
            return False
        seen.add(candidate)
        return _matches_key(candidate, page)

    for pid in pids:
        handle = api.OpenProcess(0x410, False, pid)
        if not handle:
            continue
        try:
            address = 0
            info = MemoryInfo()
            while time.monotonic() - started < seconds and api.VirtualQueryEx(
                handle, address, C.byref(info), C.sizeof(info)
            ):
                base = info.base or 0
                size = info.size
                # Readonly committed private memory, never write to WXWork.
                readable = (
                    info.state == 0x1000
                    and not (info.protect & 0x100)
                    and info.protect & 0xFF in {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}
                )
                if readable:
                    for offset in range(0, size, 2 * 1024 * 1024):
                        if time.monotonic() - started >= seconds:
                            break
                        count = C.c_size_t()
                        buffer = C.create_string_buffer(
                            min(2 * 1024 * 1024 + 128, size - offset)
                        )
                        api.ReadProcessMemory(
                            handle, base + offset, buffer, len(buffer), C.byref(count)
                        )
                        chunk = buffer.raw[: count.value]
                        for hit in re.finditer(rb"x'([0-9a-fA-F]{32,96})'", chunk):
                            key = bytes.fromhex(hit.group(1).decode())[:16]
                            if check(key):
                                return key
                        for hit in pattern.finditer(chunk):
                            pos = hit.start()
                            if (base + offset + pos) % 4 == 0 and pos + 24 <= len(chunk):
                                key = chunk[pos + 8:pos + 24]
                                if check(key):
                                    return key
                address = base + size
                if address <= base:
                    break
        finally:
            api.CloseHandle(handle)
    raise WeComSourceError(
        "No verified key for the configured account; open that account in WeCom and retry"
    )


def wal_checksum(data: bytes, state: tuple[int, int] = (0, 0), endian: str = "<") -> tuple[int, int]:
    if len(data) % 8:
        raise WeComSourceError("WAL checksum block alignment")
    first, second = state
    for x, y in struct.iter_unpack(endian + "II", data):
        first = (first + x + second) & 0xFFFFFFFF
        second = (second + y + first) & 0xFFFFFFFF
    return first, second


def wal_frames(wal: bytes) -> tuple[list[tuple[int, bytes]], int]:
    if not wal:
        return [], 0
    if len(wal) < 32:
        raise WeComSourceError("incomplete WAL header")
    magic, version, page_size = struct.unpack(">III", wal[:12])
    if magic not in (0x377F0682, 0x377F0683) or version != 3007000 or page_size != PAGE:
        raise WeComSourceError("unsupported WAL format")
    endian = "<" if magic == 0x377F0682 else ">"
    checksum = wal_checksum(wal[:24], endian=endian)
    if checksum != struct.unpack(">II", wal[24:32]):
        raise WeComSourceError("invalid WAL header checksum")
    frames: list[tuple[int, bytes]] = []
    last_commit = 0
    database_size = 0
    for offset in range(32, len(wal) - (24 + PAGE) + 1, 24 + PAGE):
        header = wal[offset:offset + 24]
        page = wal[offset + 24:offset + 24 + PAGE]
        if header[8:16] != wal[16:24]:
            break  # stale frames left after a WAL reset
        expected = wal_checksum(header[:8] + page, checksum, endian)
        if expected != struct.unpack(">II", header[16:24]):
            raise WeComSourceError("WAL frame checksum mismatch")
        checksum = expected
        page_number, commit = struct.unpack(">II", header[:8])
        if not page_number:
            raise WeComSourceError("invalid WAL page number")
        frames.append((page_number, page))
        if commit:
            last_commit = len(frames)
            database_size = commit
    return frames[:last_commit], database_size


def stable_snapshot(source: Path) -> tuple[bytes, bytes]:
    wal = source.with_name(source.name + "-wal")
    for _ in range(3):
        base = source.read_bytes()
        wal_bytes = wal.read_bytes() if wal.exists() else b""
        base_again = source.read_bytes()
        wal_again = wal.read_bytes() if wal.exists() else b""
        if base == base_again and wal_bytes == wal_again:
            return base, wal_bytes
        time.sleep(0.2)
    raise WeComSourceError("database/WAL changed while copying; retry when the client is quieter")


def readonly_connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    connection.row_factory = sqlite3.Row
    return connection


def snapshot_database(source: Path, output: Path, key: bytes) -> dict[str, Any]:
    base, wal = stable_snapshot(source)
    if not _matches_key(key, base):
        raise WeComSourceError("configured database does not match the verified key")
    frames, database_size = wal_frames(wal)
    data = bytearray()
    for offset in range(0, len(base), PAGE):
        data.extend(decrypt_page(key, base[offset:offset + PAGE], offset // PAGE + 1))
    for page_number, page in frames:
        end = page_number * PAGE
        if end > len(data):
            data.extend(b"\0" * (end - len(data)))
        data[(page_number - 1) * PAGE:end] = decrypt_page(key, page, page_number)
    if database_size:
        data = data[:database_size * PAGE]
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output.with_suffix(".tmp.db")
    temp_path.write_bytes(data)
    try:
        connection = readonly_connect(temp_path)
        try:
            integrity = [row[0] for row in connection.execute("PRAGMA integrity_check")]
            if integrity != ["ok"]:
                raise WeComSourceError("decrypted snapshot failed SQLite integrity check")
        finally:
            connection.close()
        temp_path.replace(output)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return {
        "source_sha256": hashlib.sha256(base).hexdigest(),
        "wal_sha256": hashlib.sha256(wal).hexdigest(),
        "wal_frames": len(frames),
        "wal_bytes": len(wal),
        "integrity": "ok",
    }


def snapshot_account(account_dir: str | Path, output_dir: str | Path) -> dict[str, Any]:
    account = Path(account_dir)
    if not re.fullmatch(r"\d{10,20}", account.name) or not (account / "Data" / "message.db").is_file():
        raise WeComSourceError("invalid explicit account directory")
    key = find_key(account / "Data" / "message.db")
    reports: dict[str, Any] = {}
    for name in ("company", "user", "session", "message"):
        reports[name] = snapshot_database(
            account / "Data" / f"{name}.db", Path(output_dir) / f"{name}.db", key
        )
    return reports


# ---------------------------------------------------------------------------
# Text / protobuf decoding


def _varint(data: bytes, index: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if index >= len(data):
            raise ValueError("truncated varint")
        byte = data[index]
        index += 1
        value |= (byte & 127) << shift
        if not (byte & 128):
            return value, index
    raise ValueError("invalid varint")


def _proto(data: bytes) -> list[tuple[int, int, Any]]:
    fields: list[tuple[int, int, Any]] = []
    index = 0
    while index < len(data):
        tag, index = _varint(data, index)
        field, wire = tag >> 3, tag & 7
        if not field:
            raise ValueError("invalid field")
        if wire == 0:
            value, index = _varint(data, index)
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            if index + size > len(data):
                raise ValueError("truncated fixed")
            value = data[index:index + size]
            index += size
        elif wire == 2:
            size, index = _varint(data, index)
            if size > len(data) - index:
                raise ValueError("truncated bytes")
            value = data[index:index + size]
            index += size
        else:
            raise ValueError("unsupported wire type")
        fields.append((field, wire, value))
    return fields


def _text_leaves(data: bytes, depth: int = 0) -> list[str]:
    if depth > 8:
        return []
    try:
        fields = _proto(data)
    except ValueError:
        fields = []
    nested: list[str] = []
    for _, wire, value in fields:
        if wire == 2:
            nested.extend(_text_leaves(value, depth + 1))
    if nested:
        return nested
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    if text and all(ch in "\n\r\t" or ord(ch) >= 32 for ch in text):
        return [text]
    return []


def decode_content(raw: Any, content_type: Any) -> tuple[str, str]:
    if isinstance(raw, str):
        return raw, "text"
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return "", "empty"
    try:
        kind = int(content_type)
    except (TypeError, ValueError):
        kind = -1
    if kind not in (0, 2):
        return f"[企微非文本消息 type={content_type}，未解析附件/卡片]", "unsupported"
    try:
        parts: list[str] = []
        for field, wire, segment in _proto(bytes(raw)):
            if field != 1 or wire != 2:
                continue
            for inner_field, inner_wire, payload in _proto(segment):
                if inner_field == 2 and inner_wire == 2:
                    parts.extend(_text_leaves(payload))
        if parts:
            return "".join(parts), "protobuf-text"
    except ValueError:
        pass
    return "[企微文本解码失败，需客户端核实]", "decode-failed"


# ---------------------------------------------------------------------------
# Optional local poster OCR (no network, Windows.Media.Ocr only)


def wecom_image_candidates(account_dir: Path, raw_content: Any) -> list[Path]:
    if not isinstance(raw_content, (bytes, bytearray)):
        raw_content = str(raw_content or "").encode("utf-8", "ignore")
    hashes = list(dict.fromkeys(
        item.decode("ascii").lower() for item in IMAGE_REF.findall(bytes(raw_content))
    ))
    root = Path(account_dir) / "Cache" / "Image"
    if not hashes or not root.is_dir():
        return []
    paths: list[Path] = []
    for image_hash in hashes:
        for path in root.rglob("*" + image_hash + "*"):
            if not path.is_file() or path.is_symlink():
                continue
            if path.stat().st_size > MAX_IMAGE_BYTES:
                continue
            match = IMAGE_NAME.fullmatch(path.name)
            if match and match.group(1).lower() == image_hash:
                paths.append(path)
    unique = list(dict.fromkeys(paths))
    unique.sort(
        key=lambda item: (
            bool(re.search(r"(?i)_(?:compress|thumb|t)\.", item.name)),
            -item.stat().st_size,
        )
    )
    return unique


def _xor_decode_dat(data: bytes) -> bytes:
    if not data:
        raise ValueError("empty image")
    for signature in DAT_SIGNATURES:
        if data.startswith(signature):
            return data
        key = data[0] ^ signature[0]
        head = bytes(byte ^ key for byte in data[:max(len(signature), 12)])
        valid = head.startswith(signature)
        if signature.startswith(b"RIFF"):
            valid = head.startswith(b"RIFF") and head[8:12] == b"WEBP"
        if valid:
            return bytes(byte ^ key for byte in data)
    if len(data) > 12:
        key = data[0] ^ ord("R")
        head = bytes(byte ^ key for byte in data[:12])
        if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
            return bytes(byte ^ key for byte in data)
    raise ValueError("unsupported or encrypted image format")


def _prepare_image(path: Path, temp_dir: str) -> Path:
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    from PIL import Image

    raw = path.read_bytes()
    if path.suffix.lower() == ".dat":
        raw = _xor_decode_dat(raw)
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        if image.width * image.height > 50_000_000:
            raise ValueError("image dimensions too large")
        output = Path(temp_dir) / (hashlib.sha256(str(path).encode()).hexdigest()[:20] + ".png")
        image.convert("RGB").save(output, format="PNG")
    return output


def _run_windows_ocr(items: list[dict[str, str]], temp_dir: str) -> dict[str, dict[str, Any]]:
    if not items:
        return {}
    powershell = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    manifest = Path(temp_dir) / "manifest.json"
    result_path = Path(temp_dir) / "result.json"
    manifest.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_PS),
         str(manifest), str(result_path)],
        cwd=str(OCR_PS.parent), check=True, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    rows = json.loads(result_path.read_text(encoding="utf-8-sig"))
    if isinstance(rows, dict):
        rows = [rows]
    return {str(row.get("id")): row for row in rows if isinstance(row, dict)}


def recognize_path_map(path_map: dict[str, str]) -> dict[str, dict[str, Any]]:
    """OCR {opaque message key: local image path}; temporary copies are removed."""
    if sys.platform != "win32":
        return {key: {"status": "ocr-unavailable", "text": ""} for key in path_map}
    output: dict[str, dict[str, Any]] = {}
    if not path_map:
        return output
    with tempfile.TemporaryDirectory(prefix="wecom-ocr-") as temp_dir:
        items: list[dict[str, str]] = []
        for key, path in path_map.items():
            try:
                prepared = _prepare_image(Path(path), temp_dir)
                items.append({"id": str(key), "path": str(prepared)})
            except Exception as exc:
                output[str(key)] = {
                    "status": "image-unreadable", "text": "", "error": type(exc).__name__,
                }
        try:
            rows = _run_windows_ocr(items, temp_dir)
        except Exception as exc:
            for item in items:
                output[item["id"]] = {
                    "status": "ocr-unavailable", "text": "", "error": type(exc).__name__,
                }
            return output
        for item in items:
            row = rows.get(item["id"])
            if not row or row.get("status") != "ok":
                output[item["id"]] = {
                    "status": "ocr-failed", "text": "",
                    "error": (row or {}).get("error", "NoResult"),
                }
                continue
            text = re.sub(r"\n{3,}", "\n\n", str(row.get("text") or "")).strip()
            text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)
            text = re.sub(r"(?<=\d)\s+(?=\d)", "", text)
            text = re.sub(r"(?<=\d)\s+(?=[年月日时分秒点])", "", text)
            text = re.sub(r"(?<=[年月日时分秒点])\s+(?=\d)", "", text)
            text = re.sub(r"\s*([:：,，。·])\s*", r"\1", text)
            meaningful = sum(ch.isalnum() or "\u3400" <= ch <= "\u9fff" for ch in text)
            output[item["id"]] = {
                "status": "recognized" if meaningful >= 6 else "little-text", "text": text,
            }
    return output


def enrich_wecom_images(
    messages: list[dict[str, Any]],
    account_dir: Path,
    allowed_conversations: Sequence[str],
) -> None:
    """Attach local OCR text to authorized group messages; raw media is transient."""
    allowed = set(allowed_conversations)
    if not allowed:
        return
    paths: dict[str, str] = {}
    for message in messages:
        raw = message.pop("_raw_media", None)
        conversation = str(message.get("folder") or "")
        permitted = conversation in allowed or ("*" in allowed and conversation.startswith("R:"))
        if raw is None or not permitted or not isinstance(raw, (bytes, bytearray)):
            continue
        if not IMAGE_REF.search(bytes(raw)):
            continue
        candidates = wecom_image_candidates(account_dir, raw)
        if candidates:
            key = str(message.get("external_id") or "")
            paths[key] = str(candidates[0])
            message["_poster_key"] = key
        else:
            message["poster_status"] = "missing-local-image"
    results = recognize_path_map(paths)
    for message in messages:
        key = message.pop("_poster_key", None)
        if key:
            result = results.get(key, {"status": "ocr-failed", "text": ""})
            message["poster_status"] = result["status"]
            message["poster_text"] = result.get("text", "")


def format_annotation(message: dict[str, Any]) -> str:
    text = (message.get("poster_text") or "").strip()
    if text:
        return "海报OCR（本机识别，需人工核对）：" + text
    return ""


# ---------------------------------------------------------------------------
# Identity / extraction


def validate_identity(snapshot_dir: str | Path, config: WeComConfig) -> None:
    if config.account_dir.name != config.expected_self_id:
        raise WeComSourceError("account directory/id mismatch")
    user_db = readonly_connect(Path(snapshot_dir) / "user.db")
    try:
        row = user_db.execute(
            "select corp_id from user_table where id=?", (config.expected_self_id,)
        ).fetchone()
    finally:
        user_db.close()
    if row is None or str(row["corp_id"]) != config.expected_corp_id:
        raise WeComSourceError("configured self account does not belong to the allowed corporation")
    company_db = readonly_connect(Path(snapshot_dir) / "company.db")
    try:
        company = company_db.execute(
            "select name from external_company_table_v2 where corpany_id=?",
            (config.expected_corp_id,),
        ).fetchone()
        own = company_db.execute(
            "select 1 from self_corp_list_table where corpany_id=?",
            (config.expected_corp_id,),
        ).fetchone()
    finally:
        company_db.close()
    if not company or not own or company["name"] != config.expected_corp_name:
        raise WeComSourceError("corporation identity validation failed")


def _allowed_conversation(conversation: str, config: WeComConfig) -> bool:
    if not conversation.startswith("R:"):
        return False
    return not config.allowed_conversations or conversation in config.allowed_conversations


def extract_messages(
    snapshot_dir: str | Path,
    config: WeComConfig,
    since: int,
    until: int,
    *,
    allowed_folders: Sequence[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int], int, dict[str, str]]:
    validate_identity(snapshot_dir, config)
    session_db = readonly_connect(Path(snapshot_dir) / "session.db")
    try:
        rooms = {
            row["id"]: re.sub(r"\s+", " ", row["name"] or row["id"]).strip() or row["id"]
            for row in session_db.execute(
                "select id,name from conversation_table where id like 'R:%'"
            )
        }
    finally:
        session_db.close()
    if config.allowed_conversations:
        rooms = {key: value for key, value in rooms.items() if key in config.allowed_conversations}
    if allowed_folders is not None:
        allowed = set(allowed_folders)
        rooms = {key: value for key, value in rooms.items() if key in allowed}
    user_db = readonly_connect(Path(snapshot_dir) / "user.db")
    try:
        users = {row["id"]: row["name"] for row in user_db.execute("select id,name from user_table")}
    finally:
        user_db.close()
    message_db = readonly_connect(Path(snapshot_dir) / "message.db")
    messages: list[dict[str, Any]] = []
    stats: dict[str, int] = {}
    latest = 0
    try:
        found_latest = message_db.execute(
            "select coalesce(max(send_time),0) from message_table"
        ).fetchone()
        latest = int(found_latest[0] or 0)
        for table in TABLE_NAMES:
            exists = message_db.execute(
                "select 1 from sqlite_master where type='table' and name=?", (table,)
            ).fetchone()
            if not exists:
                continue
            rows = message_db.execute(
                f"SELECT message_id,server_id,sender_id,conversation_id,content_type,"
                f"send_time,content FROM {table} WHERE send_time>=? AND send_time<=? "
                f"ORDER BY send_time,message_id",
                (since, until),
            )
            for row in rows:
                conversation = row["conversation_id"]
                if not _allowed_conversation(conversation, config):
                    continue
                if conversation not in rooms:
                    continue
                text, status = decode_content(row["content"], row["content_type"])
                stats[status] = stats.get(status, 0) + 1
                identity = (
                    f"s{row['server_id']}" if row["server_id"]
                    else f"{table}:{row['message_id']}"
                )
                message: dict[str, Any] = {
                    "external_id": identity,
                    "folder": conversation,
                    "channel_label": rooms[conversation],
                    "sender": users.get(row["sender_id"], str(row["sender_id"])),
                    "message_id": row["message_id"],
                    "server_id": row["server_id"],
                    "sent_ts": int(row["send_time"]),
                    "sent_at": dt.datetime.fromtimestamp(
                        int(row["send_time"]), SHANGHAI
                    ).isoformat(timespec="seconds"),
                    "content_type": row["content_type"],
                    "decode_status": status,
                    "text": text,
                }
                # Keep raw bytes only transiently for the media-locator matching.
                if status == "unsupported" and isinstance(row["content"], (bytes, bytearray)) and row["content"]:
                    message["_raw_media"] = bytes(row["content"])
                messages.append(message)
    finally:
        message_db.close()
    return messages, stats, latest, rooms


# ---------------------------------------------------------------------------
# Source ingestion


def build_source_messages(
    messages: Iterable[dict[str, Any]],
    config: WeComConfig,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    stats = {"text": 0, "ocr": 0, "skipped_unsupported": 0, "skipped_decode_failed": 0,
             "skipped_empty": 0}
    for message in messages:
        status = message.get("decode_status")
        if status in ("text", "protobuf-text") and str(message.get("text") or "").strip():
            body = str(message["text"])
            ocr = False
        elif (message.get("poster_text") or "").strip():
            body = format_annotation(message)
            ocr = True
        else:
            if status == "unsupported":
                stats["skipped_unsupported"] += 1
            elif status == "decode-failed":
                stats["skipped_decode_failed"] += 1
            else:
                stats["skipped_empty"] += 1
            continue
        if not body.strip():
            stats["skipped_empty"] += 1
            continue
        coverage = (COVERAGE_OCR if ocr else COVERAGE_TEXT).format(hours=config.lookback_hours)
        rows.append({
            "source_type": "wecom",
            "account": WECOM_ACCOUNT,
            "folder": str(message["folder"]),
            "external_id": str(message["external_id"]),
            "channel_label": str(message["channel_label"]),
            "subject": "",
            "sent_at": message.get("sent_at"),
            "received_at": None,
            "body_text": body,
            "links": [],
            "coverage_note": coverage,
        })
        stats["ocr" if ocr else "text"] += 1
    return rows, stats


def ingest_source_rows(
    connection: sqlite3.Connection,
    rows: Sequence[dict[str, Any]],
    *,
    synced_at: str | None = None,
) -> int:
    time_value = synced_at or utc_now_iso()
    from .source_groups import register_group, group_allowed

    ingested = 0
    for row in rows:
        register_group(connection, row["source_type"], row["account"], row["folder"], row["channel_label"])
        if not group_allowed(connection, row["source_type"], row["account"], row["folder"]):
            continue
        ingested += 1
        upsert_source_message(connection, **row, synced_at=time_value)
    connection.commit()
    return ingested


def sync_local(
    config: WeComConfig,
    settings: Settings,
    *,
    extract: bool = False,
    extract_limit: int = 200,
    now: dt.datetime | None = None,
    snapshot_fn: Any = snapshot_account,
) -> dict[str, Any]:
    if settings.mode != "real":
        raise WeComSourceError("WeCom local adapter requires CAMPUS_RADAR_MODE=real")
    if not config.enabled:
        raise WeComSourceError("WeCom local adapter is disabled")
    if not config.account_dir.is_dir():
        raise WeComSourceError("configured account directory does not exist")
    current = now or dt.datetime.now(SHANGHAI)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SHANGHAI)
    since = int((current - dt.timedelta(hours=config.lookback_hours)).timestamp())
    until = int(current.timestamp())

    with tempfile.TemporaryDirectory(prefix="wecom-local-") as temp_dir:
        snapshots = snapshot_fn(config.account_dir, temp_dir)
        messages, decode_counts, latest, rooms = extract_messages(
            temp_dir, config, since, until
        )
        if config.poster_ocr_conversations:
            enrich_wecom_images(messages, config.account_dir, config.poster_ocr_conversations)
        rows, ingest_stats = build_source_messages(messages, config)
        connection = db_connect(settings.db_path)
        try:
            init_db(connection, settings.mode)
            ingested = ingest_source_rows(connection, rows)
            report: dict[str, Any] = {
                "source": "wecom-local",
                "lookback_hours": config.lookback_hours,
                "group_count": len(rooms),
                "messages_seen": len(messages),
                "messages_ingested": ingested,
                "decode_counts": decode_counts,
                "ingest_stats": ingest_stats,
                "latest_sent_ts": latest,
                "snapshot_integrity": {
                    name: value.get("integrity") for name, value in snapshots.items()
                },
            }
            if extract:
                from .sync import process_pending

                items_written, failed = process_pending(connection, limit=extract_limit)
                report["extraction"] = {"items_written": items_written, "failed_sources": failed}
            return report
        finally:
            connection.close()


# ---------------------------------------------------------------------------
# CLI


def read_source_rows(
    config: WeComConfig,
    *,
    allowed_folders: Sequence[str] | None = None,
    now: dt.datetime | None = None,
    snapshot_fn: Any = snapshot_account,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    """Read-only helper boundary: snapshot, extract selected groups, no DB writes."""
    if not config.enabled:
        raise WeComSourceError("WeCom local adapter is disabled")
    if not config.account_dir.is_dir():
        raise WeComSourceError("configured account directory does not exist")
    current = now or dt.datetime.now(SHANGHAI)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SHANGHAI)
    since = int((current - dt.timedelta(hours=config.lookback_hours)).timestamp())
    until = int(current.timestamp())
    with tempfile.TemporaryDirectory(prefix="wecom-helper-") as temp_dir:
        snapshots = snapshot_fn(config.account_dir, temp_dir)
        messages, decode_counts, latest, rooms = extract_messages(
            temp_dir, config, since, until, allowed_folders=allowed_folders
        )
        if config.poster_ocr_conversations:
            enrich_wecom_images(messages, config.account_dir, config.poster_ocr_conversations)
        rows, ingest_stats = build_source_messages(messages, config)
        report = {
            "source": "wecom-local",
            "lookback_hours": config.lookback_hours,
            "group_count": len(rooms),
            "messages_seen": len(messages),
            "decode_counts": decode_counts,
            "ingest_stats": ingest_stats,
            "latest_sent_ts": latest,
            "snapshot_integrity": {
                name: value.get("integrity") for name, value in snapshots.items()
            },
        }
        return rows, report, rooms


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.wecom_local")
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="read the authorized local WeCom account and ingest text")
    sync.add_argument("--config", required=True, type=Path, help="local wecom_config.json")
    sync.add_argument("--extract", action="store_true", help="run process_pending after ingest")
    sync.add_argument(
        "--extract-limit",
        type=int,
        default=100_000,
        help="max pending sources processed by --extract (default 100000; API default 200)",
    )
    args = parser.parse_args(argv)
    if args.command == "sync":
        try:
            config = load_config(args.config)
            settings = load_settings()
            report = sync_local(
                config, settings, extract=args.extract, extract_limit=args.extract_limit
            )
        except (WeComSourceError, SourceInputError, OSError, sqlite3.Error) as exc:
            print(f"[wecom-local ERROR] {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
