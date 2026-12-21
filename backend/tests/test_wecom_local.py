"""B1 local WeCom adapter: read-only snapshots, text parsing and SourceMessage."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import struct
from datetime import datetime
from pathlib import Path

import pytest

from app.db import SHANGHAI, connect, init_db
from app.sources import SourceInputError, WECOM_ACCOUNT
from app.store import get_source, mark_source_success, source_as_mail
from app.wecom_local import (
    WeComConfig,
    WeComSourceError,
    _parse_powershell_pids,
    _parse_tasklist_wecom_pids,
    build_source_messages,
    config_from_dict,
    decode_content,
    enrich_wecom_images,
    extract_messages,
    format_annotation,
    ingest_source_rows,
    load_config,
    snapshot_database,
    validate_identity,
    wal_checksum,
    wal_frames,
    wecom_image_candidates,
    wecom_process_ids,
)

SELF_ID = "9000000001"
CORP_ID = "9000000002"
CORP_NAME = "Example University"
BASE_TS = 1_790_000_000
TEXT_HASH = "0123456789abcdef0123456789abcdef"


def _vi(value: int) -> bytes:
    out = bytearray()
    while value > 127:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def _field(number: int, payload: bytes) -> bytes:
    return _vi((number << 3) | 2) + _vi(len(payload)) + payload


def _text_payload(text: str) -> bytes:
    return _field(1, b"\x08\x00" + _field(2, _field(1, text.encode("utf-8"))))


def _wal(frames: list[tuple[int, int, bytes]]) -> bytes:
    header = struct.pack(">IIII", 0x377F0682, 3007000, 4096, 0) + b"abcdefgh"
    state = wal_checksum(header)
    body = header + struct.pack(">II", *state)
    for page, commit, data in frames:
        frame = struct.pack(">II", page, commit) + b"abcdefgh"
        state = wal_checksum(frame[:8] + data, state)
        body += frame + struct.pack(">II", *state) + data
    return body


def _config(account_dir: Path, **overrides) -> WeComConfig:
    values = {
        "account_dir": account_dir,
        "expected_self_id": SELF_ID,
        "expected_corp_id": CORP_ID,
        "expected_corp_name": CORP_NAME,
        "poster_ocr_conversations": (),
    }
    values.update(overrides)
    return WeComConfig(**values)


def _make_snapshot(tmp_path: Path, *, corp_name: str = CORP_NAME) -> tuple[Path, Path]:
    account_dir = tmp_path / SELF_ID
    account_dir.mkdir()
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()

    user_db = sqlite3.connect(snapshot / "user.db")
    user_db.executescript(
        "CREATE TABLE user_table(id TEXT, name TEXT, corp_id TEXT);"
    )
    user_db.execute("INSERT INTO user_table VALUES (?,?,?)", (SELF_ID, "我", CORP_ID))
    user_db.commit()
    user_db.close()

    company_db = sqlite3.connect(snapshot / "company.db")
    company_db.executescript(
        "CREATE TABLE external_company_table_v2(corpany_id TEXT, name TEXT);"
        "CREATE TABLE self_corp_list_table(corpany_id TEXT);"
    )
    company_db.execute(
        "INSERT INTO external_company_table_v2 VALUES (?,?)", (CORP_ID, corp_name)
    )
    company_db.execute("INSERT INTO self_corp_list_table VALUES (?)", (CORP_ID,))
    company_db.commit()
    company_db.close()

    session_db = sqlite3.connect(snapshot / "session.db")
    session_db.execute("CREATE TABLE conversation_table(id TEXT, name TEXT)")
    session_db.executemany(
        "INSERT INTO conversation_table VALUES (?,?)",
        [
            ("R:group1", "班级通知群"),
            ("R:group2", "第二通知群"),
            ("S:private", "私聊"),
            ("O:app", "智能助手"),
        ],
    )
    session_db.commit()
    session_db.close()

    message_db = sqlite3.connect(snapshot / "message.db")
    message_db.execute(
        "CREATE TABLE message_table(message_id TEXT, server_id TEXT, sender_id TEXT, "
        "conversation_id TEXT, content_type INTEGER, send_time INTEGER, content BLOB)"
    )
    message_db.execute(
        "CREATE TABLE message_small_table(message_id TEXT, server_id TEXT, sender_id TEXT, "
        "conversation_id TEXT, content_type INTEGER, send_time INTEGER, content BLOB)"
    )
    message_db.executemany(
        "INSERT INTO message_table VALUES (?,?,?,?,?,?,?)",
        [
            ("m1", "2001", "u1", "R:group1", 0, BASE_TS, _text_payload("请提交作业")),
            ("m2", "", "u1", "R:group2", 2, BASE_TS + 1, _text_payload("第二群通知")),
            ("m3", "2003", "u2", "S:private", 0, BASE_TS + 2, _text_payload("私聊内容")),
            ("m4", "2004", "u2", "O:app", 0, BASE_TS + 3, _text_payload("智能助手内容")),
            ("m5", "2005", "u2", "R:group1", 4, BASE_TS + 4, b"opaque-image"),
        ],
    )
    message_db.execute(
        "INSERT INTO message_small_table VALUES (?,?,?,?,?,?,?)",
        ("sm1", "", "u1", "R:group1", 0, BASE_TS + 5, _text_payload("小表消息")),
    )
    message_db.commit()
    message_db.close()
    return account_dir, snapshot


def test_decode_content_handles_text_and_media_boundaries():
    assert decode_content(_text_payload("请在周一提交作业🙂\nhttp://example.test/a"), 0) == (
        "请在周一提交作业🙂\nhttp://example.test/a", "protobuf-text"
    )
    assert decode_content(_text_payload("x" * 79), 2)[0] == "x" * 79
    text, status = decode_content(_text_payload("do something"), 4)
    assert status == "unsupported" and "非文本" in text
    assert decode_content(b"\xff", 0)[1] == "decode-failed"


def test_wal_only_replays_committed_frames_and_checks_checksum():
    frames, size = wal_frames(_wal([(1, 1, b"a" * 4096), (2, 0, b"b" * 4096)]))
    assert len(frames) == 1 and size == 1
    bad = bytearray(_wal([(1, 1, b"a" * 4096)]))
    bad[-1] ^= 1
    with pytest.raises(WeComSourceError):
        wal_frames(bytes(bad))


def test_snapshot_decrypts_copy_without_modifying_source(tmp_path):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    source = tmp_path / "encrypted.db"
    plain = tmp_path / "plain.db"
    connection = sqlite3.connect(plain)
    connection.execute("create table test(id integer)")
    connection.execute("insert into test values (7)")
    connection.commit()
    connection.close()
    raw = plain.read_bytes().ljust(4096, b"\0")
    key = b"1234567890abcdef"
    from app.wecom_local import iv

    encrypted = bytearray()
    for offset in range(0, len(raw), 4096):
        page_number = offset // 4096 + 1
        page = raw[offset:offset + 4096]
        page_key = hashlib.md5(key + struct.pack("<I", page_number) + b"sAlT").digest()
        encryptor = Cipher(algorithms.AES(page_key), modes.CBC(iv(page_number))).encryptor()
        if page_number == 1:
            cipher = encryptor.update(page[16:]) + encryptor.finalize()
            page_out = bytearray(4096)
            page_out[:8] = b"xxxxxxxx"
            page_out[8:16] = cipher[:8]
            page_out[16:24] = page[16:24]
            page_out[24:] = cipher[8:]
        else:
            page_out = encryptor.update(page) + encryptor.finalize()
        encrypted.extend(page_out)
    source.write_bytes(encrypted)
    output = tmp_path / "out.db"
    report = snapshot_database(source, output, key)
    assert source.read_bytes() == bytes(encrypted)
    assert output.read_bytes() == raw
    assert report["integrity"] == "ok"


def test_identity_validation_checks_fixed_account_and_corporation(tmp_path):
    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir)
    validate_identity(snapshot, config)
    with pytest.raises(WeComSourceError, match="corporation identity"):
        validate_identity(snapshot, _config(account_dir, expected_corp_name="Other"))
    with pytest.raises(WeComSourceError, match="account directory"):
        validate_identity(snapshot, _config(account_dir, expected_self_id="9000000099"))


def test_extract_only_r_group_conversations_and_decodes_text(tmp_path):
    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir)
    messages, stats, latest, rooms = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10
    )
    folders = {message["folder"] for message in messages}
    assert folders == {"R:group1", "R:group2"}
    assert "S:private" not in folders and "O:app" not in folders
    assert {message["external_id"] for message in messages} == {
        "s2001", "message_table:m2", "s2005", "message_small_table:sm1"
    }
    assert all(message["channel_label"] in ("班级通知群", "第二通知群") for message in messages)
    assert all(message["sent_at"].endswith("+08:00") for message in messages)
    assert stats["protobuf-text"] == 3 and stats["unsupported"] == 1
    assert latest == BASE_TS + 4
    assert rooms["R:group1"] == "班级通知群"

    allowed = _config(account_dir, allowed_conversations=("R:group1",))
    scoped, _, _, scoped_rooms = extract_messages(snapshot, allowed, BASE_TS - 10, BASE_TS + 10)
    assert scoped_rooms == {"R:group1": "班级通知群"}
    assert {message["folder"] for message in scoped} == {"R:group1"}
    scoped, _, _, scoped_rooms = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10, allowed_folders=["R:group1"]
    )
    assert scoped_rooms == {"R:group1": "班级通知群"}
    assert {message["folder"] for message in scoped} == {"R:group1"}
    empty, _, _, empty_rooms = extract_messages(
        snapshot, config, BASE_TS - 10, BASE_TS + 10, allowed_folders=[]
    )
    assert empty == [] and empty_rooms == {}


def test_extract_respects_time_window_and_config_bounds(tmp_path):
    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir)
    messages, _, _, _ = extract_messages(snapshot, config, BASE_TS + 1, BASE_TS + 5)
    assert {message["external_id"] for message in messages} == {
        "message_table:m2", "s2005", "message_small_table:sm1"
    }
    base = {
        "enabled": True, "groups_only": True, "account_dir": "C:/wecom/9000000001",
        "expected_self_id": SELF_ID, "expected_corp_id": CORP_ID,
        "expected_corp_name": CORP_NAME,
    }
    assert config_from_dict({**base, "lookback_hours": 72}).lookback_hours == 72
    with pytest.raises(SourceInputError, match="lookback_hours"):
        config_from_dict({**base, "lookback_hours": 0})
    with pytest.raises(SourceInputError, match="lookback_hours"):
        config_from_dict({**base, "lookback_hours": 721})


def test_build_sources_and_ingest_contract(tmp_path):
    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir)
    messages, _, _, _ = extract_messages(snapshot, config, BASE_TS - 10, BASE_TS + 10)
    rows, stats = build_source_messages(messages, config)
    assert stats["text"] == 3 and stats["skipped_unsupported"] == 1
    assert all(row["source_type"] == "wecom" and row["account"] == WECOM_ACCOUNT for row in rows)
    assert all(row["channel_label"] and row["folder"].startswith("R:") for row in rows)
    assert all("密钥仅内存" in row["coverage_note"] for row in rows)

    connection = connect(tmp_path / "real.db")
    init_db(connection, "real")
    try:
        assert ingest_source_rows(connection, rows[:1]) == 1
        row = connection.execute("SELECT * FROM sources").fetchone()
        source_id = row["source_id"]
        assert row["source_type"] == "wecom" and row["folder"] == "R:group1"
        assert row["external_id"] == "s2001" and row["channel_label"] == "班级通知群"
        assert row["subject"] == "" and "请提交作业" in row["body_text"]
        mark_source_success(connection, source_id, False)
        ingest_source_rows(connection, rows[:1])
        assert get_source(connection, source_id)["extract_status"] == "not_activity"
        changed = {**rows[0], "body_text": "请提交作业，时间改为周三"}
        ingest_source_rows(connection, [changed])
        assert get_source(connection, source_id)["extract_status"] == "pending"
        mail = source_as_mail(get_source(connection, source_id), data_mode="real")
        assert mail["source_type"] == "wecom" and mail["data_mode"] == "real"
        assert mail["channel_label"] == "班级通知群" and mail["external_id"] == "s2001"
    finally:
        connection.close()


def test_ocr_candidates_are_explicit_local_only_and_annotation_marks_review(tmp_path):
    account_dir = tmp_path / SELF_ID
    image_dir = account_dir / "Cache" / "Image" / "abc"
    image_dir.mkdir(parents=True)
    image = image_dir / f"{TEXT_HASH}.jpg"
    image.write_bytes(b"not-an-image")
    raw = f"<img src=\"{TEXT_HASH}.jpg\">".encode()
    assert wecom_image_candidates(account_dir, raw) == [image]
    assert wecom_image_candidates(account_dir, b"no image ref") == []

    annotation = format_annotation({"poster_text": "明天下午三点开会"})
    assert "本机识别，需人工核对" in annotation and "明天下午三点开会" in annotation

    config = _config(account_dir, poster_ocr_conversations=("*",))
    ocr_message = {
        "external_id": "s2001", "folder": "R:group1", "channel_label": "班级通知群",
        "decode_status": "unsupported", "poster_text": "明天下午三点开会",
    }
    rows, stats = build_source_messages([ocr_message], config)
    assert stats["ocr"] == 1 and len(rows) == 1
    assert "本机识别，需人工核对" in rows[0]["body_text"]
    assert "本机识别，需人工核对" in rows[0]["coverage_note"] or "OCR" in rows[0]["coverage_note"]


def test_enrich_images_uses_mock_ocr_and_never_persists_raw(tmp_path, monkeypatch):
    account_dir = tmp_path / SELF_ID
    image_dir = account_dir / "Cache" / "Image" / "abc"
    image_dir.mkdir(parents=True)
    (image_dir / f"{TEXT_HASH}.jpg").write_bytes(b"not-an-image")
    message = {
        "external_id": "s2001", "folder": "R:group1", "channel_label": "班级通知群",
        "decode_status": "unsupported", "_raw_media": f"{TEXT_HASH}.jpg".encode(),
    }
    monkeypatch.setattr(
        "app.wecom_local.recognize_path_map",
        lambda paths: {key: {"status": "recognized", "text": "海报内容示例"} for key in paths},
    )
    enrich_wecom_images([message], account_dir, ("*",))
    assert message["poster_status"] == "recognized"
    assert message["poster_text"] == "海报内容示例"
    assert "_raw_media" not in message
    rows, stats = build_source_messages([message], _config(account_dir))
    assert stats["ocr"] == 1 and "本机识别，需人工核对" in rows[0]["body_text"]


def test_process_detection_falls_back_to_powershell_when_tasklist_misses_main(monkeypatch):
    from types import SimpleNamespace

    assert _parse_tasklist_wecom_pids(
        '"WXWorkWeb.exe","1","Console","1","1 K"\n"WXWork.exe","42","Console","1","2 K"\n'
    ) == [42]
    assert _parse_powershell_pids("123\r\n456\r\n") == [123, 456]

    calls: list[str] = []

    def fake_run(command, **kwargs):
        calls.append(command[0])
        if command[0] == "tasklist":
            return SimpleNamespace(returncode=0, stdout='"WXWorkWeb.exe","1","Console","1","1 K"\n')
        return SimpleNamespace(returncode=0, stdout="123\n456\n")

    monkeypatch.setattr("app.wecom_local.subprocess.run", fake_run)
    assert wecom_process_ids() == [123, 456]
    assert calls == ["tasklist", "powershell.exe"]


def test_process_detection_prefers_tasklist_and_handles_none(monkeypatch):
    from types import SimpleNamespace

    calls: list[str] = []

    def found(command, **kwargs):
        calls.append(command[0])
        return SimpleNamespace(returncode=0, stdout='"WXWork.exe","42","Console","1","2 K"\n')

    monkeypatch.setattr("app.wecom_local.subprocess.run", found)
    assert wecom_process_ids() == [42]
    assert calls == ["tasklist"]

    def missing(command, **kwargs):
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr("app.wecom_local.subprocess.run", missing)
    monkeypatch.setattr("app.wecom_local._enum_wxwork_pids", lambda: [])
    assert wecom_process_ids() == []


def test_config_load_accepts_utf8_bom(tmp_path):
    path = tmp_path / "wecom-bom.json"
    path.write_text(json.dumps({
        "enabled": True,
        "groups_only": True,
        "account_dir": "C:/WXWork/9000000001",
        "expected_self_id": SELF_ID,
        "expected_corp_id": CORP_ID,
        "expected_corp_name": CORP_NAME,
    }, ensure_ascii=False), encoding="utf-8-sig")
    config = load_config(path)
    assert config.expected_self_id == SELF_ID
    assert config.expected_corp_name == CORP_NAME


def test_process_detection_uses_enumprocesses_after_subprocess_fallbacks_fail(monkeypatch):
    def failed(command, **kwargs):
        raise OSError("subprocess unavailable")

    monkeypatch.setattr("app.wecom_local.subprocess.run", failed)
    monkeypatch.setattr("app.wecom_local._enum_wxwork_pids", lambda: [555])
    assert wecom_process_ids() == [555]


def test_process_detection_handles_command_errors_and_missing_tools(monkeypatch):
    from types import SimpleNamespace

    def tasklist_fails(command, **kwargs):
        if command[0] == "tasklist":
            raise OSError("tasklist unavailable")
        return SimpleNamespace(returncode=0, stdout="77\n")

    monkeypatch.setattr("app.wecom_local.subprocess.run", tasklist_fails)
    assert wecom_process_ids() == [77]

    def everything_fails(command, **kwargs):
        raise OSError("not available")

    monkeypatch.setattr("app.wecom_local.subprocess.run", everything_fails)
    monkeypatch.setattr("app.wecom_local._enum_wxwork_pids", lambda: [])
    assert wecom_process_ids() == []


def test_config_rejects_private_chats_disabled_and_invalid_scope():
    base = {
        "enabled": True, "groups_only": True, "account_dir": "C:/wecom/9000000001",
        "expected_self_id": SELF_ID, "expected_corp_id": CORP_ID,
        "expected_corp_name": CORP_NAME, "allowed_conversations": [],
    }
    config = config_from_dict(base)
    assert config.poster_ocr_conversations == ("*",)
    with pytest.raises(SourceInputError, match="groups_only"):
        config_from_dict({**base, "groups_only": False})
    with pytest.raises(SourceInputError, match="disabled"):
        config_from_dict({**base, "enabled": False})
    with pytest.raises(SourceInputError, match="R:"):
        config_from_dict({**base, "allowed_conversations": ["S:private"]})


def test_sync_local_uses_temporary_snapshot_and_requires_real_mode(tmp_path, monkeypatch):
    from dataclasses import replace
    import shutil

    from app.config import load_settings
    from app.wecom_local import sync_local

    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir)
    settings = replace(load_settings(tmp_path / "base.db"), mode="real", db_path=tmp_path / "real.db")

    def fake_snapshot(account: Path, output: str):
        for name in ("user", "company", "session", "message"):
            shutil.copyfile(snapshot / f"{name}.db", Path(output) / f"{name}.db")
        return {name: {"integrity": "ok"} for name in ("company", "user", "session", "message")}

    report = sync_local(
        config, settings, snapshot_fn=fake_snapshot,
        now=datetime.fromtimestamp(BASE_TS + 10, SHANGHAI),
    )
    assert report["messages_seen"] == 4 and report["messages_ingested"] == 3
    assert report["ingest_stats"]["text"] == 3
    assert report["snapshot_integrity"] == {
        "company": "ok", "user": "ok", "session": "ok", "message": "ok"
    }
    connection = connect(settings.db_path)
    try:
        rows = connection.execute("SELECT * FROM sources WHERE source_type='wecom'").fetchall()
        assert len(rows) == 3
        assert {row["folder"] for row in rows} == {"R:group1", "R:group2"}
        assert all(row["extract_status"] == "pending" for row in rows)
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
        snapshot_fn=fake_snapshot,
        extract=True,
        extract_limit=123,
        now=datetime.fromtimestamp(BASE_TS + 10, SHANGHAI),
    )
    assert calls == [123]
    with pytest.raises(WeComSourceError, match="real"):
        sync_local(
            config,
            replace(settings, mode="fixture", db_path=tmp_path / "fixture.db"),
            snapshot_fn=fake_snapshot,
        )


def test_sync_identity_failure_does_not_create_or_write_database(tmp_path):
    from dataclasses import replace
    import shutil

    from app.config import load_settings
    from app.wecom_local import sync_local

    account_dir, snapshot = _make_snapshot(tmp_path)
    config = _config(account_dir, expected_corp_name="Other corporation")
    settings = replace(
        load_settings(tmp_path / "base.db"), mode="real", db_path=tmp_path / "real.db"
    )

    def fake_snapshot(account: Path, output: str):
        for name in ("user", "company", "session", "message"):
            shutil.copyfile(snapshot / f"{name}.db", Path(output) / f"{name}.db")
        return {name: {"integrity": "ok"} for name in ("company", "user", "session", "message")}

    with pytest.raises(WeComSourceError, match="corporation identity"):
        sync_local(config, settings, snapshot_fn=fake_snapshot)
    assert not settings.db_path.exists()
