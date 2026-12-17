"""Multi-source storage, website/manual adapters and migration."""

from __future__ import annotations

import copy
import html
import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, init_db
from app.fixtures import seed
from app.main import create_app
from app.source_migration import backup_before_multisource_upgrade
from app.sources import (
    SourceInputError,
    fetch_website,
    manual_message,
    parse_html,
    source_id_for_message,
)
from app.store import (
    get_source,
    mark_source_success,
    source_as_mail,
    upsert_source,
    upsert_source_message,
)


def _message(**overrides):
    base = {
        "source_type": "website",
        "account": "website-public",
        "folder": "example.invalid",
        "external_id": "https://example.invalid/open-day",
        "channel_label": "example.invalid",
        "subject": "开放日",
        "sent_at": None,
        "received_at": None,
        "body_text": "校园开放日于2026年12月20日举行。",
        "links": ["https://example.invalid/register"],
        "coverage_note": "Public page visible text only.",
    }
    base.update(overrides)
    return base


def test_old_sources_schema_migrates_with_backup_and_fk_preserved(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
        CREATE TABLE sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL UNIQUE,
            account TEXT NOT NULL,
            folder TEXT NOT NULL,
            uidvalidity INTEGER NOT NULL,
            uid INTEGER NOT NULL,
            subject TEXT NOT NULL,
            sent_at TEXT,
            received_at TEXT,
            body_text TEXT NOT NULL,
            links_json TEXT NOT NULL DEFAULT '[]',
            imported_at TEXT NOT NULL,
            extract_status TEXT NOT NULL DEFAULT 'pending',
            extract_error TEXT,
            extracted_at TEXT,
            UNIQUE (account, folder, uidvalidity, uid)
        );
        CREATE TABLE events (id TEXT PRIMARY KEY);
        CREATE TABLE event_sources (
            event_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            FOREIGN KEY (source_id) REFERENCES sources (source_id) ON DELETE CASCADE
        );
    """)
    conn.execute(
        "INSERT INTO sources (source_id, account, folder, uidvalidity, uid, subject, "
        "sent_at, received_at, body_text, links_json, imported_at, extract_status) "
        "VALUES ('src_legacy', 'legacy@example.com', 'INBOX', 7, 9, '旧邮件', "
        "'2026-12-01T09:00:00+08:00', '2026-12-01T09:01:00+08:00', '旧正文', "
        "'[\"https://example.invalid/a\"]', '2026-12-01T09:02:00+08:00', 'succeeded')"
    )
    conn.execute("INSERT INTO events (id) VALUES ('event-legacy')")
    conn.execute("INSERT INTO event_sources (event_id, source_id) VALUES ('event-legacy', 'src_legacy')")
    conn.commit()

    target = backup_before_multisource_upgrade(conn)
    assert target is not None and target.exists()
    row = conn.execute("SELECT * FROM sources").fetchone()
    assert row["source_id"] == "src_legacy"
    assert row["source_type"] == "email"
    assert row["external_id"] == "7:9"
    assert row["channel_label"] == "邮箱/INBOX"
    assert row["subject"] == "旧邮件" and row["body_text"] == "旧正文"
    assert row["extract_status"] == "succeeded"
    assert row["content_hash"]
    assert conn.execute("SELECT count(*) FROM event_sources").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert backup_before_multisource_upgrade(conn) is None
    conn.close()


def test_source_id_email_compatibility_and_generic_ids():
    from app.store import source_id_for

    assert source_id_for("a@example.com", "INBOX", 1, 2) == source_id_for_message(
        "email", "a@example.com", "INBOX", "1:2", uidvalidity=1, uid=2
    )
    website = source_id_for_message("website", "website-public", "example.invalid", "https://example.invalid/a")
    manual = source_id_for_message("manual", "manual-local", "manual", "m-1")
    assert website.startswith("src_") and manual.startswith("src_")
    assert website != manual


def test_website_parse_excludes_scripts_and_resolves_links(tmp_path):
    page = tmp_path / "page.html"
    page.write_text("""
        <html><head><meta charset="utf-8"><title>开放日通知</title>
        <script>alert("secret-script")</script><style>.x{color:red}</style></head>
        <body><h1>开放日</h1><p>校园开放日于2026年12月20日举行。
        <a href="/register">报名</a><a href="mailto:x@example.invalid">邮件</a>
        <a href="javascript:void(0)">脚本</a></p><div>报名截止12月18日。</div></body></html>
    """, encoding="utf-8")
    title, body, links = parse_html(page.read_text(encoding="utf-8"), "https://example.invalid/notice")
    assert title == "开放日通知"
    assert "校园开放日" in body and "报名截止12月18日" in body
    assert "secret-script" not in body and "color:red" not in body
    assert links == ["https://example.invalid/register"]


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        return


@contextmanager
def _serve(directory):
    handler = lambda *args, **kwargs: _QuietHandler(*args, directory=str(directory), **kwargs)  # noqa: E731
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_fetch_website_local_http(tmp_path):
    (tmp_path / "page.html").write_text(
        '<html><head><meta charset="utf-8"><title>本地开放日</title></head>'
        '<body><p>页面正文内容。</p><script>bad()</script>'
        '<a href="/register">报名入口</a></body></html>',
        encoding="utf-8",
    )
    with _serve(tmp_path) as base:
        message = fetch_website(f"{base}/page.html")
        again = fetch_website(f"{base}/page.html")
    assert message["source_type"] == "website"
    assert message["account"] == "website-public"
    assert message["external_id"].endswith("/page.html")
    assert message["subject"] == "本地开放日"
    assert "页面正文内容" in message["body_text"]
    assert "bad()" not in message["body_text"]
    assert message["links"] and message["links"][0].endswith("/register")
    assert message["sent_at"] is None and message["received_at"] is None
    assert "images" in message["coverage_note"]
    # Repeated fetch of the same URL has the same stable identity.
    assert again["external_id"] == message["external_id"]


def test_manual_message_validation_and_stable_external_id():
    payload = {"subject": "手动通知", "body_text": "合成正文", "links": ["https://example.invalid/x"]}
    first = manual_message(payload, 0)
    second = manual_message(payload, 1)
    assert first["source_type"] == "manual"
    assert first["account"] == "manual-local"
    assert first["external_id"] == second["external_id"]
    assert first["channel_label"] == "手动录入"
    with pytest.raises(SourceInputError, match="body_text"):
        manual_message({"subject": "x", "body_text": ""}, 0)
    with pytest.raises(SourceInputError, match="unknown fields"):
        manual_message({"body_text": "x", "secret": "no"}, 0)
    with pytest.raises(SourceInputError, match="links"):
        manual_message({"body_text": "x", "links": "not-a-list"}, 0)


def test_upsert_source_message_idempotent_and_resets_only_on_content_change(tmp_path):
    conn = connect(tmp_path / "multi.db")
    init_db(conn, "fixture")
    message = _message()
    row = upsert_source_message(conn, **message, synced_at=None)
    original_id = row["source_id"]
    assert row["source_type"] == "website"
    assert row["external_id"] == message["external_id"]
    assert row["channel_label"] == "example.invalid"
    assert row["synced_at"] is None and row["coverage_note"]
    mark_source_success(conn, original_id, True)
    assert get_source(conn, original_id)["extract_status"] == "succeeded"

    same = upsert_source_message(conn, **message, synced_at=None)
    assert same["source_id"] == original_id
    assert same["extract_status"] == "succeeded"
    assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 1

    changed = upsert_source_message(conn, **_message(body_text="更新后的正文。"), synced_at=None)
    assert changed["source_id"] == original_id
    assert changed["extract_status"] == "pending"
    assert changed["extract_error"] is None
    conn.close()


@pytest.mark.parametrize('status', ['succeeded', 'not_activity', 'failed'])
@pytest.mark.parametrize('coverage', ['', 'Public page visible text only.'])
def test_legacy_source_hash_upgrade_preserves_unchanged_extraction(db_conn, status, coverage):
    message = _message(coverage_note=coverage)
    row = upsert_source_message(db_conn, **message)
    legacy_fields = {key: message[key] for key in (
        'subject', 'sent_at', 'received_at', 'body_text', 'links', 'channel_label',
    )}
    legacy_digest = hashlib.sha256(json.dumps(
        legacy_fields, ensure_ascii=False, sort_keys=True,
    ).encode()).hexdigest()
    db_conn.execute(
        'UPDATE sources SET content_hash=?, extract_status=?, extract_error=?, extracted_at=? WHERE source_id=?',
        (legacy_digest, status, 'prior-error', '2026-12-17T10:00:00+08:00', row['source_id']),
    )
    db_conn.commit()
    upgraded = upsert_source_message(db_conn, **message)
    assert upgraded['source_id'] == row['source_id']
    assert upgraded['content_hash'] != legacy_digest
    assert upgraded['extract_status'] == status
    assert upgraded['extract_error'] == 'prior-error'
    assert upgraded['extracted_at'] == '2026-12-17T10:00:00+08:00'
    unchanged = upsert_source_message(db_conn, **message)
    assert unchanged['content_hash'] == upgraded['content_hash']
    assert unchanged['extract_status'] == status


@pytest.mark.parametrize('legacy', [False, True])
def test_coverage_only_change_resets_extraction_for_current_and_legacy_hashes(db_conn, legacy):
    from app.sources import source_content_hash

    message = _message()
    original = upsert_source_message(db_conn, **message)
    digest = original['content_hash']
    if legacy:
        digest = source_content_hash(**{key: message[key] for key in (
            'subject', 'sent_at', 'received_at', 'body_text', 'links', 'channel_label',
        )})
    db_conn.execute(
        "UPDATE sources SET content_hash=?, extract_status='succeeded', extract_error='prior-error', "
        "extracted_at='2026-12-17T10:00:00+08:00' WHERE source_id=?",
        (digest, original['source_id']),
    )
    db_conn.commit()
    updated = upsert_source_message(db_conn, **{**message, 'coverage_note': '本机 OCR 识别'})
    assert updated['source_id'] == original['source_id']
    assert updated['body_text'] == original['body_text']
    assert updated['content_hash'] != digest
    assert updated['extract_status'] == 'pending'
    assert updated['extract_error'] is None and updated['extracted_at'] is None


def test_email_upsert_keeps_legacy_identity_and_new_fields(tmp_path):
    conn = connect(tmp_path / "email.db")
    init_db(conn, "fixture")
    row = upsert_source(
        conn, account="a@example.com", folder="INBOX", uidvalidity=3, uid=4,
        subject="主题", sent_at=None, received_at=None, body_text="正文", links=[],
    )
    assert row["source_type"] == "email"
    assert row["external_id"] == "3:4"
    assert row["channel_label"] == "邮箱/INBOX"
    assert row["synced_at"] is None
    assert row["source_id"].startswith("src_")
    # Re-upsert of the same mail keeps one row and its ID.
    again = upsert_source(
        conn, account="a@example.com", folder="INBOX", uidvalidity=3, uid=4,
        subject="主题", sent_at=None, received_at=None, body_text="正文", links=[],
    )
    assert again["source_id"] == row["source_id"]
    assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 1
    conn.close()


def test_source_api_exposes_new_fields_and_data_mode(client):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    fixture = client.get("/api/sources/fixture-mail-001").json()
    assert fixture["source_type"] == "email"
    assert fixture["external_id"] == "1:1"
    assert fixture["channel_label"] == "邮箱/fixture"
    assert fixture["data_mode"] == "fixture"
    assert fixture["synced_at"] is None
    assert "coverage_note" in fixture
    row = upsert_source_message(conn, **_message(), synced_at=None)
    conn.close()
    detail = client.get(f"/api/sources/{row['source_id']}").json()
    assert detail["source_type"] == "website"
    assert detail["external_id"] == "https://example.invalid/open-day"
    assert detail["channel_label"] == "example.invalid"
    assert detail["data_mode"] == "fixture"
    assert detail["coverage_note"]
    assert "body_text" in detail


def test_capabilities_expose_new_source_keys(client):
    features = client.get("/api/capabilities").json()["features"]
    assert features["website"] == "unavailable"
    assert features["wecom"] == "not_implemented"
    assert features["wechat"] == "not_implemented"


def test_extraction_receives_source_type_and_data_mode(tmp_path):
    from app.extraction_adapter import reset_extractor, set_extractor

    conn = connect(tmp_path / "extract.db")
    init_db(conn, "fixture")
    row = upsert_source_message(conn, **_message(), synced_at=None)
    seen = []
    set_extractor(lambda mail: seen.append(mail) or {
        "schema_version": "0.2", "source_id": mail["source_id"], "items": [], "warnings": [],
    })
    try:
        from app.sync import process_pending

        process_pending(conn)
    finally:
        reset_extractor()
    assert seen and seen[0]["source_id"] == row["source_id"]
    assert seen[0]["source_type"] == "website"
    assert seen[0]["data_mode"] == "fixture"
    assert seen[0]["channel_label"] == "example.invalid"
    conn.close()


def test_manual_cli_imports_into_isolated_db(tmp_path, monkeypatch, capsys):
    from app import sources as sources_module

    db_path = tmp_path / "manual.db"
    payload = tmp_path / "manual.json"
    payload.write_text(json.dumps({"messages": [{
        "subject": "手动测试", "body_text": "合成手动正文。",
        "links": ["https://example.invalid/manual"],
    }]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("CAMPUS_RADAR_MODE", "fixture")
    monkeypatch.setenv("CAMPUS_RADAR_DB", str(db_path))
    assert sources_module.main(["manual", str(payload)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ingested"] == 1 and output["sources"][0]["source_type"] == "manual"
    conn = connect(db_path)
    row = conn.execute("SELECT * FROM sources").fetchone()
    assert row["source_type"] == "manual"
    assert source_as_mail(row, data_mode="fixture")["data_mode"] == "fixture"
    conn.close()


def _cross_source_golden_input(source_type):
    fixture = Path(__file__).parent / "intelligence" / "cross_source_extract_match.json"
    case = json.loads(fixture.read_text(encoding="utf-8"))
    source = next(entry for entry in case["sources"] if entry["source_id"] == "website-open-day")
    output = copy.deepcopy(case["model_outputs"]["website-open-day"])
    if source_type == "website":
        page = (
            "<html><head><title>" + html.escape(source["subject"]) + "</title></head>"
            "<body><p>" + html.escape(source["body_text"]) + "</p>"
            '<a href="' + html.escape(source["links"][0], quote=True) + '">报名入口</a>'
            "</body></html>"
        )
        subject, body_text, links = parse_html(page, "https://cc.example.edu/open-day")
        message = _message(subject=subject, body_text=body_text, links=links)
    else:
        message = manual_message({
            "external_id": "cross-source-open-day",
            "subject": source["subject"],
            "body_text": source["body_text"],
            "links": source["links"],
        })
    return message, output


@pytest.mark.parametrize("source_type", ["website", "manual"])
def test_adapted_sources_accept_golden_only_with_verbatim_field_evidence(
    tmp_path, source_type
):
    from app.extraction import reset_model_client, set_model_client
    from app.extraction_adapter import reset_extractor
    from app.sync import process_pending

    conn = connect(tmp_path / f"{source_type}.db")
    init_db(conn, "fixture")
    message, output = _cross_source_golden_input(source_type)
    row = upsert_source_message(conn, **message, synced_at=None)
    item = output["items"][0]
    assert {"start_at", "venue", "eligibility_text"} <= {
        entry["field"] for entry in item["evidence"]
    }
    for entry in item["evidence"]:
        entry["source_id"] = row["source_id"]
        assert entry["quote"] in row["body_text"] or entry["quote"] in row["subject"]
    reset_extractor()
    set_model_client(lambda _prompt: json.dumps(output, ensure_ascii=False))
    try:
        assert process_pending(conn) == (1, 0)
    finally:
        reset_model_client()
        reset_extractor()
    stored = conn.execute("SELECT * FROM items").fetchone()
    assert stored is not None
    assert datetime.fromisoformat(stored["start_at"]) == datetime.fromisoformat(item["start_at"])
    assert stored["venue"] == item["venue"]
    assert stored["eligibility_text"] == item["eligibility_text"]
    assert json.loads(stored["evidence_json"])[0]["source_id"] == row["source_id"]
    conn.close()


@pytest.mark.parametrize("source_type", ["website", "manual"])
@pytest.mark.parametrize("missing_field", ["start_at", "venue", "eligibility_text"])
def test_adapted_sources_reject_nonempty_field_without_its_own_quote(
    tmp_path, source_type, missing_field
):
    from app.extraction import reset_model_client, set_model_client
    from app.extraction_adapter import reset_extractor
    from app.sync import process_pending

    conn = connect(tmp_path / f"{source_type}-{missing_field}.db")
    init_db(conn, "fixture")
    message, output = _cross_source_golden_input(source_type)
    row = upsert_source_message(conn, **message, synced_at=None)
    item = output["items"][0]
    assert item[missing_field] is not None
    item["evidence"] = [
        {**entry, "source_id": row["source_id"]}
        for entry in item["evidence"] if entry["field"] != missing_field
    ]
    reset_extractor()
    set_model_client(lambda _prompt: json.dumps(output, ensure_ascii=False))
    try:
        assert process_pending(conn) == (0, 1)
    finally:
        reset_model_client()
        reset_extractor()
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0
    assert conn.execute("SELECT extract_status FROM sources").fetchone()[0] == "failed"
    conn.close()
