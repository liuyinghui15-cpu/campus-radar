"""B2 WeChat local adapter: SQLCipher snapshot, group messages, OCR and sources."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import struct
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from app.config import load_settings
from app.db import SHANGHAI, connect, init_db
from app.sources import SourceInputError, WECHAT_ACCOUNT
from app.store import get_source, mark_source_success, source_as_mail
from app.wechat_local import (
    WeChatConfig,
    WeChatSourceError,
    build_source_messages,
    config_from_dict,
    decrypt_database,
    enrich_wechat_images,
    extract_messages,
    ingest_source_rows,
    load_config,
    snapshot_account,
    sync_local,
    verify_enc_key,
    wal_frames,
    wechat_image_candidates,
)

SELF_WXID = "wxid_self"
GROUP1 = "1001@chatroom"
GROUP2 = "1002@chatroom"
PRIVATE = "wxid_private"
BASE_TS = 1_790_000_000
IMAGE_HASH = "a" * 32
KEY = b"K" * 32
SALT = b"1234567890abcdef"
IMAGE_XML = f"<msg><md5>{IMAGE_HASH}</md5></msg>".encode()


def _config(account_dir: Path, **overrides) -> WeChatConfig:
    values = {
        "wechat_dir": account_dir / "db_storage",
        "self_wxid": SELF_WXID,
        "poster_ocr_conversations": (),
    }
    values.update(overrides)
    return WeChatConfig(**values)


def _text_payload(text: str, sender_id: str = "") -> bytes:
    return (f"{sender_id}:\n{text}" if sender_id else text).encode("utf-8")


def _make_plain(tmp_path: Path):
    plain = tmp_path / "plain"
    (plain / "contact").mkdir(parents=True)
    (plain / "session").mkdir()
    (plain / "message").mkdir()
    contact = sqlite3.connect(plain / "contact" / "contact.db")
    contact.executescript(
        "CREATE TABLE contact(username TEXT, remark TEXT, nick_name TEXT, alias TEXT);"
    )
    contact.executemany(
        "INSERT INTO contact VALUES (?,?,?,?)",
        [
            (GROUP1, "班级群", "", ""),
            (GROUP2, "第二群", "", ""),
            (PRIVATE, "私聊", "", ""),
            ("wxid_teacher", "老师", "", ""),
            ("wxid_student", "同学", "", ""),
            (SELF_WXID, "我", "", ""),
        ],
    )
    contact.commit()
    contact.close()
    session = sqlite3.connect(plain / "session" / "session.db")
    session.executescript(
        "CREATE TABLE SessionTable(username TEXT, unread_count INTEGER, summary TEXT, "
        "sort_timestamp INTEGER, last_timestamp INTEGER, last_msg_type INTEGER);"
    )
    session.executemany(
        "INSERT INTO SessionTable VALUES (?,?,?,?,?,?)",
        [
            (GROUP1, 0, "", BASE_TS, BASE_TS, 1),
            (GROUP2, 0, "", BASE_TS, BASE_TS, 1),
            (PRIVATE, 0, "", BASE_TS, BASE_TS, 1),
        ],
    )
    session.commit()
    session.close()
    message = sqlite3.connect(plain / "message" / "message_0.db")
    message.executescript(
        "CREATE TABLE Name2Id(rowid INTEGER PRIMARY KEY, user_name TEXT);"
        "INSERT INTO Name2Id VALUES (1,'wxid_teacher');"
        "INSERT INTO Name2Id VALUES (2,'wxid_student');"
        "INSERT INTO Name2Id VALUES (3,'wxid_self');"
    )
    for username in (GROUP1, GROUP2, PRIVATE):
        table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
        message.execute(
            f'CREATE TABLE "{table}"(local_id INTEGER, local_type INTEGER, '
            f"create_time INTEGER, real_sender_id INTEGER, message_content BLOB, "
            f"compress_content BLOB, sort_seq INTEGER)"
        )
    group1_table = "Msg_" + hashlib.md5(GROUP1.encode()).hexdigest()
    message.executemany(
        f'INSERT INTO "{group1_table}" VALUES (?,?,?,?,?,?,?)',
        [
            (1, 1, BASE_TS, 1, _text_payload("请提交作业", "wxid_teacher"), b"", 1),
            (2, 3, BASE_TS + 1, 2, IMAGE_XML, b"", 2),
            (3, 34, BASE_TS + 2, 1, b"", b"", 3),
            (4, 49 | (6 << 32), BASE_TS + 3, 1,
             "<appmsg><title>作业要求.pdf</title></appmsg>".encode("utf-8"), b"", 4),
        ],
    )
    group2_table = "Msg_" + hashlib.md5(GROUP2.encode()).hexdigest()
    message.execute(
        f'INSERT INTO "{group2_table}" VALUES (?,?,?,?,?,?,?)',
        (1, 1, BASE_TS + 4, 1, _text_payload("第二群通知", "wxid_teacher"), b"", 1),
    )
    private_table = "Msg_" + hashlib.md5(PRIVATE.encode()).hexdigest()
    message.execute(
        f'INSERT INTO "{private_table}" VALUES (?,?,?,?,?,?,?)',
        (1, 1, BASE_TS, 1, _text_payload("私聊内容"), b"", 1),
    )
    message.commit()
    message.close()
    return plain


def _encrypt_database(plain: Path, dest: Path, key: bytes, salt: bytes) -> None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    import hmac
    import os

    raw = plain.read_bytes()
    raw = raw.ljust((len(raw) + 4095) // 4096 * 4096, b"\0")
    dest.parent.mkdir(parents=True, exist_ok=True)
    encrypted = bytearray()
    mac_key = hashlib.pbkdf2_hmac(
        "sha512", key, bytes(byte ^ 0x3A for byte in salt), 2, dklen=32
    )
    for offset in range(0, len(raw), 4096):
        page_number = offset // 4096 + 1
        page = raw[offset:offset + 4096]
        iv = os.urandom(16)
        if page_number == 1:
            encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
            ciphertext = encryptor.update(page[16:4016]) + encryptor.finalize()
            digest = hmac.new(
                mac_key, ciphertext + iv + struct.pack("<I", 1), hashlib.sha512
            ).digest()
            encrypted.extend(salt + ciphertext + iv + digest)
        else:
            encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
            ciphertext = encryptor.update(page[:4016]) + encryptor.finalize()
            encrypted.extend(ciphertext + iv + b"\0" * 64)
    dest.write_bytes(bytes(encrypted))


def _make_account(tmp_path: Path):
    account = tmp_path / f"{SELF_WXID}_abcd"
    db_dir = account / "db_storage"
    plain = _make_plain(tmp_path)
    for rel in ("contact/contact.db", "session/session.db", "message/message_0.db"):
        _encrypt_database(plain / rel, db_dir / rel, KEY, SALT)
    image_dir = account / "msg" / "attach" / hashlib.md5(GROUP1.encode()).hexdigest() / (
        datetime.fromtimestamp(BASE_TS + 1, SHANGHAI).strftime("%Y-%m")
    ) / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / f"{IMAGE_HASH}.dat").write_bytes(b"not-a-real-image")
    return account, db_dir, {SALT.hex(): KEY}, plain


def test_config_scope_is_all_groups_and_validates_bounds():
    base = {
        "enabled": True,
        "wechat_dir": "C:/xwechat_files/wxid_self_abcd/db_storage",
        "self_wxid": SELF_WXID,
    }
    config = config_from_dict(base)
    assert config.lookback_hours == 72
    assert config.poster_ocr_conversations == ("*",)
    assert not hasattr(config, "allowed_groups")  # all personal-WeChat groups
    with pytest.raises(SourceInputError, match="disabled"):
        config_from_dict({**base, "enabled": False})
    with pytest.raises(SourceInputError, match="lookback_hours"):
        config_from_dict({**base, "lookback_hours": 0})
    with pytest.raises(SourceInputError, match="poster_ocr_conversations"):
        config_from_dict({**base, "poster_ocr_conversations": ["wxid_private"]})


def test_sqlcipher_decryption_verifies_key_and_roundtrips_page(tmp_path):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    import hmac
    import os
    from app.wechat_local import decrypt_page

    plain_page = bytearray(4096)
    plain_page[:16] = b"SQLite format 3\0"
    plain_page[16:300] = b"x" * 284
    encrypted = bytearray()

    def encrypt_page(page: bytes, number: int) -> bytes:
        iv = os.urandom(16)
        encryptor = Cipher(algorithms.AES(KEY), modes.CBC(iv)).encryptor()
        if number == 1:
            ciphertext = encryptor.update(page[16:4016]) + encryptor.finalize()
            mac_key = hashlib.pbkdf2_hmac(
                "sha512", KEY, bytes(byte ^ 0x3A for byte in SALT), 2, dklen=32
            )
            digest = hmac.new(
                mac_key, ciphertext + iv + struct.pack("<I", 1), hashlib.sha512
            ).digest()
            return SALT + ciphertext + iv + digest
        ciphertext = encryptor.update(page[:4016]) + encryptor.finalize()
        return ciphertext + iv + b"\0" * 64

    first = encrypt_page(bytes(plain_page), 1)
    assert verify_enc_key(KEY, first)
    assert not verify_enc_key(b"X" * 32, first)
    assert decrypt_page(KEY, first, 1) == bytes(plain_page)
    second_plain = bytes((index % 251 for index in range(4096)))[:4096]
    second_plain = second_plain[:4016] + b"\0" * 80
    second = encrypt_page(second_plain, 2)
    assert decrypt_page(KEY, second, 2) == second_plain
    assert not isinstance(decrypt_page(KEY, first, 1), bytearray)


def test_snapshot_uses_required_databases_and_keys(tmp_path, monkeypatch):
    account, db_dir, keys, plain = _make_account(tmp_path)
    output = tmp_path / "snapshot"

    def fake_decrypt(source, target, key):
        relative = source.relative_to(db_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plain / relative, target)
        return {"integrity": "ok"}

    monkeypatch.setattr("app.wechat_local.decrypt_database", fake_decrypt)
    report = snapshot_account(db_dir, output, keys=keys)
    assert set(report) == {"message/message_0.db", "contact/contact.db", "session/session.db"}
    assert all(item["integrity"] == "ok" for item in report.values())
    connection = sqlite3.connect(output / "message/message_0.db")
    try:
        assert connection.execute("select count(*) from Name2Id").fetchone()[0] == 3
    finally:
        connection.close()


def test_extract_reads_all_group_chats_and_excludes_private(tmp_path):
    account, db_dir, keys, snapshot = _make_account(tmp_path)
    config = _config(account)
    messages, stats, groups, seen = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10
    )
    assert groups == 2 and seen == 5
    assert {message["folder"] for message in messages} == {GROUP1, GROUP2}
    assert PRIVATE not in {message["folder"] for message in messages}
    assert {message["channel_label"] for message in messages} == {"班级群", "第二群"}
    text = next(message for message in messages if message["kind"] == "text"
                and message["folder"] == GROUP1)
    assert text["body_text"] == "请提交作业"
    assert text["sender"] == "老师" and text["sent_at"].endswith("+08:00")
    image = next(message for message in messages if message["kind"] == "image")
    assert image["body_text"] == "[微信图片消息]" and image["media_xml"] == IMAGE_XML.decode()
    assert any(message["kind"] == "media" for message in messages)
    assert any("[文件]" in message["body_text"] for message in messages)
    scoped, _, scoped_groups, scoped_seen = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10, allowed_folders=[GROUP1]
    )
    assert scoped_groups == 1 and scoped_seen == 4
    assert {message["folder"] for message in scoped} == {GROUP1}
    empty, _, empty_groups, empty_seen = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10, allowed_folders=[]
    )
    assert empty == [] and empty_groups == 0 and empty_seen == 0


def test_ocr_candidates_and_annotation_on_authorized_group(tmp_path, monkeypatch):
    account, db_dir, keys, snapshot = _make_account(tmp_path)
    config = _config(account, poster_ocr_conversations=("*",))
    messages, _, _, _ = extract_messages(snapshot, config, BASE_TS - 10, BASE_TS + 10)
    candidate = wechat_image_candidates(account, GROUP1, BASE_TS + 1, IMAGE_XML.decode())
    assert len(candidate) == 1 and candidate[0].name == f"{IMAGE_HASH}.dat"
    attribute_xml = f'<msg><img md5="{IMAGE_HASH}" hdmd5="{IMAGE_HASH}"/></msg>'
    attribute_candidate = wechat_image_candidates(account, GROUP1, BASE_TS + 1, attribute_xml)
    assert len(attribute_candidate) == 1 and attribute_candidate[0].name == f"{IMAGE_HASH}.dat"

    monkeypatch.setattr(
        "app.wechat_local.recognize_path_map",
        lambda paths: {key: {"status": "recognized", "text": "明天下午开会"} for key in paths},
    )
    enrich_wechat_images(messages, account, ("*",))
    image = next(message for message in messages if message["kind"] == "image")
    assert image["poster_text"] == "明天下午开会"
    rows, stats = build_source_messages(messages, config)
    image_row = next(row for row in rows if row["folder"] == GROUP1 and "本机识别" in row["body_text"])
    assert "本机识别，需人工核对" in image_row["body_text"]
    assert "本机识别，需人工核对" in image_row["coverage_note"]
    assert stats["ocr"] == 1


def test_source_contract_dedup_and_change_reset(tmp_path):
    account, db_dir, keys, snapshot = _make_account(tmp_path)
    config = _config(account)
    messages, _, _, _ = extract_messages(snapshot, config, BASE_TS - 10, BASE_TS + 10)
    rows, stats = build_source_messages(messages, config)
    assert len(rows) == 5 and stats["text"] == 2 and stats["placeholder"] == 3
    assert all(row["source_type"] == "wechat" and row["account"] == WECHAT_ACCOUNT for row in rows)
    assert all(row["channel_label"] in ("班级群", "第二群") for row in rows)
    assert all("全部群聊" in row["coverage_note"] for row in rows)

    connection = connect(tmp_path / "real.db")
    init_db(connection, "real")
    try:
        ingest_source_rows(connection, rows[:1])
        row = connection.execute("SELECT * FROM sources").fetchone()
        source_id = row["source_id"]
        assert row["source_type"] == "wechat" and row["folder"] == GROUP1
        assert row["external_id"] == f"{GROUP1}:1" and row["channel_label"] == "班级群"
        mark_source_success(connection, source_id, False)
        ingest_source_rows(connection, rows[:1])
        assert get_source(connection, source_id)["extract_status"] == "not_activity"
        changed = {**rows[0], "body_text": "请提交作业，改为周三"}
        ingest_source_rows(connection, [changed])
        assert get_source(connection, source_id)["extract_status"] == "pending"
        mail = source_as_mail(get_source(connection, source_id), data_mode="real")
        assert mail["source_type"] == "wechat" and mail["data_mode"] == "real"
        assert mail["channel_label"] == "班级群"
    finally:
        connection.close()


def test_sync_local_uses_injected_keys_and_requires_real_mode(tmp_path, monkeypatch):
    account, db_dir, keys, plain = _make_account(tmp_path)
    config = _config(account)
    settings = replace(
        load_settings(tmp_path / "base.db"), mode="real", db_path=tmp_path / "real.db"
    )

    def fake_snapshot(wechat_dir, output_dir, keys=None):
        for rel in ("message/message_0.db", "contact/contact.db", "session/session.db"):
            target = Path(output_dir) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(plain / rel, target)
        return {rel: {"integrity": "ok"} for rel in (
            "message/message_0.db", "contact/contact.db", "session/session.db"
        )}

    monkeypatch.setattr("app.wechat_local.snapshot_account", fake_snapshot)
    report = sync_local(
        config, settings, keys=keys, now=datetime.fromtimestamp(BASE_TS + 10, SHANGHAI)
    )
    assert report["group_count"] == 2
    assert report["messages_seen"] == 5 and report["messages_ingested"] == 5
    assert report["snapshot_integrity"] == {
        "message/message_0.db": "ok", "contact/contact.db": "ok", "session/session.db": "ok"
    }
    connection = connect(settings.db_path)
    try:
        rows = connection.execute(
            "SELECT * FROM sources WHERE source_type='wechat'"
        ).fetchall()
        assert len(rows) == 5
        assert {row["folder"] for row in rows} == {GROUP1, GROUP2}
    finally:
        connection.close()
    calls: list[int] = []
    monkeypatch.setattr(
        "app.sync.process_pending",
        lambda conn, limit=200: calls.append(limit) or (0, 0),
    )
    sync_local(
        config,
        settings,
        keys=keys,
        extract=True,
        extract_limit=123,
        now=datetime.fromtimestamp(BASE_TS + 10, SHANGHAI),
    )
    assert calls == [123]
    with pytest.raises(WeChatSourceError, match="real"):
        sync_local(
            config,
            replace(settings, mode="fixture", db_path=tmp_path / "fixture.db"),
            keys=keys,
        )
    with pytest.raises(WeChatSourceError, match="self_wxid"):
        sync_local(
            _config(account, self_wxid="wxid_other"),
            settings,
            keys=keys,
            now=datetime.fromtimestamp(BASE_TS + 10, SHANGHAI),
        )


def test_config_load_accepts_utf8_bom(tmp_path):
    path = tmp_path / "wechat-bom.json"
    path.write_text(json.dumps({
        "enabled": True,
        "wechat_dir": "C:/xwechat_files/wxid_self_abcd/db_storage",
        "self_wxid": SELF_WXID,
    }), encoding="utf-8-sig")
    config = load_config(path)
    assert config.self_wxid == SELF_WXID
    assert config.lookback_hours == 72


def _wal_checksum(data: bytes, state: tuple[int, int] = (0, 0), endian: str = "<") -> tuple[int, int]:
    first, second = state
    for x, y in struct.iter_unpack(endian + "II", data):
        first = (first + x + second) & 0xFFFFFFFF
        second = (second + y + first) & 0xFFFFFFFF
    return first, second


def _make_wal(frames: list[tuple[int, int, bytes]]) -> bytes:
    header = struct.pack(">IIII", 0x377F0682, 3007000, 4096, 0) + b"12345678"
    checksum = _wal_checksum(header[:24])
    output = bytearray(header + struct.pack(">II", *checksum))
    for page_number, commit, page in frames:
        frame_header = struct.pack(">II", page_number, commit) + header[16:24]
        checksum = _wal_checksum(frame_header[:8] + page, checksum)
        output.extend(frame_header + struct.pack(">II", *checksum) + page)
    return bytes(output)


def test_wal_frames_only_committed_prefix_and_checksum_fail():
    wal = _make_wal([
        (1, 0, b"a" * 4096),
        (2, 2, b"b" * 4096),
        (3, 0, b"c" * 4096),
    ])
    frames, database_size = wal_frames(wal)
    assert [page_number for page_number, _ in frames] == [1, 2]
    assert database_size == 2
    bad = bytearray(wal)
    bad[-1] ^= 1
    with pytest.raises(WeChatSourceError, match="checksum"):
        wal_frames(bytes(bad))


def test_zstd_bridge_decodes_local_blob(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    import subprocess

    probe = subprocess.run(
        [node, "-e", "console.log(typeof require('node:zlib').zstdCompressSync)"],
        capture_output=True, text=True,
    )
    if probe.returncode != 0 or probe.stdout.strip() != "function":
        pytest.skip("node 22+ zstd is unavailable")
    compressed = subprocess.run(
        [node, "-e",
         "const z=require('node:zlib');process.stdout.write(z.zstdCompressSync(Buffer.from('微信压缩正文')))"],
        capture_output=True, check=True,
    ).stdout
    from app.wechat_local import _decode_blobs

    assert _decode_blobs([compressed], node)[0] == "微信压缩正文"
