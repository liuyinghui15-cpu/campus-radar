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


def test_wait_for_run_timeout_returns_timed_out_without_raising(tmp_path):
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    conn = rows_bridge.connect(settings.db_path)
    try:
        rows_bridge.init_db(conn, settings.mode)
        job_id = rows_bridge.create_run(conn, "real", "wechat-auto")
    finally:
        conn.close()
    result = rows_bridge.wait_for_run(settings, "wechat", job_id, timeout=0.01)
    assert result["status"] == "timed_out"
    assert result["run_status"] == "running"
    assert result["job_id"] == job_id
    assert result["timeout_seconds"] == 0.01


def test_run_once_timeout_requests_stop(monkeypatch, tmp_path):
    rows_path = tmp_path / "rows.json"
    rows_path.write_text(json.dumps([_row(1)], ensure_ascii=False), encoding="utf-8")
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    monkeypatch.setattr(rows_bridge, "_ensure_auto_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(rows_bridge, "start_sync", lambda settings, source: "job-timeout")
    monkeypatch.setattr(
        rows_bridge, "wait_for_run",
        lambda settings, source, job_id, timeout=None: {
            "status": "timed_out", "run_status": "running", "job_id": job_id,
            "timeout_seconds": timeout, "sources_seen": 0,
            "items_written": 0, "source_count": 0,
        },
    )
    stopped = []
    monkeypatch.setattr(
        rows_bridge, "stop_auto_sync",
        lambda settings, source, job_id: stopped.append((source, job_id)),
    )
    result = rows_bridge.run_once(
        settings, "wechat", rows_path, ["1001@chatroom"], timeout=0.01
    )
    assert result["status"] == "timed_out"
    assert result["stop_requested"] is True
    assert stopped == [("wechat", "job-timeout")]


def test_run_once_reports_active_run_instead_of_failed(tmp_path):
    rows_path = tmp_path / "rows.json"
    rows_path.write_text(json.dumps([_row(1)], ensure_ascii=False), encoding="utf-8")
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    conn = rows_bridge.connect(settings.db_path)
    try:
        rows_bridge.init_db(conn, settings.mode)
        active_id = rows_bridge.create_run(conn, "real", "wechat-auto")
    finally:
        conn.close()
    result = rows_bridge.run_once(
        settings, "wechat", rows_path, ["1001@chatroom"], config_path=_config(tmp_path)
    )
    assert result["status"] == "running"
    assert result["job_id"] == active_id
    assert result["error"]["code"] == "SYNC_RUNNING"
    assert result["run_status"] == "running"


def test_recover_orphaned_run_allows_retry(tmp_path):
    rows_path = tmp_path / "rows.json"
    rows_path.write_text(json.dumps([_row(1)], ensure_ascii=False), encoding="utf-8")
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    conn = rows_bridge.connect(settings.db_path)
    try:
        rows_bridge.init_db(conn, settings.mode)
        orphaned = rows_bridge.create_run(conn, "real", "wechat-auto")
    finally:
        conn.close()
    recovered = rows_bridge.recover(settings, "wechat")
    assert recovered["status"] == "recovered"
    assert recovered["recovered"] == 1
    assert recovered["previous_job_id"] == orphaned
    set_extractor(lambda mail: {"is_activity": False, "events": []})
    try:
        result = rows_bridge.run_once(
            settings, "wechat", rows_path, ["1001@chatroom"], config_path=_config(tmp_path)
        )
        assert result["status"] == "succeeded"
        assert result["source_count"] == 1
    finally:
        reset_extractor()


def test_recover_only_marks_selected_auto_connection_interrupted(tmp_path):
    settings = rows_bridge._settings(tmp_path / "bridge.db")
    conn = rows_bridge.connect(settings.db_path)
    try:
        rows_bridge.init_db(conn, settings.mode)
        wechat_id = rows_bridge.create_run(conn, "real", "wechat-auto")
        other_id = rows_bridge.create_run(conn, "real", "email-primary")
    finally:
        conn.close()

    result = rows_bridge.recover(settings, "wechat")

    conn = rows_bridge.connect(settings.db_path)
    try:
        wechat = conn.execute("SELECT status, error_code FROM sync_runs WHERE id=?", (wechat_id,)).fetchone()
        other = conn.execute("SELECT status, error_code FROM sync_runs WHERE id=?", (other_id,)).fetchone()
    finally:
        conn.close()
    assert result["status"] == "recovered"
    assert result["recovered"] == 1
    assert wechat["status"] == "failed"
    assert wechat["error_code"] == "SYNC_INTERRUPTED"
    assert other["status"] == "running"
    assert other["error_code"] is None


def test_cli_timeout_returns_nonzero_exit_code(monkeypatch, tmp_path):
    monkeypatch.setattr(rows_bridge, "_settings", lambda _path: object())
    monkeypatch.setattr(
        rows_bridge, "run_once",
        lambda *args, **kwargs: {"status": "timed_out", "run_status": "running"},
    )
    code = rows_bridge.main([
        "run", "--source", "wechat", "--rows", str(tmp_path / "rows.json"),
        "--db", str(tmp_path / "bridge.db"), "--timeout", "0.1",
        "--allowed-folder", "1001@chatroom",
    ])
    assert code == 2


def test_cli_run_dispatches_only_to_run_once(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(rows_bridge, "_settings", lambda _path: object())
    monkeypatch.setattr(
        rows_bridge, "run_once",
        lambda *args, **kwargs: calls.append("run") or {
            "status": "succeeded", "sources_seen": 0, "items_written": 0,
            "source_count": 0,
        },
    )
    monkeypatch.setattr(
        rows_bridge, "acceptance",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("run must not call acceptance")),
    )
    code = rows_bridge.main([
        "run", "--source", "wechat", "--rows", str(tmp_path / "rows.json"),
        "--db", str(tmp_path / "bridge.db"), "--allowed-folder", "1001@chatroom",
    ])
    assert code == 0
    assert calls == ["run"]


def test_cli_recover_dispatches_only_to_recover(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(rows_bridge, "_settings", lambda _path: object())
    monkeypatch.setattr(
        rows_bridge, "recover",
        lambda _settings, source: calls.append(("recover", source)) or {
            "source": source, "status": "recovered", "recovered": 1,
        },
    )
    monkeypatch.setattr(
        rows_bridge, "run_once",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("recover must not call run")),
    )
    code = rows_bridge.main([
        "recover", "--source", "wechat", "--db", str(tmp_path / "bridge.db"),
    ])
    assert code == 0
    assert calls == [("recover", "wechat")]


def test_cli_acceptance_dispatches_only_to_acceptance(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        rows_bridge, "acceptance",
        lambda source, rows, allowed, config, *, next_rows_path=None: calls.append("acceptance") or {
            "source": source, "status": "succeeded", "steps": [],
        },
    )
    monkeypatch.setattr(
        rows_bridge, "run_once",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("acceptance must not call run")),
    )
    monkeypatch.setattr(
        rows_bridge, "recover",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("acceptance must not call recover")),
    )
    code = rows_bridge.main([
        "acceptance", "--source", "wechat", "--rows", str(tmp_path / "rows.json"),
        "--config", str(tmp_path / "config.json"), "--allowed-folder", "1001@chatroom",
    ])
    assert code == 0
    assert calls == ["acceptance"]
