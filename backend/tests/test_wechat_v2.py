"""Synthetic V2 image decoding and private manifest acceptance tests."""

import csv
import ctypes
import hashlib
import io
import json
import struct

import pytest
from PIL import Image
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app import wechat_local, wechat_v2


KEY = b"0123456789abcdef"
KEY32 = KEY + b"y" * 16


def _jpeg_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (180, 180, 180)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (100, 140, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def _v2_fixture(key=KEY, xor_key=0x2A, image=None):
    image = image or _jpeg_bytes()
    aes_plain = image[:16]
    xor = image[16:]
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    ciphertext = encryptor.update(aes_plain) + encryptor.finalize()
    xor_data = bytes(value ^ xor_key for value in xor)
    header = wechat_v2.V2_MAGIC + struct.pack("<II", len(ciphertext), len(xor_data)) + b"\x00"
    return header + ciphertext + wechat_v2.V2_RAW_MARKER + xor_data, ciphertext[:16], image


def _manifest(tmp_path, names):
    path = tmp_path / "manifest.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "sample_id", "source_hash", "account_alias", "conversation_hash",
            "filename_kind", "authorized_at", "decode_allowed", "ocr_allowed",
            "withdrawn_or_expired", "expected_decode", "cache_class",
            "cache_filename", "numeric_timestamp", "xml_ref_hash", "notes",
        ])
        writer.writeheader()
        for index, (name, cls) in enumerate(names, 1):
            writer.writerow({
                "sample_id": f"C-V2-{index:03d}", "source_hash": "synthetic",
                "account_alias": "authorized-account-1", "conversation_hash": "",
                "filename_kind": cls, "authorized_at": "2026-12-17",
                "decode_allowed": "yes", "ocr_allowed": "yes",
                "withdrawn_or_expired": "no", "expected_decode": "key_unavailable",
                "cache_class": cls, "cache_filename": name,
                "numeric_timestamp": "1796092598" if cls == "numeric" else "",
                "xml_ref_hash": name.split("_")[0] if cls == "md5" else "",
                "notes": "synthetic test",
            })
    return path


def test_decode_v2_bytes_roundtrip_and_error_statuses():
    data, _cipher, image = _v2_fixture()
    result = wechat_v2.decode_v2_bytes(data, KEY)
    assert result["decode_status"] == "decoded"
    assert result["image"] == image
    assert result["image_kind"] == "jpg"
    assert wechat_v2._derive_xor_key(data) == 0x2A
    bad_tail = bytearray(data)
    bad_tail[-1] ^= 0x01
    assert wechat_v2.decode_v2_bytes(bytes(bad_tail), KEY)["decode_status"] == "corrupt"
    assert wechat_v2.decode_v2_bytes(data, b"fedcba9876543210")["decode_status"] == "corrupt"
    assert wechat_v2.decode_v2_bytes(b"bad", KEY)["decode_status"] == "truncated"
    assert wechat_v2.decode_v2_bytes(b"not-v2" + data[6:], KEY)["decode_status"] == "unsupported_version"


def test_derive_image_key_from_readonly_statistic_names(tmp_path):
    code = "3835416730"
    wxid = "wxid_synthetic"
    key = hashlib.md5(f"{code}{wxid}".encode("utf-8")).hexdigest()[:16].encode("ascii")
    _data, ciphertext, _image = _v2_fixture(key=key)
    stat_root = tmp_path / "stat"
    kvcomm = stat_root / "net_1" / "kvcomm"
    kvcomm.mkdir(parents=True)
    (kvcomm / f"key_{code}_4065599755_1_1796308123_14443_3600_input.statistic").write_text("", encoding="utf-8")
    found = wechat_v2.derive_image_key(ciphertext, wxid=wxid, stat_root=stat_root)
    assert found["status"] == "derived"
    assert found["key"] == key
    assert found["candidates"] == 1


def test_decode_rejects_magic_only_unreadable_image():
    data, _cipher, _image = _v2_fixture(image=b"\xff\xd8\xff\xe0" + b"not-a-jpeg" * 4)
    assert wechat_v2.decode_v2_bytes(data, KEY)["decode_status"] == "corrupt"


def test_decode_skips_raw_marker_and_supports_trailing_after_eoi():
    valid = _jpeg_bytes()
    image = valid + b"trailing-after-eoi" * 2
    data, _cipher, _image = _v2_fixture(image=image)
    assert wechat_v2.V2_RAW_MARKER not in image
    result = wechat_v2.decode_v2_bytes(data, KEY)
    assert result["decode_status"] == "decoded"
    assert result["image"] == image
    assert 0x2A in wechat_v2._xor_key_candidates(data)


def test_decode_marks_wxgf_hevc_unsupported_without_decoder(monkeypatch):
    monkeypatch.setattr(wechat_v2, "_ffmpeg_executable", lambda: None)
    data, _cipher, _image = _v2_fixture(
        image=b"wxgf" + wechat_v2.WXGF_VPS + b"hevc-stream" * 8
    )
    result = wechat_v2.decode_v2_bytes(data, KEY)
    assert result["decode_status"] == "unsupported_format"
    assert result["image_kind"] == "wxgf"
    assert result["error_code"] == "HEVC_DECODER_UNAVAILABLE"


def test_decode_wxgf_uses_hevc_decoder(monkeypatch):
    expected = _png_bytes()
    monkeypatch.setattr(
        wechat_v2, "_decode_wxgf_bytes",
        lambda _image: {"decode_status": "decoded", "image": expected, "image_kind": "png"},
    )
    data, _cipher, _image = _v2_fixture(
        image=b"wxgf" + wechat_v2.WXGF_VPS + b"hevc-stream" * 8
    )
    result = wechat_v2.decode_v2_bytes(data, KEY)
    assert result["decode_status"] == "decoded"
    assert result["image_kind"] == "png"
    assert result["image"] == expected


def test_wxgf_extracts_vps_stream_for_injected_ffmpeg_runner():
    image = b"wxgf" + b"header" + wechat_v2.WXGF_VPS + b"hevc-payload"
    seen = {}

    def runner(executable, stream):
        seen["executable"] = executable
        seen["stream"] = stream
        return _png_bytes()

    result = wechat_v2._decode_wxgf_bytes(image, ffmpeg="fake-ffmpeg", runner=runner)
    assert result["decode_status"] == "decoded"
    assert result["image_kind"] == "png"
    assert seen["executable"] == "fake-ffmpeg"
    assert seen["stream"] == wechat_v2.WXGF_VPS + b"hevc-payload"


def test_wxgf_single_partition_still_decodes():
    image = b"wxgf" + wechat_v2.WXGF_VPS + b"single-partition"
    result = wechat_v2._decode_wxgf_bytes(
        image, ffmpeg="fake-ffmpeg", runner=lambda _exe, _stream: _png_bytes(),
    )
    assert result["decode_status"] == "decoded"


def test_wxgf_double_vps_prefers_last_partition_not_blank_alpha():
    alpha = Image.new("L", (4, 4), 255)
    alpha_buffer = io.BytesIO()
    alpha.save(alpha_buffer, format="PNG")
    image = (
        b"wxgf" + wechat_v2.WXGF_VPS + b"alpha-partition"
        + wechat_v2.WXGF_VPS + b"main-rgb-partition"
    )
    seen = {}

    def runner(_exe, stream):
        seen["stream"] = stream
        if b"alpha-partition" in stream:
            return alpha_buffer.getvalue()
        return _png_bytes()

    result = wechat_v2._decode_wxgf_bytes(image, ffmpeg="fake-ffmpeg", runner=runner)
    assert result["decode_status"] == "decoded"
    assert seen["stream"] == wechat_v2.WXGF_VPS + b"main-rgb-partition"
    with Image.open(io.BytesIO(result["image"])) as decoded:
        assert decoded.mode == "RGB"


def test_decode_derives_xor_from_png_iend_without_ffd9():
    data, _cipher, _image = _v2_fixture(image=_png_bytes())
    assert 0x2A in wechat_v2._xor_key_candidates(data)
    result = wechat_v2.decode_v2_bytes(data, KEY)
    assert result["decode_status"] == "decoded"
    assert result["image_kind"] == "png"


def test_decode_rejects_truncated_real_jpeg_body():
    valid = _jpeg_bytes()
    broken = valid[:-10]
    data, _cipher, _image = _v2_fixture(image=broken)
    assert wechat_v2.decode_v2_bytes(data, KEY, xor_key=0x2A)["decode_status"] == "corrupt"


def test_ocr_accepts_recognized_and_maps_little_text_to_empty(monkeypatch):
    monkeypatch.setattr(
        wechat_v2, "recognize_path_map",
        lambda _paths: {"sample": {"status": "recognized", "text": "合成 OCR 文本"}},
    )
    ocr_status, review, body, error = wechat_v2._ocr(b"\xff\xd8\xff\xe0", "jpg", True)
    assert ocr_status == "ok"
    assert review == "needs_review"
    assert "合成 OCR 文本" in body
    assert error == ""
    monkeypatch.setattr(
        wechat_v2, "recognize_path_map",
        lambda _paths: {"sample": {"status": "little-text", "text": "少量文本"}},
    )
    assert wechat_v2._ocr(b"\xff\xd8\xff\xe0", "jpg", True)[0] == "empty"


def test_key_scanner_finds_key_in_memory_and_never_reports_it_in_public_fields():
    _data, ciphertext, _image = _v2_fixture()
    found = wechat_v2.find_image_aes_key_in_chunks(ciphertext, [b"----" + KEY32 + b"----"])
    assert found["status"] == "found"
    assert found["key"] == KEY
    assert wechat_v2.key_fingerprint(KEY) == wechat_v2.key_fingerprint(found["key"])
    assert KEY.decode() not in json.dumps({"fingerprint": wechat_v2.key_fingerprint(KEY)})


def test_scan_regions_skips_null_base_and_keeps_scanning():
    _data, ciphertext, _image = _v2_fixture()
    calls = []

    def reader(base, size):
        calls.append((base, size))
        return b"----" + KEY32 + b"----"

    result = wechat_v2._scan_regions(
        ciphertext,
        [
            (None, 4096, 0x1000, 0x04),
            (0, 4096, 0x1000, 0x04),
            (0, 0, 0x1000, 0x04),
            (0x1000, 4096, 0x1000, 0x04),
        ],
        reader,
    )
    assert result["status"] == "found"
    assert result["key"] == KEY
    assert calls == [(0x1000, 4096)]


def test_scan_regions_all_null_terminates_without_read():
    _data, ciphertext, _image = _v2_fixture()
    calls = []
    result = wechat_v2._scan_regions(
        ciphertext,
        [(None, 0, 0x1000, 0x04), (0, 0, 0x1000, 0x04)],
        lambda base, size: calls.append((base, size)) or b"",
    )
    assert result["status"] == "not_found"
    assert calls == []


class _FakeMBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("RegionSize", ctypes.c_size_t),
        ("State", ctypes.c_uint32),
        ("Protect", ctypes.c_uint32),
    ]


class _FakeKernel32:
    def __init__(self, regions):
        self._regions = list(regions)
        self.addresses = []

    def VirtualQueryEx(self, _handle, address, mbi_ref, _size):
        self.addresses.append(address.value or 0)
        if not self._regions:
            return 0
        base, size, state, protect = self._regions.pop(0)
        mbi = mbi_ref._obj
        mbi.BaseAddress = base
        mbi.RegionSize = size
        mbi.State = state
        mbi.Protect = protect
        return 1


def test_iter_windows_regions_handles_null_base_and_terminates():
    kernel = _FakeKernel32([(None, 0, 0x1000, 0x04)])
    regions = list(wechat_v2._iter_windows_regions(1, kernel, _FakeMBI))
    assert regions == [(0, 0, 0x1000, 0x04)]
    assert kernel.addresses == [0]


def test_iter_windows_regions_advances_then_handles_null_region():
    kernel = _FakeKernel32([
        (0x1000, 0x1000, 0x1000, 0x04),
        (None, 0, 0x1000, 0x04),
    ])
    regions = list(wechat_v2._iter_windows_regions(1, kernel, _FakeMBI))
    assert regions == [(0x1000, 0x1000, 0x1000, 0x04), (0, 0, 0x1000, 0x04)]
    assert kernel.addresses == [0, 0x2000]


def test_read_windows_region_wrapper_reads_injected_process_bytes():
    payload = b"----" + KEY32 + b"----"
    calls = []

    class Kernel:
        def ReadProcessMemory(self, _handle, address, buffer, size, read_ref):
            calls.append((address.value, size))
            ctypes.memmove(buffer, payload, len(payload))
            read_ref._obj.value = len(payload)
            return True

    read_region = wechat_v2._read_windows_region(Kernel(), 7)
    assert read_region(0x1000, len(payload)) == payload
    assert calls == [(0x1000, len(payload))]


def test_accept_manifest_no_key_and_scope_output(tmp_path):
    data, _cipher, _image = _v2_fixture()
    cache = tmp_path / "cache"
    cache.mkdir()
    name = "0f20cd496d38e674112b06d961ffddad_t.dat"
    (cache / name).write_bytes(data)
    manifest = _manifest(tmp_path, [(name, "md5")])
    out = tmp_path / "accept.json"
    report = wechat_v2.accept_manifest(manifest, cache, out_path=out)
    result = report["results"][0]
    assert result["decode_status"] == "key_unavailable"
    assert result["ocr_status"] == "not_attempted"
    assert result["review_status"] == "not_applicable"
    assert result["image_ref_hash"] == name.split("_")[0]
    assert "cache_filename" not in result
    assert str(cache) not in out.read_text(encoding="utf-8")
    assert data[:3].hex() not in out.read_text(encoding="utf-8")


def test_accept_manifest_with_injected_key_success_and_numeric_mapping_missing(tmp_path):
    data, _cipher, _image = _v2_fixture()
    cache = tmp_path / "cache"
    cache.mkdir()
    md5_name = "0f20cd496d38e674112b06d961ffddad_t.dat"
    numeric_name = "501_1796092598_t.dat"
    (cache / md5_name).write_bytes(data)
    (cache / numeric_name).write_bytes(data)
    manifest = _manifest(tmp_path, [(md5_name, "md5"), (numeric_name, "numeric")])
    report = wechat_v2.accept_manifest(manifest, cache, out_path=tmp_path / "accept.json", image_key=KEY)
    assert report["results"][0]["decode_status"] == "decoded"
    assert report["results"][1]["decode_status"] == "cache_mapping_missing"
    assert "key=in-memory" in report["results"][1]["coverage_note"]


def test_process_binding_requires_explicit_pid_when_non_unique():
    assert wechat_v2._bind_pids([], None) == ("no_process", [])
    assert wechat_v2._bind_pids([11], None) == ("pid_required", [])
    assert wechat_v2._bind_pids([11, 12], None)[0] == "ambiguous_process"
    assert wechat_v2._bind_pids([11, 12], 12) == ("ok", [12])
    assert wechat_v2._bind_pids([11], 12)[0] == "process_not_found"


def test_manifest_uppercase_withdrawn_flag_is_skipped(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    name = "0f20cd496d38e674112b06d961ffddad_t.dat"
    (cache / name).write_bytes(_v2_fixture()[0])
    manifest = _manifest(tmp_path, [(name, "md5")])
    text = manifest.read_text(encoding="utf-8").replace(",no,key_unavailable,", ",YES,key_unavailable,")
    manifest.write_text(text, encoding="utf-8")
    report = wechat_v2.accept_manifest(manifest, cache, out_path=tmp_path / "accept.json")
    assert report["withdrawn"] == 1
    assert report["results"] == []


def test_duplicate_cache_paths_are_mapping_missing(tmp_path):
    cache = tmp_path / "cache"
    for directory in ("a", "b"):
        path = cache / directory
        path.mkdir(parents=True)
        (path / "0f20cd496d38e674112b06d961ffddad_t.dat").write_bytes(_v2_fixture()[0])
    manifest = _manifest(tmp_path, [("0f20cd496d38e674112b06d961ffddad_t.dat", "md5")])
    report = wechat_v2.accept_manifest(manifest, cache, out_path=tmp_path / "accept.json")
    assert report["results"][0]["decode_status"] == "cache_mapping_missing"


def test_empty_and_malformed_manifests_fail(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    empty = tmp_path / "empty.csv"
    empty.write_text("sample_id,cache_class,cache_filename,expected_decode\n", encoding="utf-8")
    with pytest.raises(ValueError):
        wechat_v2.accept_manifest(empty, cache, out_path=tmp_path / "a.json")
    malformed = tmp_path / "malformed.csv"
    malformed.write_text("sample_id,cache_class,cache_filename,expected_decode\nX,bad,file.dat,key_unavailable\n", encoding="utf-8")
    with pytest.raises(ValueError):
        wechat_v2.accept_manifest(malformed, cache, out_path=tmp_path / "b.json")
    missing_columns = tmp_path / "missing.csv"
    missing_columns.write_text("sample_id\nX\n", encoding="utf-8")
    with pytest.raises(ValueError):
        wechat_v2.accept_manifest(missing_columns, cache, out_path=tmp_path / "c.json")


def test_v2_cli_errors_are_path_free(capsys, tmp_path):
    secret_manifest = tmp_path / "secret-manifest.csv"
    code = wechat_local.main([
        "v2-accept", "--manifest", str(secret_manifest),
        "--cache-root", str(tmp_path), "--out", str(tmp_path / "out.json"),
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "secret-manifest" not in captured.err
    assert "secret-manifest" not in captured.out
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "V2_NOT_FOUND"
