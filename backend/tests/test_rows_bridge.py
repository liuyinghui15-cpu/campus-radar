"""Rows bridge tests: local rows -> existing auto-sync/extraction chain."""

import json

import pytest

from app import rows_bridge
from app.extraction_adapter import reset_extractor, set_extractor


def _row(index, folder="1001@chatroom", body=None):
    return {
        "source_type": "wechat", "account": "wechat-local", "folder": folder,
        "external_id": str(index), "channel_label": "合成群",
        "subject": "", "sent_at": "2026-12-20T10:00:00+08:00", "received_at": None,
        "body_text": body or f"合成 rows 正文 {index}", "links": [], "coverage_note": "rows bridge",
    }


def _config(tmp_path):
    path = tmp_path / "wechat_config.json"
    path.write_text(json.dumps({
        "enabled": True, "wechat_dir": str(tmp_path), "self_wxid": "wxid_synthetic",
        "lookback_hours": 72, "poster_ocr_conversations": [], "node": "node",
    }), encoding="utf-8")
    return path


def test_load_rows_applies_explicit_scope_and_reports_without_bodies(tmp_path):
    path = tmp_path / "rows.json"
    rows = [_row(1), _row(2, "2002@chatroom")]
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    scoped, report, rooms = rows_bridge.load_rows("wechat", path, ["1001@chatroom"])
    assert [row["external_id"] for row in scoped] == ["1"]
    assert report == {"rows_seen": 2, "rows_in_scope": 1, "groups": 1}
    assert rooms == {"1001@chatroom": "合成群"}
    assert "合成 rows 正文" not in json.dumps(report, ensure_ascii=False)


def test_load_rows_b1_b2_scope_validation(tmp_path):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps([_row(1)], ensure_ascii=False), encoding="utf-8")
    with pytest.raises(rows_bridge.AutoSourceError) as exc:
        rows_bridge.load_rows("wechat", path, [])
    assert exc.value.code == "SCOPE_REQUIRED"
    with pytest.raises(rows_bridge.AutoSourceError) as exc:
        rows_bridge.load_rows("wechat", path, ["wxid_private"])
    assert exc.value.code == "INVALID_SCOPE"
    with pytest.raises(rows_bridge.AutoSourceError) as exc:
        rows_bridge.load_rows("wecom", path, ["group@chatroom"])
    assert exc.value.code == "INVALID_SCOPE"
    rows_bridge.load_rows("wecom", path, ["R:group1"])


def test_config_changes_require_revision_and_reject_running(tmp_path):
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    config = _config(tmp_path)
    rows_bridge._ensure_auto_config(settings, "wechat", config)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["node"] = "node-next"
    config.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(rows_bridge.AutoSourceError) as exc:
        rows_bridge._ensure_auto_config(settings, "wechat", config)
    assert exc.value.code == "AUTO_SOURCE_CHANGED"
    rows_bridge._ensure_auto_config(settings, "wechat", config, revision=1)

    conn = rows_bridge.connect(settings.db_path)
    try:
        rows_bridge.create_run(conn, "real", "wechat-auto")
    finally:
        conn.close()
    data["node"] = "node-while-running"
    config.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(rows_bridge.AutoSourceError) as exc:
        rows_bridge._ensure_auto_config(settings, "wechat", config, revision=2)
    assert exc.value.code == "SYNC_RUNNING"


def test_acceptance_runs_incremental_pause_restart_and_offline(tmp_path):
    first = [_row(1)]
    second = [_row(1, body="合成 rows 正文变更"), _row(2)]
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    first_path.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
    second_path.write_text(json.dumps(second, ensure_ascii=False), encoding="utf-8")
    set_extractor(lambda mail: {"is_activity": False, "events": []})
    try:
        result = rows_bridge.acceptance(
            "wechat", first_path, ["1001@chatroom"], _config(tmp_path),
            next_rows_path=second_path,
        )
    finally:
        reset_extractor()
    steps = {step["step"]: step for step in result["steps"]}
    assert steps["initial"]["status"] == "succeeded"
    assert steps["incremental"]["status"] == "succeeded"
    assert steps["pause"]["status"] == "failed"
    assert steps["pause"]["error"]["code"] == "SYNC_CANCELLED"
    assert steps["restart_recovery"]["error"]["code"] == "SYNC_INTERRUPTED"
    assert steps["offline"]["status"] == "failed"
    assert steps["offline"]["error"]["code"] == "CLIENT_NOT_RUNNING"
    assert steps["offline"]["after_count"] == steps["offline"]["before_count"]
    assert steps["offline_retry"]["status"] == "succeeded"


def test_rows_bridge_run_once_uses_existing_chain(tmp_path):
    rows_path = tmp_path / "rows.json"
    rows_path.write_text(json.dumps([_row(1)], ensure_ascii=False), encoding="utf-8")
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    set_extractor(lambda mail: {"is_activity": False, "events": []})
    try:
        result = rows_bridge.run_once(
            settings, "wechat", rows_path, ["1001@chatroom"], config_path=_config(tmp_path)
        )
        assert result["status"] == "succeeded"
        assert result["sources_seen"] == 1
        assert result["source_count"] == 1
    finally:
        reset_extractor()
