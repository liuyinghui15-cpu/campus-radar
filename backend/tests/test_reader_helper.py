"""Admin reader helper fail-closed and boundary tests (no real clients/keys)."""

import json

import pytest

from app import reader_helper


def test_status_requires_admin_and_reads_no_config(monkeypatch, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: False)
    result = reader_helper.status("wechat", tmp_path / "missing.json")
    assert result["ready"] is False
    assert result["error"]["code"] == "ADMIN_REQUIRED"


def test_status_with_admin_loads_config_without_reading_sources(monkeypatch, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: True)
    monkeypatch.setattr(reader_helper, "_load_config", lambda source, path: object())
    monkeypatch.setattr(
        reader_helper, "_read_source_rows",
        lambda *args, **kwargs: pytest.fail("status must not read source rows"),
    )
    result = reader_helper.status("wecom", tmp_path / "config.json")
    assert result["ready"] is True and result["requires_admin"] is True


def test_read_fails_closed_for_admin_scope_and_source_boundaries(monkeypatch, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: False)
    with pytest.raises(reader_helper.HelperError) as exc:
        reader_helper.read("wechat", tmp_path / "config.json", ["1001@chatroom"])
    assert exc.value.code == "ADMIN_REQUIRED"

    monkeypatch.setattr(reader_helper, "is_admin", lambda: True)
    monkeypatch.setattr(reader_helper, "_load_config", lambda source, path: object())
    with pytest.raises(reader_helper.HelperError) as exc:
        reader_helper.read("wechat", tmp_path / "config.json", None)
    assert exc.value.code == "SCOPE_REQUIRED"
    with pytest.raises(reader_helper.HelperError) as exc:
        reader_helper.read("wechat", tmp_path / "config.json", ["wxid_private"])
    assert exc.value.code == "INVALID_SCOPE"
    with pytest.raises(reader_helper.HelperError) as exc:
        reader_helper.read("wecom", tmp_path / "config.json", ["S:private"])
    assert exc.value.code == "INVALID_SCOPE"


def test_read_returns_only_report_and_optional_private_rows(monkeypatch, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: True)
    monkeypatch.setattr(reader_helper, "_load_config", lambda source, path: object())
    rows = [{"source_type": "wechat", "folder": "1001@chatroom", "external_id": "1",
             "body_text": "synthetic body"}]
    monkeypatch.setattr(
        reader_helper, "_read_source_rows",
        lambda source, config, folders: (rows, {"messages_seen": 1}, {"1001@chatroom": "合成群"}),
    )
    result = reader_helper.read("wechat", tmp_path / "config.json", ["1001@chatroom"])
    assert result["report"] == {"messages_seen": 1}
    assert result["audit"]["scope_count"] == 1
    assert len(result["audit"]["scope_hashes"]) == 1
    assert "scope" not in result and "rooms" not in result
    assert "1001@chatroom" not in json.dumps(result, ensure_ascii=False)
    assert "synthetic body" not in json.dumps(result, ensure_ascii=False)
    assert "rows" not in result
    output = tmp_path / "rows-private.json"
    result = reader_helper.read(
        "wechat", tmp_path / "config.json", ["1001@chatroom"], rows_out=output
    )
    assert result["rows_written"] == 1 and output.is_file()
    assert json.loads(output.read_text(encoding="utf-8"))[0]["body_text"] == "synthetic body"


def test_cli_returns_structured_failure_without_admin(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: False)
    code = reader_helper.main([
        "read", "--source", "wechat", "--config", str(tmp_path / "config.json"),
        "--allowed-folder", "1001@chatroom",
    ])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "ADMIN_REQUIRED"


def test_cli_rows_output_write_failure_is_structured(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(reader_helper, "is_admin", lambda: True)
    monkeypatch.setattr(reader_helper, "_load_config", lambda source, path: object())
    monkeypatch.setattr(
        reader_helper, "_read_source_rows",
        lambda source, config, folders: ([{"body_text": "synthetic"}], {"messages_seen": 1}, {}),
    )
    missing_parent = tmp_path / "missing" / "rows.json"
    code = reader_helper.main([
        "read", "--source", "wechat", "--config", str(tmp_path / "config.json"),
        "--allowed-folder", "1001@chatroom", "--rows-out", str(missing_parent),
    ])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "OUTPUT_WRITE_FAILED"
    assert "synthetic" not in json.dumps(payload, ensure_ascii=False)
