"""B2 local, read-only WeChat (个人微信) source adapter.

CLI-only adapter for the explicitly authorized personal WeChat account. It reads
the local client's SQLCipher databases through a temporary decrypted snapshot,
never modifies client files, and never persists keys or decrypted copies. The
server does not auto-scan the client; WeChat key discovery requires Weixin.exe
and an administrator PowerShell (DSH Python cannot read the process memory).

Scope confirmed by 覃: all of the authorized account's personal-WeChat group
conversations (`@chatroom`); private chats and other accounts are excluded.
Group text may enter DeepSeek extraction/assistant as separately approved; this
adapter itself never uploads content. Reference implementation reviewed in the
team's sanitized weixin-todo project; key scanning is a vendored, in-memory-only
part of that reference's wcdb_key_tool_local.py (upstream:
https://github.com/TANGandXUE/wcdb-key-tool). Node 22+ decodes zstd bodies.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import hashlib
import io
import json
import os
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
from .sources import WECHAT_ACCOUNT, SourceInputError
from .store import upsert_source_message
from .wecom_local import format_annotation, recognize_path_map

PAGE = 4096
KEY_SIZE = 32
SALT_SIZE = 16
IV_SIZE = 16
RESERVE_SIZE = 80
WAL_HEADER_SIZE = 32
WAL_FRAME_HEADER_SIZE = 24
WAL_VERSION = 3007000
SQLITE_HEADER = b"SQLite format 3\0"
ZSTD_BRIDGE = Path(__file__).with_name("wechat_zstd_bridge.mjs")
MAX_IMAGE_BYTES = 30 * 1024 * 1024
REQUIRED_DATABASES = (
    "message/message_0.db",
    "contact/contact.db",
    "session/session.db",
)
COVERAGE_BASE = (
    "微信个人号本地只读（本机数据库解密副本）；授权账号全部群聊（@chatroom），"
    "私聊/其他账号未读；回看 {hours} 小时；密钥仅内存使用、未持久化，"
    "解密副本临时隔离；未使用官方 API。"
)


class WeChatSourceError(RuntimeError):
    """The local WeChat account cannot be read/validated safely."""


@dataclass(frozen=True)
class WeChatConfig:
    wechat_dir: Path
    self_wxid: str
    lookback_hours: int = 72
    poster_ocr_conversations: tuple[str, ...] = ("*",)
    node: str = "node"
    enabled: bool = True


def _config_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceInputError(f"{name} must be a nonempty string")
    return re.sub(r"[\r\n]+", " ", value).strip()


def _poster_conversations(value: Any) -> tuple[str, ...]:
    if value is None:
        return ("*",)
    if not isinstance(value, list):
        raise SourceInputError("poster_ocr_conversations must be a list")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SourceInputError("poster_ocr_conversations contains an empty value")
        item = item.strip()
        if item != "*" and not item.endswith("@chatroom"):
            raise SourceInputError("poster_ocr_conversations only allows '*' or @chatroom groups")
        if item not in result:
            result.append(item)
    return tuple(result)


def config_from_dict(payload: Any) -> WeChatConfig:
    if not isinstance(payload, dict):
        raise SourceInputError("WeChat config must be a JSON object")
    if payload.get("enabled") is not True:
        raise SourceInputError("WeChat config is disabled (enabled must be true)")
    try:
        lookback = int(payload.get("lookback_hours", 72))
    except (TypeError, ValueError):
        raise SourceInputError("lookback_hours must be an integer") from None
    if not 1 <= lookback <= 720:
        raise SourceInputError("lookback_hours must be between 1 and 720")
    raw_dir = payload.get("wechat_dir")
    if not isinstance(raw_dir, str) or not raw_dir.strip():
        raise SourceInputError("wechat_dir must be a nonempty local path")
    return WeChatConfig(
        wechat_dir=Path(raw_dir).expanduser(),
        self_wxid=_config_text(payload.get("self_wxid"), "self_wxid"),
        lookback_hours=lookback,
        poster_ocr_conversations=_poster_conversations(payload.get("poster_ocr_conversations")),
        node=_config_text(payload.get("node", "node"), "node"),
    )


def load_config(path: str | Path) -> WeChatConfig:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError:
        raise WeChatSourceError("WeChat config could not be read") from None
    except json.JSONDecodeError:
        raise WeChatSourceError("WeChat config is not valid JSON") from None
    return config_from_dict(payload)


# ---------------------------------------------------------------------------
# SQLCipher4 page decryption / read-only snapshot


def verify_enc_key(enc_key: bytes, page1: bytes) -> bool:
    if len(enc_key) != KEY_SIZE or len(page1) != PAGE:
        return False
    salt = page1[:SALT_SIZE]
    mac_salt = bytes(byte ^ 0x3A for byte in salt)
    mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=KEY_SIZE)
    import hmac

    digest = hmac.new(
        mac_key, page1[SALT_SIZE:PAGE - RESERVE_SIZE + IV_SIZE] + struct.pack("<I", 1),
        hashlib.sha512,
    ).digest()
    return hmac.compare_digest(digest, page1[PAGE - 64:PAGE])


def _aes_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def decrypt_page(enc_key: bytes, page_data: bytes, page_number: int) -> bytes:
    if len(page_data) != PAGE:
        raise WeChatSourceError("unaligned encrypted database page")
    iv = page_data[PAGE - RESERVE_SIZE:PAGE - RESERVE_SIZE + IV_SIZE]
    if page_number == 1:
        plain = _aes_decrypt(enc_key, iv, page_data[SALT_SIZE:PAGE - RESERVE_SIZE])
        return SQLITE_HEADER + plain + b"\0" * RESERVE_SIZE
    plain = _aes_decrypt(enc_key, iv, page_data[:PAGE - RESERVE_SIZE])
    return plain + b"\0" * RESERVE_SIZE


def _read_first_page(path: Path) -> bytes:
    with path.open("rb") as handle:
        page = handle.read(PAGE)
    if len(page) != PAGE:
        raise WeChatSourceError("database page is incomplete")
    return page


def _readonly_connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    connection.row_factory = sqlite3.Row
    return connection


def _wal_checksum(
    data: bytes, state: tuple[int, int] = (0, 0), endian: str = "<"
) -> tuple[int, int]:
    if len(data) % 8:
        raise WeChatSourceError("WAL checksum block alignment")
    first, second = state
    for x, y in struct.iter_unpack(endian + "II", data):
        first = (first + x + second) & 0xFFFFFFFF
        second = (second + y + first) & 0xFFFFFFFF
    return first, second


def wal_frames(wal: bytes) -> tuple[list[tuple[int, bytes]], int]:
    """Return committed SQLCipher4 WAL frames and the committed database size."""
    if not wal:
        return [], 0
    if len(wal) < WAL_HEADER_SIZE:
        raise WeChatSourceError("incomplete WAL header")
    magic, version, page_size = struct.unpack(">III", wal[:12])
    if magic not in (0x377F0682, 0x377F0683) or version != WAL_VERSION or page_size != PAGE:
        raise WeChatSourceError("unsupported WAL format")
    endian = "<" if magic == 0x377F0682 else ">"
    checksum = _wal_checksum(wal[:24], endian=endian)
    if checksum != struct.unpack(">II", wal[24:32]):
        raise WeChatSourceError("invalid WAL header checksum")
    frames: list[tuple[int, bytes]] = []
    last_commit = 0
    database_size = 0
    stride = WAL_FRAME_HEADER_SIZE + PAGE
    for offset in range(
        WAL_HEADER_SIZE, len(wal) - stride + 1, stride
    ):
        header = wal[offset:offset + WAL_FRAME_HEADER_SIZE]
        page = wal[offset + WAL_FRAME_HEADER_SIZE:offset + stride]
        if header[8:16] != wal[16:24]:
            break  # stale preallocated frames after a WAL reset
        expected = _wal_checksum(header[:8] + page, checksum, endian)
        if expected != struct.unpack(">II", header[16:24]):
            raise WeChatSourceError("WAL frame checksum mismatch")
        checksum = expected
        page_number, commit = struct.unpack(">II", header[:8])
        if not page_number:
            raise WeChatSourceError("invalid WAL page number")
        frames.append((page_number, page))
        if commit:
            last_commit = len(frames)
            database_size = commit
    return frames[:last_commit], database_size


def stable_encrypted_snapshot(source: Path) -> tuple[bytes, bytes]:
    wal = source.with_name(source.name + "-wal")
    for _ in range(3):
        base = source.read_bytes()
        wal_bytes = wal.read_bytes() if wal.exists() else b""
        base_again = source.read_bytes()
        wal_again = wal.read_bytes() if wal.exists() else b""
        if base == base_again and wal_bytes == wal_again:
            return base, wal_bytes
        time.sleep(0.2)
    raise WeChatSourceError("database/WAL changed while copying; retry when the client is quieter")


def decrypt_database(source: Path, output: Path, enc_key: bytes) -> dict[str, Any]:
    base, wal = stable_encrypted_snapshot(source)
    if len(base) < PAGE:
        raise WeChatSourceError("database page is incomplete")
    first = base[:PAGE]
    if not verify_enc_key(enc_key, first):
        raise WeChatSourceError("configured database does not match the verified key")
    if len(base) % PAGE:
        raise WeChatSourceError("unaligned encrypted database file")
    frames, database_size = wal_frames(wal)
    data = bytearray()
    for offset in range(0, len(base), PAGE):
        data.extend(decrypt_page(enc_key, base[offset:offset + PAGE], offset // PAGE + 1))
    for page_number, page in frames:
        end = page_number * PAGE
        if end > len(data):
            data.extend(b"\0" * (end - len(data)))
        data[(page_number - 1) * PAGE:end] = decrypt_page(enc_key, page, page_number)
    if database_size:
        data = data[:database_size * PAGE]
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output.with_suffix(".tmp.db")
    try:
        temp_path.write_bytes(bytes(data))
        connection = _readonly_connect(temp_path)
        try:
            integrity = [row[0] for row in connection.execute("PRAGMA integrity_check")]
            if integrity != ["ok"]:
                raise WeChatSourceError("decrypted snapshot failed SQLite integrity check")
        finally:
            connection.close()
        temp_path.replace(output)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return {
        "integrity": "ok",
        "pages": len(data) // PAGE,
        "size": len(data),
        "wal_bytes": len(wal),
        "wal_frames": len(frames),
    }


def _normalize_key_map(keys: dict[str, Any]) -> dict[str, bytes]:
    normalized: dict[str, bytes] = {}
    for salt, key in keys.items():
        salt_text = salt.hex() if isinstance(salt, (bytes, bytearray)) else str(salt)
        if isinstance(key, (bytes, bytearray)):
            key_bytes = bytes(key)
        elif isinstance(key, str):
            try:
                key_bytes = bytes.fromhex(key)
            except ValueError:
                raise WeChatSourceError("invalid WeChat key material") from None
        else:
            raise WeChatSourceError("invalid WeChat key material")
        if len(key_bytes) != KEY_SIZE:
            raise WeChatSourceError("invalid WeChat key length")
        normalized[salt_text.lower()] = key_bytes
    return normalized


def find_wechat_keys(db_dir: str | Path) -> dict[str, bytes]:
    """Find verified keys in Weixin.exe memory (admin PowerShell only).

    The vendored scanner is adapted from the team-reviewed reference and is
    patched so it never calls its normal key-file save path. No key material is
    returned to logs or written to disk.
    """
    if sys.platform != "win32":
        raise WeChatSourceError("WeChat key discovery is only available on Windows")
    try:
        from . import wechat_keytool
    except Exception as exc:
        raise WeChatSourceError("WeChat reference key scanner is unavailable") from exc
    # The reference scanner calls _save_results; replace it with a no-op so no
    # all_keys.json is ever written. The scanner still returns its in-memory map.
    wechat_keytool._save_results = lambda *args, **kwargs: None
    try:
        key_map = wechat_keytool._scan_memory_raw_key(str(db_dir), "")
    except Exception as exc:
        raise WeChatSourceError(
            "WeChat key discovery failed; open the authorized account and run from an "
            f"administrator PowerShell ({type(exc).__name__})"
        ) from None
    return _normalize_key_map(key_map)


def snapshot_account(
    wechat_dir: str | Path,
    output_dir: str | Path,
    keys: dict[str, Any] | None = None,
) -> dict[str, Any]:
    db_dir = Path(wechat_dir)
    if not db_dir.is_dir():
        raise WeChatSourceError("configured WeChat database directory does not exist")
    for relative in REQUIRED_DATABASES:
        if not (db_dir / relative).is_file():
            raise WeChatSourceError(f"required WeChat database is missing: {relative}")
    key_map = _normalize_key_map(keys) if keys is not None else find_wechat_keys(db_dir)
    reports: dict[str, Any] = {}
    for relative in REQUIRED_DATABASES:
        source = db_dir / relative
        salt = _read_first_page(source)[:SALT_SIZE].hex()
        key = key_map.get(salt)
        if key is None:
            raise WeChatSourceError("no verified key for a required WeChat database")
        reports[relative] = decrypt_database(source, Path(output_dir) / relative, key)
    return reports


# ---------------------------------------------------------------------------
# Messages, contacts and zstd


def _decode_blobs(values: Sequence[Any], node: str = "node") -> list[str]:
    """Decode UTF-8 bodies and zstd bodies through the local Node bridge."""
    needs: list[str] = []
    indexes: list[int] = []
    output: list[str] = []
    for index, value in enumerate(values):
        if value is None:
            output.append("")
        elif isinstance(value, (bytes, bytearray)):
            data = bytes(value)
            if len(data) > 4 and data[:4] == b"\x28\xb5\x2f\xfd":
                needs.append(base64.b64encode(data).decode("ascii"))
                indexes.append(index)
                output.append("")
            else:
                try:
                    output.append(data.decode("utf-8"))
                except UnicodeDecodeError:
                    output.append("")
        else:
            output.append(str(value))
    if needs:
        if not ZSTD_BRIDGE.is_file():
            raise WeChatSourceError("WeChat zstd bridge is missing")
        with tempfile.TemporaryDirectory(prefix="wechat-zstd-") as temp_dir:
            input_path = Path(temp_dir) / "input.json"
            output_path = Path(temp_dir) / "output.json"
            input_path.write_text(json.dumps(needs), encoding="utf-8")
            try:
                subprocess.run(
                    [node, str(ZSTD_BRIDGE), str(input_path), str(output_path)],
                    check=True, capture_output=True, text=True, timeout=60,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise WeChatSourceError(
                    f"WeChat zstd bridge failed ({type(exc).__name__})"
                ) from None
            decoded = json.loads(output_path.read_text(encoding="utf-8"))
            for index, value in zip(indexes, decoded):
                output[index] = value or ""
    return output


def _clean_group_prefix(text: str, sender_id: str) -> str:
    if text and sender_id:
        match = re.match(r"^(" + re.escape(sender_id) + r"|[A-Za-z0-9_\-@.]+):\n", text)
        if match:
            return text[match.end():]
    return text


APP_SUBTYPES = {
    5: "链接", 6: "文件", 19: "合并转发", 33: "小程序", 36: "小程序", 51: "视频号",
    53: "接龙", 57: "引用", 62: "拍一拍", 63: "视频号", 74: "直播", 87: "群公告",
}
TYPE_NAMES = {
    1: "文本", 3: "图片", 34: "语音", 37: "好友申请", 42: "名片", 43: "视频",
    47: "表情", 48: "位置", 49: "应用", 50: "通话", 51: "来电",
    10000: "系统", 10002: "系统", 10003: "系统",
}


def _base_type(local_type: Any) -> tuple[int, int]:
    value = int(local_type or 0)
    return value & 0xFFFFFFFF, value >> 32


def _xml_field(text: str, tag: str) -> str:
    match = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.S)
    return match.group(1).strip() if match else ""


def _parse_app(text: str, subtype: int) -> str:
    title = _xml_field(text, "title")
    description = _xml_field(text, "des")
    url = _xml_field(text, "url")
    label = APP_SUBTYPES.get(subtype, "应用消息")
    if subtype == 6:
        size = ""
        match = re.search(r"<totallen>(\d+)</totallen>", text)
        if match:
            size = f" ({int(match.group(1)) / 1024:.0f}KB)"
        return f"[文件] {title}{size}"
    if subtype == 53:
        return f"[接龙] {title[:300]}"
    if subtype == 57:
        return f"[引用] {title[:200]}" + (f" / {description[:100]}" if description else "")
    if subtype == 19:
        return f"[聊天记录] {title}"
    if subtype in (5, 33, 36, 63, 74):
        return f"[{label}] {title}" + (f" {url}" if url else "")
    if subtype == 62:
        return f"[拍一拍] {title}"
    parts = [part for part in (title, description) if part]
    return f"[{label}] " + (" | ".join(parts)[:300] if parts else text[:120])


def wechat_image_candidates(account_dir: Path, username: str, timestamp: int, xml: str) -> list[Path]:
    if not xml:
        return []
    refs: list[str] = []
    for tag in ("md5", "hdmd5"):
        refs.extend(re.findall(rf"<{tag}>([0-9a-f]{{32}})</{tag}>", xml, re.I))
    for attr in ("md5", "hdmd5"):
        refs.extend(
            re.findall(rf"\b{attr}\s*=\s*['\"]([0-9a-f]{{32}})['\"]", xml, re.I)
        )
    refs = list(dict.fromkeys(ref.lower() for ref in refs))
    if not refs:
        return []
    month = dt.datetime.fromtimestamp(int(timestamp), SHANGHAI).strftime("%Y-%m")
    folder = Path(account_dir) / "msg" / "attach" / hashlib.md5(
        username.encode("utf-8")
    ).hexdigest() / month / "Img"
    paths: list[Path] = []
    for ref in refs:
        for suffix in (".dat", "_t.dat", "_thumb.dat"):
            path = folder / (ref + suffix)
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_IMAGE_BYTES:
                paths.append(path)
    paths = list(dict.fromkeys(paths))
    paths.sort(
        key=lambda item: (
            item.name.endswith("_t.dat") or item.name.endswith("_thumb.dat"),
            -item.stat().st_size,
        )
    )
    return paths


def enrich_wechat_images(
    messages: list[dict[str, Any]], account_dir: Path,
    allowed_conversations: Sequence[str] = ("*",),
) -> None:
    allowed = set(allowed_conversations)
    if not allowed:
        return
    paths: dict[str, str] = {}
    for message in messages:
        if message.get("type") != 3:
            continue
        conversation = str(message.get("folder") or "")
        if "*" not in allowed and conversation not in allowed:
            continue
        key = f"wechat:{message.get('folder')}:{message.get('external_id')}"
        candidates = wechat_image_candidates(
            account_dir, str(message.get("folder")), int(message.get("sent_ts") or 0),
            str(message.get("media_xml") or ""),
        )
        if candidates:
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


def _group_display(contact: sqlite3.Row | None, fallback: str) -> str:
    if contact is None:
        return fallback
    for field in ("remark", "nick_name", "alias"):
        value = contact[field] if field in contact.keys() else None
        if value:
            return str(value)
    return fallback


def extract_messages(
    snapshot_dir: str | Path,
    config: WeChatConfig,
    since: int,
    until: int,
    *,
    allowed_folders: Sequence[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int], int, int]:
    contact_db = _readonly_connect(Path(snapshot_dir) / "contact/contact.db")
    contacts: dict[str, sqlite3.Row] = {}
    try:
        for row in contact_db.execute("select * from contact"):
            username = row["username"] if "username" in row.keys() else None
            if username:
                contacts[str(username)] = row
    finally:
        contact_db.close()
    session_db = _readonly_connect(Path(snapshot_dir) / "session/session.db")
    try:
        usernames = [
            str(row[0]) for row in session_db.execute("select username from SessionTable")
            if str(row[0]).endswith("@chatroom")
        ]
        if allowed_folders is not None:
            allowed = set(allowed_folders)
            usernames = [username for username in usernames if username in allowed]
    finally:
        session_db.close()
    message_db = _readonly_connect(Path(snapshot_dir) / "message/message_0.db")
    id_to_name: dict[int, str] = {}
    try:
        if message_db.execute(
            "select 1 from sqlite_master where type='table' and name='Name2Id'"
        ).fetchone():
            for row in message_db.execute("select rowid,user_name from Name2Id"):
                id_to_name[int(row[0])] = str(row[1])
    finally:
        pass
    messages: list[dict[str, Any]] = []
    stats: dict[str, int] = {}
    try:
        for username in sorted(set(usernames)):
            table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
            exists = message_db.execute(
                "select 1 from sqlite_master where type='table' and name=?", (table,)
            ).fetchone()
            if not exists:
                continue
            rows = message_db.execute(
                f'SELECT local_id,local_type,create_time,real_sender_id,message_content '
                f'FROM "{table}" WHERE create_time>=? AND create_time<=? ORDER BY sort_seq',
                (since, until),
            ).fetchall()
            bodies = _decode_blobs([row["message_content"] for row in rows], config.node)
            label = _group_display(contacts.get(username), username)
            for row, text in zip(rows, bodies):
                base, subtype = _base_type(row["local_type"])
                sender_id = id_to_name.get(int(row["real_sender_id"] or 0), "")
                sender = config.self_wxid if sender_id == config.self_wxid else (
                    _group_display(contacts.get(sender_id), sender_id) if sender_id else ""
                )
                if base == 1:
                    body = _clean_group_prefix(text, sender_id)
                    kind = "text"
                    status = "text" if body.strip() else "empty-text"
                elif base == 3:
                    body = "[微信图片消息]"
                    kind = "image"
                    status = "image"
                elif base == 49:
                    body = _parse_app(text, subtype)
                    kind = "app"
                    status = "app"
                elif base in (10000, 10002, 10003):
                    body = "[系统] " + (_xml_field(text, "content") or text[:150])
                    kind = "system"
                    status = "system"
                else:
                    body = f"[{TYPE_NAMES.get(base, f'type{base}')}消息，未解析]"
                    kind = "media"
                    status = "unsupported"
                stats[status] = stats.get(status, 0) + 1
                messages.append({
                    "external_id": f"{username}:{row['local_id']}",
                    "folder": username,
                    "channel_label": label,
                    "sender": sender,
                    "sent_ts": int(row["create_time"]),
                    "sent_at": dt.datetime.fromtimestamp(
                        int(row["create_time"]), SHANGHAI
                    ).isoformat(timespec="seconds"),
                    "type": base,
                    "subtype": subtype,
                    "kind": kind,
                    "body_text": body,
                    "media_xml": text if base == 3 else "",
                    "decode_status": status,
                })
    finally:
        message_db.close()
    return messages, stats, len(set(usernames)), len(messages)


# ---------------------------------------------------------------------------
# Source ingestion


def _message_coverage(message: dict[str, Any], config: WeChatConfig) -> str:
    base = COVERAGE_BASE.format(hours=config.lookback_hours)
    if message.get("kind") == "image":
        if str(message.get("poster_text") or "").strip():
            return base + " 图片正文为本机 OCR 识别（本机识别，需人工核对），未联网取图。"
        return base + " 图片本机缓存未命中或 OCR 未识别，正文仅为占位，不代表图片内容。"
    if message.get("kind") in ("media", "app"):
        return base + " 媒体/应用消息未完整解析，正文仅为占位或本机描述，需人工核对。"
    if message.get("kind") == "system":
        return base + " 系统消息；媒体/应用消息未完整解析。"
    return base + " 文本消息；图片/语音/文件/卡片等媒体未完整解析。"


def build_source_messages(
    messages: Iterable[dict[str, Any]],
    config: WeChatConfig,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    stats = {"text": 0, "ocr": 0, "placeholder": 0, "skipped_empty": 0}
    for message in messages:
        body = str(message.get("body_text") or "")
        if message.get("type") == 3 and str(message.get("poster_text") or "").strip():
            body = format_annotation(message)
        if not body.strip():
            stats["skipped_empty"] += 1
            continue
        kind = message.get("kind")
        if kind == "image" and str(message.get("poster_text") or "").strip():
            stats["ocr"] += 1
        elif kind == "text":
            stats["text"] += 1
        else:
            stats["placeholder"] += 1
        rows.append({
            "source_type": "wechat",
            "account": WECHAT_ACCOUNT,
            "folder": str(message["folder"]),
            "external_id": str(message["external_id"]),
            "channel_label": str(message["channel_label"]),
            "subject": "",
            "sent_at": message.get("sent_at"),
            "received_at": None,
            "body_text": body,
            "links": [],
            "coverage_note": _message_coverage(message, config),
        })
    return rows, stats


def ingest_source_rows(
    connection: sqlite3.Connection,
    rows: Sequence[dict[str, Any]],
    *,
    synced_at: str | None = None,
) -> int:
    timestamp = synced_at or utc_now_iso()
    from .source_groups import register_group, group_allowed

    ingested = 0
    for row in rows:
        register_group(connection, row["source_type"], row["account"], row["folder"], row["channel_label"])
        if not group_allowed(connection, row["source_type"], row["account"], row["folder"]):
            continue
        ingested += 1
        upsert_source_message(connection, **row, synced_at=timestamp)
    connection.commit()
    return ingested


def sync_local(
    config: WeChatConfig,
    settings: Settings,
    *,
    keys: dict[str, Any] | None = None,
    extract: bool = False,
    extract_limit: int = 200,
    now: Any = None,
) -> dict[str, Any]:
    if settings.mode != "real":
        raise WeChatSourceError("WeChat local adapter requires CAMPUS_RADAR_MODE=real")
    if not config.enabled:
        raise WeChatSourceError("WeChat local adapter is disabled")
    if not config.wechat_dir.is_dir():
        raise WeChatSourceError("configured WeChat database directory does not exist")
    if config.self_wxid not in config.wechat_dir.parent.name:
        raise WeChatSourceError("WeChat account directory/self_wxid mismatch")
    current = now or dt.datetime.now(SHANGHAI)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SHANGHAI)
    since = int((current - dt.timedelta(hours=config.lookback_hours)).timestamp())
    until = int(current.timestamp())
    with tempfile.TemporaryDirectory(prefix="wechat-local-") as temp_dir:
        snapshots = snapshot_account(config.wechat_dir, temp_dir, keys=keys)
        messages, decode_counts, group_count, seen = extract_messages(
            temp_dir, config, since, until
        )
        if config.poster_ocr_conversations:
            enrich_wechat_images(
                messages, config.wechat_dir.parent, config.poster_ocr_conversations
            )
        rows, ingest_stats = build_source_messages(messages, config)
        connection = db_connect(settings.db_path)
        try:
            init_db(connection, settings.mode)
            ingested = ingest_source_rows(connection, rows)
            report: dict[str, Any] = {
                "source": "wechat-local",
                "lookback_hours": config.lookback_hours,
                "group_count": group_count,
                "messages_seen": seen,
                "messages_ingested": ingested,
                "decode_counts": decode_counts,
                "ingest_stats": ingest_stats,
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
    config: WeChatConfig,
    *,
    allowed_folders: Sequence[str] | None = None,
    keys: dict[str, Any] | None = None,
    now: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    """Read-only helper boundary: snapshot, extract selected groups, no DB writes."""
    if not config.enabled:
        raise WeChatSourceError("WeChat local adapter is disabled")
    if not config.wechat_dir.is_dir():
        raise WeChatSourceError("configured WeChat database directory does not exist")
    if config.self_wxid not in config.wechat_dir.parent.name:
        raise WeChatSourceError("WeChat account directory/self_wxid mismatch")
    current = now or dt.datetime.now(SHANGHAI)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SHANGHAI)
    since = int((current - dt.timedelta(hours=config.lookback_hours)).timestamp())
    until = int(current.timestamp())
    with tempfile.TemporaryDirectory(prefix="wechat-helper-") as temp_dir:
        snapshots = snapshot_account(config.wechat_dir, temp_dir, keys=keys)
        messages, decode_counts, group_count, seen = extract_messages(
            temp_dir, config, since, until, allowed_folders=allowed_folders
        )
        if config.poster_ocr_conversations:
            enrich_wechat_images(
                messages, config.wechat_dir.parent, config.poster_ocr_conversations
            )
        rows, ingest_stats = build_source_messages(messages, config)
        rooms = {row["folder"]: row["channel_label"] for row in rows}
        report = {
            "source": "wechat-local",
            "lookback_hours": config.lookback_hours,
            "group_count": group_count,
            "messages_seen": seen,
            "decode_counts": decode_counts,
            "ingest_stats": ingest_stats,
            "snapshot_integrity": {
                name: value.get("integrity") for name, value in snapshots.items()
            },
        }
        return rows, report, rooms


def _v2_error(code: str, message: str) -> int:
    print(json.dumps({"error": {"code": code, "message": message}}, ensure_ascii=False), file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.wechat_local")
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="read all authorized WeChat group conversations")
    sync.add_argument("--config", required=True, type=Path, help="local wechat_config.json")
    sync.add_argument("--extract", action="store_true", help="run process_pending after ingest")
    sync.add_argument(
        "--extract-limit",
        type=int,
        default=100_000,
        help="max pending sources processed by --extract (default 100000; API default 200)",
    )
    v2_accept = commands.add_parser(
        "v2-accept", help="deidentified acceptance over a private V2 manifest/cache"
    )
    v2_accept.add_argument("--manifest", required=True, type=Path)
    v2_accept.add_argument("--cache-root", required=True, type=Path)
    v2_accept.add_argument("--out", required=True, type=Path)
    v2_accept.add_argument("--scan-image-key", action="store_true")
    v2_accept.add_argument("--xor-key", type=lambda value: int(value, 0), default=None)
    v2_accept.add_argument("--wxid", default=None)
    v2_accept.add_argument("--stat-root", type=Path, default=None)
    v2_accept.add_argument("--authorized-pid", type=int, default=None)
    v2_key = commands.add_parser(
        "v2-key-scan", help="scan running Weixin.exe memory for a V2 image key (never prints it)"
    )
    v2_key.add_argument("--sample", required=True, type=Path)
    v2_key.add_argument("--wxid", default=None)
    v2_key.add_argument("--stat-root", type=Path, default=None)
    v2_key.add_argument("--authorized-pid", type=int, default=None)
    args = parser.parse_args(argv)
    if args.command == "sync":
        try:
            config = load_config(args.config)
            settings = load_settings()
            report = sync_local(
                config, settings, extract=args.extract, extract_limit=args.extract_limit
            )
        except (WeChatSourceError, SourceInputError, OSError, sqlite3.Error) as exc:
            print(f"[wechat-local ERROR] {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    if args.command == "v2-accept":
        from .wechat_v2 import accept_manifest

        try:
            report = accept_manifest(
                args.manifest, args.cache_root, out_path=args.out,
                scan_image_key_flag=args.scan_image_key, xor_key=args.xor_key,
                wxid=args.wxid, stat_root=args.stat_root,
                authorized_pid=args.authorized_pid,
            )
        except PermissionError:
            return _v2_error("V2_ACCESS_DENIED", "manifest, cache root or output is not accessible")
        except FileNotFoundError:
            return _v2_error("V2_NOT_FOUND", "manifest, cache root or output is missing")
        except (ValueError, csv.Error, UnicodeError):
            return _v2_error("V2_MANIFEST_INVALID", "manifest is empty, malformed or has invalid rows")
        except OSError:
            return _v2_error("V2_IO_ERROR", "manifest, cache root or output could not be read or written")
        summary = {
            "source": report["source"], "total": report["total"],
            "withdrawn": report["withdrawn"], "key_scan": report["key_scan"],
            "results": report["results"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    if args.command == "v2-key-scan":
        from .wechat_v2 import key_scan_report

        try:
            report = key_scan_report(
                args.sample, wxid=args.wxid, stat_root=args.stat_root,
                authorized_pid=args.authorized_pid,
            )
        except PermissionError:
            return _v2_error("V2_SAMPLE_ACCESS_DENIED", "sample is not accessible")
        except FileNotFoundError:
            return _v2_error("V2_SAMPLE_MISSING", "sample is missing")
        except (ValueError, UnicodeError):
            return _v2_error("V2_SAMPLE_INVALID", "sample is not a valid V2 file")
        except OSError:
            return _v2_error("V2_SAMPLE_IO_ERROR", "sample could not be read")
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
