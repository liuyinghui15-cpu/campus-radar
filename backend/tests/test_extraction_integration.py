"""B <-> C integration: real extract_items validation feeding B's item store.

No network model is used. A synchronous fake client is injected into C's
module, so this exercises C's real schema/evidence validation and B's real
persistence code together.
"""

from __future__ import annotations

import json

import pytest

from app.db import connect, init_db
from app.extraction import reset_model_client, set_model_client
from app.extraction_adapter import reset_extractor
from app.item_store import save_items_for_source  # noqa: F401  (kept for parity)
from app.store import upsert_source
from app.sync import process_pending

BODY = (
    "校园创意讲座将于2026年12月2日19:00至20:30在示例教学楼101举行，面向全校学生。"
    "课程论文请于2026年12月9日23:59前提交。"
)


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "integration.db")
    init_db(conn, "fixture")
    row = upsert_source(
        conn,
        account="demo@example.com",
        folder="INBOX",
        uidvalidity=1,
        uid=42,
        subject="合成通知",
        sent_at="2026-11-30T10:00:00+08:00",
        received_at="2026-11-30T10:01:00+08:00",
        body_text=BODY,
        links=[],
    )
    yield conn, row["source_id"]
    conn.close()


def _payload(source_id: str) -> dict:
    return {
        "items": [
            {
                "kind": "activity",
                "relevance": "opportunity",
                "title": "校园创意讲座",
                "summary": "周五晚上的讲座",
                "category": "讲座",
                "start_at": "2026-12-02T19:00:00+08:00",
                "end_at": "2026-12-02T20:30:00+08:00",
                "due_at": None,
                "venue": "示例教学楼101",
                "eligibility_text": "面向全校学生",
                "action_url": None,
                "review_status": "ready",
                "review_reasons": [],
                "evidence": [
                    {"source_id": source_id, "field": "start_at", "quote": "2026年12月2日19:00"},
                    {"source_id": source_id, "field": "end_at", "quote": "19:00至20:30"},
                    {"source_id": source_id, "field": "venue", "quote": "示例教学楼101"},
                    {"source_id": source_id, "field": "eligibility_text", "quote": "面向全校学生"},
                ],
                "change_info": None,
            },
            {
                "kind": "learning_task",
                "relevance": "action_required",
                "title": "提交课程论文",
                "summary": "",
                "category": "课程",
                "start_at": None,
                "end_at": None,
                "due_at": "2026-12-09T23:59:00+08:00",
                "venue": None,
                "eligibility_text": None,
                "action_url": None,
                "review_status": "ready",
                "review_reasons": [],
                "evidence": [
                    {"source_id": source_id, "field": "due_at", "quote": "2026年12月9日23:59"},
                ],
                "change_info": None,
            },
        ],
        "warnings": [],
    }


def test_real_extract_items_validation_feeds_item_store(db):
    conn, source_id = db
    reset_extractor()
    set_model_client(lambda prompt: json.dumps(_payload(source_id), ensure_ascii=False))
    try:
        written, failed = process_pending(conn)
    finally:
        reset_model_client()
        reset_extractor()

    assert (written, failed) == (2, 0)
    rows = conn.execute("SELECT id, kind, review_status FROM items ORDER BY kind").fetchall()
    assert [row["kind"] for row in rows] == ["activity", "learning_task"]
    assert all(row["review_status"] == "ready" for row in rows)
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 1
    # Evidence is bound to the real source by C's validator.
    evidence = json.loads(
        conn.execute(
            "SELECT evidence_json FROM items WHERE kind = 'activity'"
        ).fetchone()[0]
    )
    assert {entry["source_id"] for entry in evidence} == {source_id}


def test_unavailable_model_marks_source_failed_without_inventing_items(db):
    conn, _ = db
    reset_extractor()

    def boom(prompt):
        raise RuntimeError("no model configured")

    set_model_client(boom)
    try:
        written, failed = process_pending(conn)
    finally:
        reset_model_client()
        reset_extractor()

    assert (written, failed) == (0, 1)
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0
    status = conn.execute("SELECT extract_status FROM sources").fetchone()[0]
    assert status == "failed"
