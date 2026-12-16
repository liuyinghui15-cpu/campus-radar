"""WeChat/WeCom local export import (explicit user-provided, not auto-read)."""

from __future__ import annotations

import json

import pytest

from app.db import connect, init_db
from app.sources import SourceInputError, export_message
from app.store import (
    get_source,
    mark_source_success,
    source_as_mail,
    upsert_source_message,
)


def _payload(**overrides):
    data = {
        "container_id": "group-001",
        "external_id": "msg-001",
        "channel_label": "班级群",
        "subject": "",
        "body_text": "课程调整：明天上午的课改到下午。",
        "links": [],
        "sent_at": "2026-12-16T09:00:00+08:00",
        "received_at": "2026-12-16T09:01:00+08:00",
        "coverage_note": "已核对导出范围：仅文本消息。",
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize("source_type,account", [
    ("wechat", "wechat-local"),
    ("wecom", "wecom-local"),
])
def test_export_message_normalizes_user_provided_messages(source_type, account):
    message = export_message(_payload(), source_type, 0)
    assert message["source_type"] == source_type
    assert message["account"] == account
    assert message["folder"] == "group-001"
    assert message["external_id"] == "msg-001"
    assert message["channel_label"] == "班级群"
    assert message["coverage_note"] == "已核对导出范围：仅文本消息。"
    # Defaults are explicit and never claim live/automatic reading.
    default = export_message(
        {"container_id": "c", "external_id": "e", "body_text": "正文"}, source_type, 1
    )
    assert "本地导出" in default["channel_label"]
    assert "not an automatic source read" in default["coverage_note"]


def test_export_message_requires_stable_ids_and_valid_body():
    for missing in ("container_id", "external_id", "body_text"):
        payload = _payload()
        payload.pop(missing)
        with pytest.raises(SourceInputError):
            export_message(payload, "wechat", 0)
    with pytest.raises(SourceInputError, match="unknown fields"):
        export_message(_payload(secret="x"), "wechat", 0)
    with pytest.raises(SourceInputError, match="unsupported"):
        export_message(_payload(), "website", 0)


@pytest.mark.parametrize("source_type", ["wechat", "wecom"])
def test_export_cli_imports_and_dedupes(tmp_path, monkeypatch, capsys, source_type):
    from app import sources as sources_module

    db_path = tmp_path / f"{source_type}.db"
    payload = tmp_path / "export.json"
    payload.write_text(json.dumps({"messages": [_payload()]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    monkeypatch.setenv("CAMPUS_RADAR_DB", str(db_path))
    assert sources_module.main([
        "import", "--source-type", source_type, str(payload)
    ]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ingested"] == 1
    assert output["sources"][0]["source_type"] == source_type

    conn = connect(db_path)
    row = conn.execute("SELECT * FROM sources").fetchone()
    assert row["source_type"] == source_type
    assert row["folder"] == "group-001"
    assert row["external_id"] == "msg-001"
    assert row["channel_label"] == "班级群"
    assert row["synced_at"] is None
    source_id = row["source_id"]
    mark_source_success(conn, source_id, True)
    assert get_source(conn, source_id)["extract_status"] == "succeeded"

    # Same local export again: same source/status, no duplicate row.
    assert sources_module.main([
        "import", "--source-type", source_type, str(payload)
    ]) == 0
    capsys.readouterr()
    same = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
    assert same["extract_status"] == "succeeded"
    assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 1

    # Body change resets only that source to pending.
    changed = _payload(body_text="课程调整：明天上午的课改到晚上。")
    payload.write_text(json.dumps([changed], ensure_ascii=False), encoding="utf-8")
    assert sources_module.main([
        "import", "--source-type", source_type, str(payload)
    ]) == 0
    capsys.readouterr()
    updated = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
    assert updated["extract_status"] == "pending"
    assert updated["body_text"] == "课程调整：明天上午的课改到晚上。"
    assert source_as_mail(updated, data_mode="fixture")["source_type"] == source_type
    conn.close()


def test_export_message_feeds_extraction_contract(tmp_path):
    from app.extraction_adapter import reset_extractor, set_extractor
    from app.sync import process_pending

    conn = connect(tmp_path / "extract.db")
    init_db(conn, "fixture")
    row = upsert_source_message(conn, **export_message(_payload(), "wecom", 0), synced_at=None)
    seen = []
    set_extractor(lambda mail: seen.append(mail) or {
        "schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": [],
    })
    try:
        process_pending(conn)
    finally:
        reset_extractor()
    assert seen and seen[0]["source_id"] == row["source_id"]
    assert seen[0]["source_type"] == "wecom"
    assert seen[0]["data_mode"] == "fixture"
    assert seen[0]["subject"] == ""
    conn.close()
