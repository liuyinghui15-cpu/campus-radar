"""v0.2 extract_items ingestion: multi-kind storage, revision, legacy projection."""

from __future__ import annotations

import json

from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.store import upsert_source


def _source(conn) -> str:
    """Insert the source and return the id B actually generated."""
    row = upsert_source(
        conn,
        account="demo@example.com",
        folder="INBOX",
        uidvalidity=1,
        uid=7,
        subject="合成来源",
        sent_at="2026-12-01T09:00:00+08:00",
        received_at="2026-12-01T09:01:00+08:00",
        body_text="讲座 2026年12月5日19:00 在大礼堂；论文截止 2026年12月8日。",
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


def _task(source_id: str, **overrides):
    draft = {
        "kind": "learning_task",
        "relevance": "action_required",
        "title": "提交论文",
        "summary": "",
        "category": "课程",
        "start_at": None,
        "end_at": None,
        "due_at": "2026-12-08T23:59:00+08:00",
        "venue": None,
        "eligibility_text": None,
        "action_url": None,
        "review_status": "ready",
        "review_reasons": [],
        "evidence": [
            {"source_id": source_id, "field": "due_at", "quote": "论文截止 2026年12月8日"},
        ],
        "change_info": None,
    }
    draft.update(overrides)
    return draft


def test_activity_and_task_both_enter_items_but_only_activity_enters_events(tmp_path):
    conn = connect(tmp_path / "items.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    written, skipped = save_items_for_source(
        conn, source_id, [_activity(source_id), _task(source_id)]
    )
    assert (written, skipped) == (2, 0)

    from app.items import list_items

    items = list_items(conn)
    assert {item["kind"] for item in items} == {"activity", "learning_task"}
    task = next(item for item in items if item["kind"] == "learning_task")
    assert task["due_at"] == "2026-12-08T23:59:00+08:00"
    assert task["start_at"] is None
    assert task["source_ids"] == [source_id]
    assert task["evidence"][0]["source_id"] == source_id

    events = conn.execute("SELECT id, title FROM events").fetchall()
    assert len(events) == 1
    assert events[0]["title"] == "合成讲座"
    # The legacy row reuses the item id, so no duplicate legacy projection exists.
    activity = next(item for item in items if item["kind"] == "activity")
    assert events[0]["id"] == activity["id"]
    conn.close()


def test_reextraction_is_idempotent_and_only_bumps_revision_on_content_change(tmp_path):
    conn = connect(tmp_path / "rev.db")
    init_db(conn, "fixture")
    source_id = _source(conn)

    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]
    assert conn.execute("SELECT revision FROM items").fetchone()[0] == 1

    # Same content: no duplicate row, no revision bump.
    save_items_for_source(conn, source_id, [_activity(source_id)])
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    assert conn.execute(
        "SELECT revision FROM items WHERE id = ?", (item_id,)
    ).fetchone()[0] == 1

    # Changed venue: revision increments on the same row.
    save_items_for_source(conn, source_id, [_activity(source_id, venue="第二教学楼")])
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    row = conn.execute(
        "SELECT revision, venue FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    assert (row["revision"], row["venue"]) == (2, "第二教学楼")
    conn.close()


def test_user_status_survives_reextraction(tmp_path):
    conn = connect(tmp_path / "status.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    item_id = conn.execute("SELECT id FROM items").fetchone()[0]
    conn.execute("UPDATE items SET user_status = 'interested' WHERE id = ?", (item_id,))
    conn.commit()

    save_items_for_source(conn, source_id, [_activity(source_id, venue="大礼堂")])
    row = conn.execute(
        "SELECT user_status FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    assert row["user_status"] == "interested"
    conn.close()


def test_removed_draft_is_deleted_with_its_legacy_event(tmp_path):
    conn = connect(tmp_path / "drop.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id), _task(source_id)])
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 2

    save_items_for_source(conn, source_id, [_task(source_id)])
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    conn.close()


def test_invalid_drafts_are_skipped_not_silently_treated_as_success(tmp_path):
    conn = connect(tmp_path / "invalid.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    written, skipped = save_items_for_source(
        conn, source_id, [{"kind": "activity", "title": "   "}, {"kind": "bogus", "title": "x"}]
    )
    assert (written, skipped) == (0, 2)
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0
    conn.close()


def test_unknown_conflict_and_eligibility_stay_unknown(tmp_path):
    conn = connect(tmp_path / "unknown.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    match = json.loads(conn.execute("SELECT match_info_json FROM items").fetchone()[0])
    assert match["time_conflict"] == "unknown"
    assert match["eligibility_status"] == "unknown"
    conn.close()


def _ids(conn) -> dict[str, str]:
    return {
        row["title"]: row["id"]
        for row in conn.execute("SELECT id, title FROM items ORDER BY title")
    }


def test_rejected_replacement_keeps_previous_valid_rows(tmp_path):
    conn = connect(tmp_path / "reject.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id)])
    conn.execute("UPDATE items SET user_status = 'completed'")
    conn.commit()
    before = conn.execute("SELECT id, user_status FROM items").fetchall()

    written, skipped = save_items_for_source(
        conn, source_id, [{"kind": "invalid", "title": "Invalid new result"}]
    )
    assert (written, skipped) == (0, 1)
    after = conn.execute("SELECT id, user_status FROM items").fetchall()
    assert [(row["id"], row["user_status"]) for row in after] == [
        (row["id"], row["user_status"]) for row in before
    ]
    conn.close()


def test_genuinely_empty_result_clears_previous_rows(tmp_path):
    conn = connect(tmp_path / "empty.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id), _task(source_id)])
    assert save_items_for_source(conn, source_id, []) == (0, 0)
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    conn.close()


def test_reordered_identical_drafts_keep_ids_and_user_status(tmp_path):
    conn = connect(tmp_path / "reorder.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    drafts = [_activity(source_id), _task(source_id)]
    save_items_for_source(conn, source_id, drafts)
    before = _ids(conn)
    conn.execute("UPDATE items SET user_status = 'completed'")
    conn.commit()

    save_items_for_source(conn, source_id, drafts[::-1])
    assert _ids(conn) == before
    statuses = {row[0] for row in conn.execute("SELECT user_status FROM items")}
    assert statuses == {"completed"}
    conn.close()


def test_inserting_a_new_draft_first_keeps_existing_ids(tmp_path):
    conn = connect(tmp_path / "insert.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    save_items_for_source(conn, source_id, [_activity(source_id), _task(source_id)])
    before = _ids(conn)

    extra = _task(source_id, title="提交实验报告", due_at="2026-12-10T23:59:00+08:00")
    save_items_for_source(conn, source_id, [extra, _activity(source_id), _task(source_id)])
    after = _ids(conn)
    assert after["合成讲座"] == before["合成讲座"]
    assert after["提交论文"] == before["提交论文"]
    assert after["提交实验报告"] not in before.values()
    conn.close()


def test_legacy_source_upgrade_does_not_resurrect_duplicates(tmp_path):
    from app.store import save_events_for_source

    conn = connect(tmp_path / "upgrade.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    activity = _activity(source_id)
    legacy = {
        **activity,
        "registration_deadline": activity["due_at"],
        "registration_url": activity["action_url"],
    }
    save_events_for_source(conn, source_id, [legacy])
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 1

    save_items_for_source(conn, source_id, [activity])
    init_db(conn, "fixture")  # same migration path a restart triggers
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    conn.close()


def test_reclassified_item_drops_its_legacy_event(tmp_path):
    conn = connect(tmp_path / "reclass.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    activity = _activity(
        source_id, start_at=None, end_at=None,
        review_status="needs_review", review_reasons=["时间未知"],
    )
    save_items_for_source(conn, source_id, [activity])
    (item_id,) = conn.execute("SELECT id FROM items").fetchone()
    assert conn.execute("SELECT count(*) FROM events WHERE id = ?", (item_id,)).fetchone()[0] == 1

    task = {**activity, "kind": "learning_task", "relevance": "action_required"}
    save_items_for_source(conn, source_id, [task])
    row = conn.execute("SELECT id, kind FROM items").fetchone()
    assert (row["id"], row["kind"]) == (item_id, "learning_task")
    assert conn.execute("SELECT count(*) FROM events WHERE id = ?", (item_id,)).fetchone()[0] == 0
    conn.close()


def test_same_title_items_keep_identity_when_one_is_rescheduled_first(tmp_path):
    """Exact matches for the whole batch win over an earlier changed draft."""
    conn = connect(tmp_path / "samename.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    first = _activity(source_id, title="同名活动", start_at="2026-12-05T19:00:00+08:00",
                      end_at="2026-12-05T20:00:00+08:00", due_at=None)
    second = _activity(source_id, title="同名活动", start_at="2026-12-06T19:00:00+08:00",
                       end_at="2026-12-06T20:00:00+08:00", due_at=None)
    save_items_for_source(conn, source_id, [first, second])
    ids = {
        row["start_at"]: row["id"]
        for row in conn.execute("SELECT id, start_at FROM items ORDER BY start_at")
    }
    assert len(ids) == 2
    from app.items import set_user_status

    set_user_status(conn, ids["2026-12-05T19:00:00+08:00"], "completed")
    set_user_status(conn, ids["2026-12-06T19:00:00+08:00"], "interested")

    rescheduled = {**first, "start_at": "2026-12-04T19:00:00+08:00",
                   "end_at": "2026-12-04T20:00:00+08:00"}
    save_items_for_source(conn, source_id, [rescheduled, second])

    after = {
        row["start_at"]: (row["id"], row["user_status"])
        for row in conn.execute("SELECT id, start_at, user_status FROM items")
    }
    assert after["2026-12-04T19:00:00+08:00"] == (ids["2026-12-05T19:00:00+08:00"], "completed")
    assert after["2026-12-06T19:00:00+08:00"] == (ids["2026-12-06T19:00:00+08:00"], "interested")
    conn.close()


def test_rebuilt_activity_projection_inherits_personal_status(tmp_path):
    """activity -> learning_task -> activity must not reset completed to undecided."""
    conn = connect(tmp_path / "rebuild.db")
    init_db(conn, "fixture")
    source_id = _source(conn)
    activity = _activity(source_id)
    save_items_for_source(conn, source_id, [activity])
    (item_id,) = conn.execute("SELECT id FROM items").fetchone()

    from app.items import set_user_status

    set_user_status(conn, item_id, "completed")
    save_items_for_source(conn, source_id, [{**activity, "kind": "learning_task",
                                             "relevance": "action_required"}])
    assert conn.execute("SELECT count(*) FROM events WHERE id = ?", (item_id,)).fetchone()[0] == 0

    save_items_for_source(conn, source_id, [activity])
    row = conn.execute("SELECT user_status FROM items WHERE id = ?", (item_id,)).fetchone()
    event = conn.execute("SELECT user_status FROM events WHERE id = ?", (item_id,)).fetchone()
    assert row["user_status"] == "completed"
    assert event is not None and event["user_status"] == "completed"
    conn.close()
