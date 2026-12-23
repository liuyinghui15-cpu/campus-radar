"""WeChat 4.1 V2 ``.dat`` image acceptance and in-memory image-key scanning.

This module is deliberately separate from the database key tool.  It never
prints, logs or persists the V2 image AES key; the only public key-related
output is a short fingerprint.  Real samples, keys and decoded images stay on
the authorized local machine.  The manifest/result contract is documented in
``docs/BAYMUSE_AUTO_SYNC_V2_CONTRACT.md`` section 6/7.
"""

from __future__ import annotations

import csv
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from .wecom_local import recognize_path_map

V2_MAGIC = b"\x07\x08V2\x08\x07"
V2_RAW_MARKER = bytes.fromhex("706ddd0e80f848a3d770f6b36f5547ab")
PNG_IEND = b"\x00\x00\x00\x00IEND\xaeB`\x82"
WXGF_VPS = b"\x00\x00\x00\x01\x40\x01"
DEFAULT_XOR_KEY = 0x2A
MAX_IMAGE_BYTES = 30 * 1024 * 1024
IMAGE_MAGICS = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF8", "gif"),
    (b"RIFF", "webp"),
    (b"wxgf", "wxgf"),
    (b"wxam", "wxgf"),
)
KEY32_RE = re.compile(rb"(?<![A-Za-z0-9])[A-Za-z0-9]{32}(?![A-Za-z0-9])")
KEY16_RE = re.compile(rb"(?<![A-Za-z0-9])[A-Za-z0-9]{16}(?![A-Za-z0-9])")


def _flag(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in ("yes", "true", "1", "y")


def _image_readable(data: bytes) -> bool:
    """Verify the decoded bytes are a readable image, not only a magic prefix."""
    try:
        from PIL import Image
    except ImportError:
        return True
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
        return True
    except Exception:
        return False


def _ffmpeg_executable() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def _run_ffmpeg(executable: str, stream: bytes) -> bytes | None:
    try:
        process = subprocess.run(
            [
                executable, "-v", "error", "-f", "hevc", "-i", "pipe:0",
                "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            input=stream, capture_output=True, timeout=30, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if process.returncode != 0 or not process.stdout:
        return None
    return process.stdout


def _decode_wxgf_bytes(
    image: bytes,
    *,
    ffmpeg: str | None = None,
    runner=None,
) -> dict[str, Any]:
    start = image.rfind(WXGF_VPS)
    if start < 0:
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    executable = ffmpeg if ffmpeg is not None else _ffmpeg_executable()
    if not executable:
        return {
            "decode_status": "unsupported_format", "image": None, "image_kind": "wxgf",
            "error_code": "HEVC_DECODER_UNAVAILABLE",
        }
    decode = runner or _run_ffmpeg
    try:
        decoded = decode(executable, image[start:])
    except Exception:
        return {"decode_status": "io_error", "image": None, "image_kind": None}
    if not decoded:
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    kind = _image_kind(decoded)
    if kind not in ("jpg", "png") or not _image_readable(decoded):
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    return {"decode_status": "decoded", "image": decoded, "image_kind": kind}


def _image_kind(data: bytes) -> str | None:
    for magic, kind in IMAGE_MAGICS:
        if data.startswith(magic):
            if kind == "webp" and len(data) < 12:
                continue
            if kind == "webp" and data[8:12] != b"WEBP":
                continue
            return kind
    return None


def _xor_key_candidates(data: bytes, window: int = 256) -> list[int]:
    keys: list[int] = []
    start = max(0, len(data) - window)
    for index in range(start, len(data) - 1):
        key = data[index] ^ 0xFF
        if (data[index + 1] ^ key) == 0xD9 and key not in keys:
            keys.append(key)
    for index in range(start, len(data) - len(PNG_IEND) + 1):
        candidate = data[index] ^ PNG_IEND[0]
        if candidate in keys:
            continue
        if all((data[index + offset] ^ candidate) == value
               for offset, value in enumerate(PNG_IEND)):
            keys.append(candidate)
    return keys


def _derive_xor_key(data: bytes, default: int | None = None) -> int | None:
    candidates = _xor_key_candidates(data)
    if candidates:
        return candidates[0]
    return default


def decode_v2_bytes(data: bytes, image_key: bytes | str, *, xor_key: int | None = None) -> dict[str, Any]:
    """Decode V2 bytes in memory. Never writes the decoded image."""
    if isinstance(image_key, str):
        image_key = image_key.encode("ascii")[:16]
    if len(image_key) < 16:
        return {"decode_status": "key_unavailable", "image": None, "image_kind": None}
    if len(data) > MAX_IMAGE_BYTES:
        return {"decode_status": "size_limit", "image": None, "image_kind": None}
    if len(data) < 15:
        return {"decode_status": "truncated", "image": None, "image_kind": None}
    if data[:6] != V2_MAGIC:
        return {"decode_status": "unsupported_version", "image": None, "image_kind": None}
    aes_size, xor_size = struct.unpack_from("<II", data, 6)
    aligned_aes_size = ((aes_size + 15) // 16) * 16
    if aes_size <= 0 or aligned_aes_size <= 0:
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    offset = 15
    if offset + aligned_aes_size > len(data):
        return {"decode_status": "truncated", "image": None, "image_kind": None}
    raw_end = len(data) - xor_size
    if xor_size < 0 or raw_end < offset + aligned_aes_size:
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        decryptor = Cipher(algorithms.AES(image_key[:16]), modes.ECB()).decryptor()
        # Real 4.2.1.11 V2 samples have no PKCS7 padding in the AES segment.
        aes_plain = decryptor.update(data[offset:offset + aligned_aes_size]) + decryptor.finalize()
    except Exception:
        return {"decode_status": "corrupt", "image": None, "image_kind": None}
    raw = data[offset + aligned_aes_size:raw_end]
    if raw == V2_RAW_MARKER:
        raw = b""
    is_wxgf = _image_kind(aes_plain) == "wxgf"
    candidates = [xor_key & 0xFF] if xor_key is not None else _xor_key_candidates(data)
    if is_wxgf and xor_key is None:
        candidates = [DEFAULT_XOR_KEY] + [key for key in candidates if key != DEFAULT_XOR_KEY]
    if not candidates:
        return {"decode_status": "corrupt", "image": None, "image_kind": None,
                "error_code": "XOR_KEY_UNAVAILABLE"}
    wxgf_result = None
    for used_xor in candidates:
        xor = bytes(value ^ used_xor for value in data[raw_end:])
        image = aes_plain + raw + xor
        kind = _image_kind(image)
        if kind == "wxgf":
            decoded = _decode_wxgf_bytes(image)
            if decoded["decode_status"] == "decoded":
                return decoded
            if decoded["decode_status"] == "unsupported_format":
                return decoded
            wxgf_result = decoded
            continue
        if kind is None:
            continue
        if _image_readable(image):
            return {"decode_status": "decoded", "image": image, "image_kind": kind}
    return wxgf_result or {"decode_status": "corrupt", "image": None, "image_kind": None}


def _verify_image_key(key_: bytes, ciphertext: bytes) -> bool:
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        decryptor = Cipher(algorithms.AES(key_[:16]), modes.ECB()).decryptor()
        plain = decryptor.update(ciphertext[:16]) + decryptor.finalize()
        return _image_kind(plain) is not None
    except Exception:
        return False


def _wxid_candidates(wxid: str | None, cache_root: str | Path | None) -> list[str]:
    values: list[str] = []

    def add(value: str | None) -> None:
        if value and value not in values:
            values.append(value)

    if wxid:
        add(wxid)
    if cache_root:
        path = Path(cache_root).resolve()
        for ancestor in [path, *path.parents]:
            if ancestor.name.lower() == "attach" and ancestor.parent.name.lower() == "msg":
                account = ancestor.parent.parent.name
                add(account)
                match = re.match(r"^(.*)_\d+$", account)
                if match:
                    add(match.group(1))
                break
    return values


def derive_image_key(
    ciphertext: bytes,
    *,
    wxid: str | None = None,
    cache_root: str | Path | None = None,
    stat_root: str | Path | None = None,
) -> dict[str, Any]:
    """Derive the 4.2.1.11 image key from read-only kvcomm statistic names."""
    if len(ciphertext) < 16:
        return {"status": "no_sample", "key": None, "candidates": 0}
    wxids = _wxid_candidates(wxid, cache_root)
    if not wxids:
        return {"status": "no_wxid", "key": None, "candidates": 0}
    if stat_root is None:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return {"status": "no_stat_root", "key": None, "candidates": 0}
        stat_root = Path(appdata) / "Tencent" / "xwechat"
    root = Path(stat_root)
    if not root.is_dir():
        return {"status": "no_stat_root", "key": None, "candidates": 0}
    candidates = 0
    for path in sorted(root.glob("net*/kvcomm/key_*.statistic")):
        match = re.match(r"key_(\d+)_", path.name)
        if not match:
            continue
        code = match.group(1)
        for account in wxids:
            candidate = hashlib.md5(f"{code}{account}".encode("utf-8")).hexdigest()[:16].encode("ascii")
            candidates += 1
            if _verify_image_key(candidate, ciphertext[:16]):
                return {"status": "derived", "key": candidate, "candidates": candidates}
    return {"status": "not_found", "key": None, "candidates": candidates}


def find_image_aes_key_in_chunks(ciphertext: bytes, chunks: Iterable[bytes]) -> dict[str, Any]:
    """Find a key in injected memory chunks; used by the Windows scanner/tests."""
    candidates = 0
    for chunk in chunks:
        for key_bytes in (match.group()[:16] for match in KEY32_RE.finditer(chunk)):
            candidates += 1
            if _verify_image_key(key_bytes, ciphertext):
                return {"status": "found", "key": key_bytes, "candidates": candidates}
        for key_bytes in (match.group() for match in KEY16_RE.finditer(chunk)):
            candidates += 1
            if _verify_image_key(key_bytes, ciphertext):
                return {"status": "found", "key": key_bytes, "candidates": candidates}
    return {"status": "not_found", "key": None, "candidates": candidates}


def _weixin_pids() -> list[int]:
    import subprocess

    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Weixin.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return []
    pids = []
    for line in result.stdout.splitlines():
        parts = line.strip().strip('"').split('","')
        if len(parts) >= 2 and parts[0].lower() == "weixin.exe":
            try:
                pids.append(int(parts[1]))
            except ValueError:
                continue
    return pids


def _scan_regions(
    ciphertext: bytes,
    regions: Iterable[tuple[Any, Any, Any, Any]],
    read_region,
) -> dict[str, Any]:
    """Scan injected region metadata; safe for NULL BaseAddress/zero-size entries."""
    candidates = 0
    scanned = 0
    readable = {0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80}
    for base_raw, size_raw, state, protect in regions:
        base = int(base_raw) if base_raw else 0
        size = int(size_raw) if size_raw else 0
        if base == 0 or size <= 0 or size >= 500 * 1024 * 1024:
            continue
        if state != 0x1000 or protect not in readable or (protect & 0x100):
            continue
        scanned += 1
        data = read_region(base, size)
        if not data:
            continue
        result = find_image_aes_key_in_chunks(ciphertext, [data])
        candidates += result["candidates"]
        if result["status"] == "found":
            return {
                "status": "found", "key": result["key"],
                "regions": scanned, "candidates": candidates,
            }
    return {"status": "not_found", "key": None, "regions": scanned, "candidates": candidates}


def _iter_windows_regions(handle, kernel32, MBI):
    address = 0
    mbi = MBI()
    while address < 0x7FFFFFFFFFFF:
        if not kernel32.VirtualQueryEx(
            handle, ctypes.c_void_p(address), ctypes.byref(mbi), ctypes.sizeof(mbi)
        ):
            break
        base = int(mbi.BaseAddress) if mbi.BaseAddress else 0
        size = int(mbi.RegionSize) if mbi.RegionSize else 0
        yield base, size, mbi.State, mbi.Protect
        next_address = base + size
        if next_address <= address:
            break
        address = next_address


def _bind_pids(pids: list[int], authorized_pid: int | None) -> tuple[str, list[int]]:
    if authorized_pid is not None:
        if authorized_pid not in pids:
            return "process_not_found", []
        return "ok", [authorized_pid]
    if not pids:
        return "no_process", []
    # Never guess which Weixin.exe owns the authorized account.
    if len(pids) > 1:
        return "ambiguous_process", []
    return "pid_required", []


def _read_windows_region(kernel32, handle):
    def read_region(base: int, size: int):
        buffer = ctypes.create_string_buffer(size)
        read = ctypes.c_size_t(0)
        if kernel32.ReadProcessMemory(
            handle, ctypes.c_void_p(base), buffer, size, ctypes.byref(read)
        ):
            return buffer.raw[:read.value]
        return None

    return read_region


def _scan_windows_memory(ciphertext: bytes, authorized_pid: int | None = None) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"status": "unavailable", "key": None, "pids": 0, "regions": 0, "candidates": 0}
    import ctypes.wintypes as wt

    pids = _weixin_pids()
    binding, selected = _bind_pids(pids, authorized_pid)
    if binding != "ok":
        return {
            "status": binding, "key": None, "pids": len(pids),
            "regions": 0, "candidates": 0,
        }
    pids = selected
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    kernel32.ReadProcessMemory.argtypes = [
        wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]
    kernel32.ReadProcessMemory.restype = wt.BOOL

    class MBI(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", wt.DWORD),
            ("RegionSize", ctypes.c_size_t),
            ("State", wt.DWORD),
            ("Protect", wt.DWORD),
            ("Type", wt.DWORD),
        ]

    denied = False
    regions = 0
    candidates = 0
    for pid in pids:
        handle = kernel32.OpenProcess(0x0010 | 0x0400, False, pid)
        if not handle:
            denied = True
            continue
        try:
            scan = _scan_regions(
                ciphertext, _iter_windows_regions(handle, kernel32, MBI),
                _read_windows_region(kernel32, handle),
            )
            regions += scan["regions"]
            candidates += scan["candidates"]
            if scan["status"] == "found":
                return {
                    "status": "found", "key": scan["key"], "pids": len(pids),
                    "regions": regions, "candidates": candidates,
                }
        finally:
            kernel32.CloseHandle(handle)
    return {
        "status": "denied" if denied and regions == 0 else "not_found",
        "key": None, "pids": len(pids), "regions": regions, "candidates": candidates,
    }


def scan_image_key(ciphertext: bytes, *, authorized_pid: int | None = None) -> dict[str, Any]:
    """Scan an explicitly authorized Weixin.exe process for a V2 image key."""
    if len(ciphertext) < 16:
        return {"status": "no_sample", "key": None, "pids": 0, "regions": 0, "candidates": 0}
    return _scan_windows_memory(ciphertext[:16], authorized_pid=authorized_pid)


def key_fingerprint(key_: bytes) -> str:
    return hashlib.sha256(key_).hexdigest()[:16]


def _cache_index(cache_root: Path) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    if not cache_root.is_dir():
        return index
    for path in cache_root.rglob("*.dat"):
        try:
            if path.is_file() and not path.is_symlink():
                index.setdefault(path.name, []).append(path)
        except OSError:
            continue
    return index


def _read_header(path: Path) -> tuple[dict[str, Any], bytes | None]:
    if path.stat().st_size > MAX_IMAGE_BYTES:
        return {"status": "size_limit"}, None
    try:
        with path.open("rb") as handle:
            header = handle.read(31)
    except OSError:
        return {"status": "io_error"}, None
    if len(header) < 15:
        return {"status": "truncated"}, None
    if header[:6] != V2_MAGIC:
        return {"status": "unsupported_version"}, None
    aes_size, xor_size = struct.unpack_from("<II", header, 6)
    if len(header) < 31:
        return {"status": "truncated"}, None
    return {"status": "ok", "aes_size": aes_size, "xor_size": xor_size}, header[15:31]


def _ocr(
    image: bytes, kind: str, allowed: bool,
) -> tuple[str, str, str, str]:
    """Return (ocr_status, review_status, body_text, error) without copying body out."""
    if not allowed:
        return "not_attempted", "not_applicable", "[微信图片消息]", ""
    with tempfile.TemporaryDirectory(prefix="wechat-v2-ocr-") as temp_dir:
        path = Path(temp_dir) / f"sample.{kind}"
        try:
            path.write_bytes(image)
        except OSError:
            return "failed", "not_applicable", "[微信图片消息]", "OCR_INPUT_WRITE_FAILED"
        result = recognize_path_map({"sample": str(path)}).get("sample", {})
    status = result.get("status", "ocr-failed")
    if status in ("recognized", "ok") and str(result.get("text") or "").strip():
        text = f"海报OCR（本机识别，需人工核对）：{result['text']}"
        return "ok", "needs_review", text, ""
    if status in ("recognized", "little-text", "ok"):
        return "empty", "not_applicable", "[微信图片消息]", ""
    if status == "ocr-unavailable":
        return "unavailable", "not_applicable", "[微信图片消息]", ""
    return "failed", "not_applicable", "[微信图片消息]", status


def _result(
    row: dict[str, str], cache_class: str, image_ref_hash: str | None,
    decode_status: str, *, image: bytes | None = None, kind: str | None = None,
    image_key: bytes | None = None, xor_key: int | None = None, ocr_allowed: bool = False,
) -> dict[str, Any]:
    ocr_status = "not_attempted"
    review_status = "not_applicable"
    body = "[微信图片消息]"
    error = ""
    if decode_status == "decoded" and image is not None and kind:
        ocr_status, review_status, body, error = _ocr(image, kind, ocr_allowed)
    coverage = (
        f"WeChat 4.1 V2 .dat; cache_class={cache_class}; "
        f"key={'in-memory' if image_key else 'unavailable'}; OCR={ocr_status}"
    )
    return {
        "sample_id": row.get("sample_id", ""),
        "source_id": row.get("source_id") or None,
        "image_ref_hash": image_ref_hash,
        "cache_class": cache_class,
        "decode_status": decode_status,
        "ocr_status": ocr_status,
        "review_status": review_status,
        "source_body_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "error_code": error or (None if decode_status == "decoded" else decode_status),
        "coverage_note": coverage,
    }


def _mapping(row: dict[str, str], path: Path) -> tuple[bool, str | None]:
    cache_class = row.get("cache_class", "")
    stem = path.stem.lower()
    for suffix in ("_thumb", "_t"):
        if stem.endswith(suffix):
            stem = stem[:-len(suffix)]
            break
    if cache_class == "md5":
        ref = (row.get("xml_ref_hash") or "").strip().lower()
        if not ref or ref != stem:
            return False, ref or None
        return True, ref
    if cache_class == "numeric":
        # A numeric filename alone does not prove the source/message mapping.
        if not row.get("source_id") or not (row.get("group_hash") or row.get("message_ts")):
            return False, None
        return True, None
    return False, None


def accept_manifest(
    manifest_path: str | Path,
    cache_root: str | Path,
    *,
    out_path: str | Path,
    scan_image_key_flag: bool = False,
    xor_key: int | None = None,
    image_key: bytes | None = None,
    wxid: str | None = None,
    stat_root: str | Path | None = None,
    authorized_pid: int | None = None,
) -> dict[str, Any]:
    """Run deidentified V2 acceptance over a private manifest/cache."""
    with Path(manifest_path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    required = {"sample_id", "cache_class", "cache_filename", "expected_decode"}
    if not rows:
        raise ValueError("manifest must contain at least one row")
    if not required.issubset(rows[0].keys()):
        raise ValueError("manifest is missing required columns")
    normalized = []
    for row in rows:
        if (
            not str(row.get("sample_id") or "").strip()
            or row.get("cache_class") not in ("md5", "numeric")
            or not str(row.get("cache_filename") or "").strip()
        ):
            raise ValueError("manifest row is invalid")
        item = dict(row)
        item["_withdrawn"] = _flag(row.get("withdrawn_or_expired"))
        item["_decode_allowed"] = _flag(row.get("decode_allowed"), True)
        item["_ocr_allowed"] = _flag(row.get("ocr_allowed"), True)
        normalized.append(item)
    rows = normalized
    index = _cache_index(Path(cache_root).resolve())
    results = []
    withdrawn = 0
    key_scan = {"status": "disabled", "pids": 0, "regions": 0, "candidates": 0}
    key_denied = {"denied", "no_process", "ambiguous_process", "pid_required", "process_not_found"}
    if image_key is None and scan_image_key_flag:
        first = None
        for row in rows:
            if row["_withdrawn"] or not row["_decode_allowed"]:
                continue
            candidates = index.get(row.get("cache_filename", ""), [])
            if len(candidates) == 1:
                first = _read_header(candidates[0])[1]
                if first:
                    break
        if first is None:
            key_scan["status"] = "no_sample"
        else:
            derived = derive_image_key(
                first, wxid=wxid, cache_root=cache_root, stat_root=stat_root
            )
            if derived["status"] == "derived":
                image_key = derived["key"]
                key_scan = {
                    "status": "derived", "pids": 0, "regions": 0,
                    "candidates": derived.get("candidates", 0),
                }
            else:
                scan = scan_image_key(first, authorized_pid=authorized_pid)
                image_key = scan.get("key")
                key_scan = {
                    "status": scan["status"], "pids": scan.get("pids", 0),
                    "regions": scan.get("regions", 0),
                    "candidates": scan.get("candidates", 0),
                }
            if image_key:
                key_scan["key_fingerprint"] = key_fingerprint(image_key)
    for row in rows:
        if row["_withdrawn"]:
            withdrawn += 1
            continue
        cache_class = row.get("cache_class", "")
        cache_name = Path(row.get("cache_filename", "")).name
        paths = index.get(cache_name, [])
        if not paths:
            results.append(_result(row, cache_class, row.get("xml_ref_hash") or None, "cache_missing",
                                   image_key=image_key))
            continue
        if len(paths) > 1:
            results.append(_result(row, cache_class, row.get("xml_ref_hash") or None, "cache_mapping_missing",
                                   image_key=image_key))
            continue
        path = paths[0]
        header, ciphertext = _read_header(path)
        if header["status"] != "ok":
            results.append(_result(row, cache_class, row.get("xml_ref_hash") or None, header["status"],
                                   image_key=image_key))
            continue
        if not row["_decode_allowed"]:
            results.append(_result(row, cache_class, None, "cache_mapping_missing", image_key=image_key))
            continue
        if image_key is None:
            status = "key_scan_denied" if key_scan["status"] in key_denied else "key_unavailable"
            results.append(_result(row, cache_class, row.get("xml_ref_hash") or None, status))
            continue
        mapped, ref = _mapping(row, path)
        if not mapped:
            if key_scan["status"] in key_denied:
                results.append(_result(row, cache_class, ref, "key_scan_denied", image_key=image_key))
            else:
                results.append(_result(row, cache_class, ref, "cache_mapping_missing", image_key=image_key))
            continue
        decoded = decode_v2_bytes(path.read_bytes(), image_key, xor_key=xor_key)
        results.append(_result(
            row, cache_class, ref, decoded["decode_status"],
            image=decoded.get("image"), kind=decoded.get("image_kind"),
            image_key=image_key, xor_key=xor_key,
            ocr_allowed=row["_ocr_allowed"],
        ))
    report = {
        "source": "wechat-v2-accept",
        "total": len(rows),
        "withdrawn": withdrawn,
        "key_scan": key_scan,
        "results": results,
    }
    Path(out_path).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def key_scan_report(
    sample_path: str | Path,
    *,
    wxid: str | None = None,
    stat_root: str | Path | None = None,
    authorized_pid: int | None = None,
) -> dict[str, Any]:
    path = Path(sample_path)
    header, ciphertext = _read_header(path)
    if header["status"] != "ok" or ciphertext is None:
        return {"status": header["status"], "pids": 0, "regions": 0, "candidates": 0}
    derived = derive_image_key(ciphertext, wxid=wxid, cache_root=path, stat_root=stat_root)
    if derived["status"] == "derived":
        return {
            "status": "derived", "pids": 0, "regions": 0,
            "candidates": derived.get("candidates", 0),
            "key_fingerprint": key_fingerprint(derived["key"]),
        }
    scan = scan_image_key(ciphertext, authorized_pid=authorized_pid)
    report = {
        "status": scan["status"], "pids": scan.get("pids", 0),
        "regions": scan.get("regions", 0), "candidates": scan.get("candidates", 0),
    }
    if scan.get("key"):
        report["key_fingerprint"] = key_fingerprint(scan["key"])
    return report
