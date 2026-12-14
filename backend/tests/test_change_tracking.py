"""Revision bumps produce one ``change`` notification; user status never does."""

from __future__ import annotations

from app.changes import notification_id
from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.items import set_user_status
from app.reminders import list_notifications, mark_read
from app.store import upsert_source


def _source(conn) -> str:
    row = upsert_source(
        conn,
        account="demo@example.com",
        folder="INBOX",
        uidvalidity=1,
        uid=7,
        subject="合成来源",
        sent_at="2026-12-01T09:00:00+08:00",
        received_at="2026-12-01T09:01:00+08:00",
        body_text="讲座 2026年12月5日19:00 在大礼堂。",
        links=[],
    )
    return row["source_id"]


def _activity(source_id: str, **overrides):
    draft = {
        "kind": "activity",
        "relevance": "opportunity",
        "title": "合成讲座",
        "summary": "一句摘要",
        "category": "讲座",
        "start_at": "2026-12-05T19:00:00+08:00",
        "end_at": "2026-12-05T20:30:00+08:00",
        "due_at": "2026-12-04T18:00:00+08:00",
        "venue": "大礼堂",
        "eligibility_text": "面向全校",
        "action_url": None,
        "review_status": "ready",
        "review_reasons": [],
        "evidence": [
            {"source_id": source_id, "field": "start_at", "quote": "2026年12月5日19:00"},
        ],
        "change_info": None,
    }
    draft.update(overrides)
    return draft


def _open(tmp_path):
    conn = connect(tmp_path / "changes.db")
    init_db(conn, "fixture")
    return conn


def _changes(conn):
    return [entry for entry in list_notifications(conn) if entry["kind"] == "change"]


def _revision(conn, item_id: str) -> int:
    return conn.execute("SELECT revision FROM items WHERE id = ?", (item_id,)).fetchone()[0]


def test_first_ingest_creates_no_change_notification(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    assert _changes(conn) == []
    conn.close()


def test_identical_resync_does_not_notify(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]
    assert _revision(conn, item_id) == 1
    assert _changes(conn) == []
    conn.close()


def test_visible_change_creates_one_notification_with_old_and_new_values(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    save_items_for_source(conn, source_id, [_activity(source_id, venue="第二教学楼")])
    assert _revision(conn, item_id) == 2

    changes = _changes(conn)
    assert len(changes) == 1
    note = changes[0]
    assert note["id"] == notification_id(item_id, 2)
    assert note["item_id"] == item_id
    assert note["title"] == "「合成讲座」有更新"
    assert "地点：大礼堂 → 第二教学楼" in note["body"]
    assert note["read_at"] is None
    conn.close()


def test_repeating_the_same_changed_content_keeps_one_notification(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    changed = [_activity(source_id, venue="第二教学楼")]
    save_items_for_source(conn, source_id, changed)
    save_items_for_source(conn, source_id, changed)

    item_id = conn.execute("SELECT id FROM items").fetchone()[0]
    assert _revision(conn, item_id) == 2
    assert len(_changes(conn)) == 1
    conn.close()


def test_each_new_revision_gets_its_own_notification(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    save_items_for_source(conn, source_id, [_activity(source_id, venue="第二教学楼")])
    save_items_for_source(
        conn, source_id, [_activity(source_id, venue="第二教学楼", start_at="2026-12-05T20:00:00+08:00")]
    )
    assert _revision(conn, item_id) == 3
    ids = {note["id"] for note in _changes(conn)}
    assert ids == {notification_id(item_id, 2), notification_id(item_id, 3)}
    latest = next(note for note in _changes(conn) if note["id"] == notification_id(item_id, 3))
    assert "开始时间：" in latest["body"]
    conn.close()


def test_user_status_change_does_not_bump_revision_or_notify(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    set_user_status(conn, item_id, "interested")
    assert _revision(conn, item_id) == 1
    assert _changes(conn) == []
    conn.close()


def test_internal_only_change_bumps_revision_without_notification(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    # Different evidence quote, same user-visible facts: revision moves, no notice.
    save_items_for_source(
        conn,
        source_id,
        [_activity(source_id, evidence=[
            {"source_id": source_id, "field": "start_at", "quote": "本周五 19:00 大礼堂"},
        ])],
    )
    assert _revision(conn, item_id) == 2
    assert _changes(conn) == []
    conn.close()


def test_long_value_is_truncated_and_notification_can_be_marked_read(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    long_summary = "很长的摘要" * 30
    save_items_for_source(conn, source_id, [_activity(source_id, summary=long_summary)])
    note = _changes(conn)[0]
    assert "…" in note["body"]
    assert len(note["body"]) < len(long_summary)

    read = mark_read(conn, note["id"])
    assert read["read_at"] is not None
    assert _changes(conn)[0]["read_at"] is not None
    conn.close()


def test_reclassification_of_kind_is_reported(tmp_path):
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    save_items_for_source(conn, source_id, [_activity(source_id, kind="general_notice")])
    note = _changes(conn)[0]
    assert "类型：活动 → 通知" in note["body"]
    assert _revision(conn, item_id) == 2
    conn.close()


def test_review_status_transition_never_claims_human_verification(tmp_path):
    """`ready` is extraction validation, not a person having checked the item."""
    conn = _open(tmp_path)
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]

    save_items_for_source(
        conn,
        source_id,
        [_activity(source_id, review_status="needs_review", review_reasons=["时间来源存在歧义"])],
    )
    first = _changes(conn)[0]
    assert "审核状态：已整理 → 待核对" in first["body"]
    assert "已核对" not in first["body"]

    save_items_for_source(conn, source_id, [_activity(source_id, review_status="ready", review_reasons=[])])
    latest = next(note for note in _changes(conn) if note["id"] == notification_id(item_id, 3))
    assert "审核状态：待核对 → 已整理" in latest["body"]
    assert "已核对" not in latest["body"]
    assert _revision(conn, item_id) == 3
    conn.close()
