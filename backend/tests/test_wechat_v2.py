"""Synthetic V2 image decoding and private manifest acceptance tests."""

import csv
import ctypes
import json
import struct

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app import wechat_v2


KEY = b"0123456789abcdef"
KEY32 = KEY + b"y" * 16


def _v2_fixture():
    image = b"\xff\xd8\xff\xe0" + bytes(range(1, 29))
    aes_plain = image[:16]
    raw = image[16:24]
    xor = image[24:]
    padder = padding.PKCS7(128).padder()
    padded = padder.update(aes_plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(KEY), modes.ECB()).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    xor_data = bytes(value ^ 0x88 for value in xor)
    header = wechat_v2.V2_MAGIC + struct.pack("<II", len(ciphertext), len(xor_data)) + b"\x00"
    return header + ciphertext + raw + xor_data, ciphertext[:16], image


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
    assert wechat_v2.decode_v2_bytes(data, b"fedcba9876543210")["decode_status"] == "corrupt"
    assert wechat_v2.decode_v2_bytes(b"bad", KEY)["decode_status"] == "truncated"
    assert wechat_v2.decode_v2_bytes(b"not-v2" + data[6:], KEY)["decode_status"] == "unsupported_version"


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
