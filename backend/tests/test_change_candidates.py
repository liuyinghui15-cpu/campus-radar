"""Change candidates: C link suggestions, impact preview, and explicit decisions."""

from __future__ import annotations

import json

from app import change_candidates
from app.change_candidates import candidate_id, refresh_candidates_for_source
from app.db import SCHEMA, connect, init_db
from app.extraction_adapter import reset_extractor, set_extractor
from app.item_store import save_items_for_source
from app.store import mark_source_success, upsert_source
from app.sync import process_pending


def _conn(client):
    return connect(client.app.state.settings.db_path)


def _source(conn, uid: int) -> str:
    row = upsert_source(
        conn, account="demo@example.com", folder="INBOX", uidvalidity=1, uid=uid,
        subject="合成来源", sent_at="2026-12-01T09:00:00+08:00",
        received_at="2026-12-01T09:01:00+08:00", body_text="合成正文", links=[],
    )
    return row["source_id"]


def _draft(source_id: str, title: str, start_at: str = "2026-12-05T19:00:00+08:00",
           **overrides):
    draft = {
        "kind": "activity", "relevance": "opportunity", "title": title,
        "summary": "合成摘要", "category": "讲座", "start_at": start_at,
        "end_at": "2026-12-05T20:30:00+08:00", "due_at": None, "venue": "大礼堂",
        "eligibility_text": "面向全校", "action_url": None, "review_status": "ready",
        "review_reasons": [],
        "evidence": [{"source_id": source_id, "field": "title", "quote": title}],
        "change_info": None,
    }
    draft.update(overrides)
    return draft


def _ingest(conn, uid: int, title: str = "合成讲座",
            start_at: str = "2026-12-05T19:00:00+08:00", **overrides):
    source_id = _source(conn, uid)
    save_items_for_source(conn, source_id, [_draft(source_id, title, start_at, **overrides)])
    item_id = conn.execute(
        "SELECT i.id FROM items i JOIN item_sources s ON s.item_id = i.id "
        "WHERE s.source_id = ? ORDER BY i.id",
        (source_id,),
    ).fetchone()[0]
    return source_id, item_id


def _candidate(conn, item_id: str, revision: int, change_type: str, related: list[str],
               status: str = "pending") -> str:
    ident = candidate_id(item_id, revision, change_type, related)
    conn.execute(
        """INSERT INTO change_candidates (id, item_id, notice_item_revision, change_type,
               related_item_ids_json, reasons_json, review_status, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            ident, item_id, revision, change_type,
            json.dumps(related, ensure_ascii=False),
            json.dumps(["合成候选理由"], ensure_ascii=False), "needs_review", status,
            "2026-12-15T00:00:00+08:00", "2026-12-15T00:00:00+08:00",
        ),
    )
    conn.commit()
    return ident


def _reminder(conn, reminder_id: str, item_id: str, schedule_id: str | None,
              status: str = "pending") -> None:
    conn.execute(
        """INSERT INTO reminders (id, item_id, schedule_id, item_revision, channel, due_at,
               due_ts, status, delivery_status, attempts, next_attempt_at, last_error,
               idempotency_key, created_at, updated_at)
           VALUES (?, ?, ?, 1, 'in_app', '2026-12-10T18:00:00+08:00', 0, ?, 'unknown', 0,
                   NULL, NULL, ?, 'now', 'now')""",
        (reminder_id, item_id, schedule_id, status, reminder_id + "_key"),
    )
    conn.commit()


def _schedule(client, item_id: str, title: str = "参加合成讲座") -> str:
    response = client.post("/api/schedule", json={
        "entry_type": "accepted_item", "title": title, "item_id": item_id,
        "item_revision": 1, "start_at": "2026-12-05T19:00:00+08:00",
        "end_at": "2026-12-05T20:30:00+08:00",
    })
    assert response.status_code == 201, response.text
    return response.json()["entry"]["id"]


# ---------------------------------------------------------------- generation

def test_refresh_uses_c_suggestion_keeps_decisions_and_supersedes_on_revision(client, monkeypatch):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    src2, notice = _ingest(
        conn, 2, "合成讲座（更正）", "2026-12-06T19:00:00+08:00",
        change_info={"change_type": "update", "reasons": ["来源显示已改期"], "related_item_ids": []},
    )
    calls = []

    def fake(draft, candidates):
        calls.append((draft, candidates))
        return {
            "change_type": "update", "related_item_ids": [target],
            "reasons": ["仅提出一个候选关联"], "review_status": "needs_review",
        }

    monkeypatch.setattr(change_candidates, "_suggest", fake)
    refresh_candidates_for_source(conn, src2)
    rows = conn.execute("SELECT * FROM change_candidates").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["item_id"] == notice
    assert row["notice_item_revision"] == 1
    assert row["change_type"] == "update"
    assert row["status"] == "pending"
    assert json.loads(row["related_item_ids_json"]) == [target]
    assert row["id"] == candidate_id(notice, 1, "update", [target])
    # C receives the item's change_info plus candidate items (id + title at least).
    draft, candidates = calls[0]
    assert draft["change_info"]["change_type"] == "update"
    assert target in {candidate["id"] for candidate in candidates}
    assert all(candidate["id"] != notice for candidate in candidates)
    assert set(candidates[0]) == {
        "id", "kind", "title", "category", "start_at", "end_at", "due_at", "venue",
    }

    # Same identity on a repeat sync: still one row.
    refresh_candidates_for_source(conn, src2)
    assert conn.execute("SELECT count(*) FROM change_candidates").fetchone()[0] == 1

    # A user decision is never overwritten by a repeat sync.
    conn.execute(
        "UPDATE change_candidates SET status = 'accepted', result_json = ? WHERE id = ?",
        ('{"kept": true}', rows[0]["id"]),
    )
    conn.commit()
    refresh_candidates_for_source(conn, src2)
    row = conn.execute("SELECT * FROM change_candidates").fetchone()
    assert (row["status"], row["result_json"]) == ("accepted", '{"kept": true}')

    # Content change bumps the notice revision: new identity pending, old pending superseded.
    save_items_for_source(conn, src2, [
        _draft(src2, "合成讲座（更正）", "2026-12-06T19:00:00+08:00", venue="第二教学楼",
               change_info={"change_type": "update", "reasons": ["来源显示已改期"],
                            "related_item_ids": []})
    ])
    assert conn.execute("SELECT revision FROM items WHERE id = ?", (notice,)).fetchone()[0] == 2
    refresh_candidates_for_source(conn, src2)
    by_revision = {
        row["notice_item_revision"]: row["status"]
        for row in conn.execute(
            "SELECT notice_item_revision, status FROM change_candidates WHERE item_id = ?",
            (notice,),
        )
    }
    # Revision-1 candidate was accepted (terminal, not superseded); revision-2 is pending.
    assert by_revision == {1: "accepted", 2: "pending"}
    conn.close()


def test_refresh_validates_c_output_and_survives_c_failure(client, monkeypatch):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    src2, notice = _ingest(conn, 2, "合成讲座（取消）", "2026-12-06T19:00:00+08:00",
                           change_info={"change_type": "cancellation", "reasons": [],
                                        "related_item_ids": []})

    def returning(result):
        monkeypatch.setattr(change_candidates, "_suggest", lambda draft, pool: result)

    # Out-of-pool id, duplicate/supplement and C failures never create candidates.
    for bad in (
        {"change_type": "update", "related_item_ids": [target, "item_missing"],
         "reasons": [], "review_status": "needs_review"},
        {"change_type": "duplicate", "related_item_ids": [target],
         "reasons": [], "review_status": "needs_review"},
        None,
    ):
        returning(bad)
        refresh_candidates_for_source(conn, src2)
        assert conn.execute("SELECT count(*) FROM change_candidates").fetchone()[0] == 0

    def boom(draft, pool):
        raise RuntimeError("matching failed")

    monkeypatch.setattr(change_candidates, "_suggest", boom)
    refresh_candidates_for_source(conn, src2)  # must not raise
    assert conn.execute("SELECT count(*) FROM change_candidates").fetchone()[0] == 0

    # Ambiguous target is visible but read-only.
    returning({"change_type": "cancellation", "related_item_ids": [],
               "reasons": ["存在歧义"], "review_status": "needs_review"})
    refresh_candidates_for_source(conn, src2)
    payload = client.get(f"/api/items/{notice}").json()
    candidate = payload["change_candidate"]
    assert candidate["status"] == "pending"
    assert candidate["related_item_ids"] == []
    assert candidate["acceptable"] is False
    assert candidate["impact_preview"] is None and candidate["impact_token"] is None

    # A later C failure leaves the existing candidate untouched.
    monkeypatch.setattr(change_candidates, "_suggest", boom)
    refresh_candidates_for_source(conn, src2)
    assert conn.execute("SELECT count(*) FROM change_candidates").fetchone()[0] == 1
    assert conn.execute("SELECT status FROM change_candidates").fetchone()[0] == "pending"
    conn.close()


def test_real_c_suggest_item_links_wires_cross_source_candidate(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "校园创意讲座")
    src2, notice = _ingest(
        conn, 2, "取消通知：校园创意讲座", "2026-12-06T19:00:00+08:00",
        change_info={"change_type": "cancellation", "reasons": [], "related_item_ids": []},
    )
    refresh_candidates_for_source(conn, src2)
    row = conn.execute(
        "SELECT * FROM change_candidates WHERE item_id = ?", (notice,)
    ).fetchone()
    assert row is not None
    assert json.loads(row["related_item_ids_json"]) == [target]
    assert row["change_type"] == "cancellation"
    assert row["review_status"] == "needs_review"
    conn.close()


def test_process_pending_refreshes_candidates_after_ingest(client, monkeypatch):
    conn = _conn(client)
    src1, target = _ingest(conn, 1, "校园创意讲座")
    mark_source_success(conn, src1, True)
    src2 = _source(conn, 2)
    calls = []

    def fake(draft, candidates):
        calls.append(candidates)
        return {"change_type": "cancellation", "related_item_ids": [target],
                "reasons": ["仅提出一个候选关联"], "review_status": "needs_review"}

    monkeypatch.setattr(change_candidates, "_suggest", fake)
    set_extractor(lambda mail: {
        "schema_version": "0.2", "source_id": mail["source_id"], "warnings": [],
        "items": [_draft(src2, "取消通知：校园创意讲座", "2026-12-06T19:00:00+08:00",
                         change_info={"change_type": "cancellation", "reasons": [],
                                      "related_item_ids": []})],
    })
    try:
        written, failed = process_pending(conn)
    finally:
        reset_extractor()
    assert (written, failed) == (1, 0)
    notice = conn.execute(
        "SELECT i.id FROM items i JOIN item_sources s ON s.item_id = i.id WHERE s.source_id = ?",
        (src2,),
    ).fetchone()[0]
    row = conn.execute(
        "SELECT related_item_ids_json, change_type FROM change_candidates WHERE item_id = ?",
        (notice,),
    ).fetchone()
    assert row is not None
    assert json.loads(row["related_item_ids_json"]) == [target]
    assert row["change_type"] == "cancellation"
    assert calls and any(candidate["id"] == target for candidate in calls[0])
    conn.close()


# ---------------------------------------------------------------- decisions

def test_cancellation_preview_accept_cancels_item_schedule_and_unsent_reminders(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "取消通知：合成讲座", "2026-12-06T19:00:00+08:00")
    schedule_id = _schedule(client, target)
    _reminder(conn, "rem_pend", target, schedule_id, "pending")
    _reminder(conn, "rem_fail", target, schedule_id, "failed")
    _reminder(conn, "rem_sub", target, schedule_id, "submitted")
    _reminder(conn, "rem_proc", target, schedule_id, "processing")
    _reminder(conn, "rem_item", target, None, "pending")
    _reminder(conn, "rem_item_sub", target, None, "submitted")
    ident = _candidate(conn, notice, 1, "cancellation", [target])

    detail = client.get(f"/api/items/{notice}").json()
    candidate = detail["change_candidate"]
    assert candidate["id"] == ident and candidate["acceptable"] is True
    preview = candidate["impact_preview"]
    assert preview["schedule_ids"] == [schedule_id] and preview["schedule_count"] == 1
    assert preview["reminder_ids"] == ["rem_fail", "rem_item", "rem_pend"]
    assert preview["reminder_count"] == 3
    assert len(candidate["impact_token"]) == 64

    body = {"candidate_id": ident, "decision": "accept", "item_revision": 1,
            "impact_token": candidate["impact_token"]}
    response = client.post(f"/api/items/{notice}/change-decision", json=body)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["candidate"]["status"] == "accepted"
    assert first["candidate"]["acceptable"] is False
    assert first["results"]["merged_into"] is None
    assert first["results"]["target_item_ids"] == [target]
    assert first["results"]["schedule_ids_cancelled"] == [schedule_id]
    assert first["results"]["reminder_ids_cancelled"] == ["rem_fail", "rem_item", "rem_pend"]
    assert first["results"]["notification_id"] == f"ntf_change_{target}_r2"

    target_row = conn.execute("SELECT * FROM items WHERE id = ?", (target,)).fetchone()
    assert (target_row["lifecycle_status"], target_row["revision"]) == ("cancelled", 2)
    assert conn.execute("SELECT lifecycle_status FROM events WHERE id = ?",
                        (target,)).fetchone()[0] == "cancelled"
    assert conn.execute("SELECT status FROM schedule_entries WHERE id = ?",
                        (schedule_id,)).fetchone()[0] == "cancelled"
    statuses = dict(conn.execute("SELECT id, status FROM reminders").fetchall())
    assert statuses == {
        "rem_pend": "cancelled", "rem_fail": "cancelled", "rem_item": "cancelled",
        "rem_sub": "submitted", "rem_proc": "processing", "rem_item_sub": "submitted",
    }
    note = conn.execute("SELECT kind, item_id, body FROM notifications WHERE id = ?",
                        (first["results"]["notification_id"],)).fetchone()
    assert note["kind"] == "change" and note["item_id"] == target
    assert "状态：进行中 → 已取消" in note["body"]
    # The cancellation notice item, its own notification data and personal state stay.
    assert conn.execute("SELECT 1 FROM items WHERE id = ?", (notice,)).fetchone() is not None

    # Same decision replay returns the first response and adds no side effect.
    notifications = conn.execute("SELECT count(*) FROM notifications").fetchone()[0]
    again = client.post(f"/api/items/{notice}/change-decision", json=body)
    assert again.status_code == 200 and again.json() == first
    assert conn.execute("SELECT count(*) FROM notifications").fetchone()[0] == notifications
    opposite = client.post(f"/api/items/{notice}/change-decision",
                           json={"candidate_id": ident, "decision": "reject", "item_revision": 1})
    assert opposite.status_code == 409
    assert opposite.json()["error"]["code"] == "CANDIDATE_ALREADY_DECIDED"

    after = client.get(f"/api/items/{notice}").json()["change_candidate"]
    assert after["status"] == "accepted" and after["acceptable"] is False
    assert after["impact_preview"] is None and after["impact_token"] is None
    conn.close()


def test_cancellation_impact_snapshot_detects_replaced_objects_with_same_count(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "取消通知：合成讲座", "2026-12-06T19:00:00+08:00")
    schedule_id = _schedule(client, target)
    _reminder(conn, "rem_a", target, schedule_id, "pending")
    ident = _candidate(conn, notice, 1, "cancellation", [target])
    preview = client.get(f"/api/items/{notice}").json()["change_candidate"]
    token = preview["impact_token"]
    assert preview["impact_preview"]["reminder_ids"] == ["rem_a"]

    # Replace one pending reminder with another: the count is unchanged, the set is not.
    conn.execute("UPDATE reminders SET status = 'submitted' WHERE id = 'rem_a'")
    _reminder(conn, "rem_b", target, schedule_id, "pending")
    changed = client.get(f"/api/items/{notice}").json()["change_candidate"]
    assert changed["impact_token"] != token
    assert changed["impact_preview"]["reminder_count"] == 1
    assert changed["impact_preview"]["reminder_ids"] == ["rem_b"]

    body = {"candidate_id": ident, "decision": "accept", "item_revision": 1,
            "impact_token": token}
    refused = client.post(f"/api/items/{notice}/change-decision", json=body)
    assert refused.status_code == 409
    detail = refused.json()
    assert detail["error"]["code"] == "IMPACT_CHANGED"
    assert detail["impact_preview"]["reminder_ids"] == ["rem_b"]
    assert detail["impact_token"] == changed["impact_token"]
    assert detail["candidate"]["status"] == "pending"
    # Nothing was applied.
    assert conn.execute("SELECT lifecycle_status, revision FROM items WHERE id = ?",
                        (target,)).fetchone()[:] == ("active", 1)
    assert conn.execute("SELECT status FROM schedule_entries WHERE id = ?",
                        (schedule_id,)).fetchone()[0] == "confirmed"
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_b'").fetchone()[0] == "pending"

    accepted = client.post(f"/api/items/{notice}/change-decision",
                           json={**body, "impact_token": changed["impact_token"]})
    assert accepted.status_code == 200, accepted.text
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_b'").fetchone()[0] == "cancelled"
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_a'").fetchone()[0] == "submitted"
    conn.close()


def test_update_accept_merges_content_sources_and_notifications_into_target(client):
    conn = _conn(client)
    src1, target = _ingest(conn, 1, "合成讲座")
    client.patch(f"/api/items/{target}/user-status", json={"user_status": "interested"})
    src2, notice = _ingest(
        conn, 2, "合成讲座", "2026-12-06T19:00:00+08:00",
        change_info={"change_type": "update", "reasons": ["来源显示改期"], "related_item_ids": []},
    )
    # Make the notice differ in user-visible content as well.
    save_items_for_source(conn, src2, [_draft(
        src2, "合成讲座", "2026-12-06T19:00:00+08:00", venue="第二教学楼",
        change_info={"change_type": "update", "reasons": ["来源显示改期"], "related_item_ids": []},
    )])
    conn.execute("SELECT 1").fetchone()
    notice_revision = conn.execute("SELECT revision FROM items WHERE id = ?",
                                   (notice,)).fetchone()[0]
    schedule_id = _schedule(client, target)
    conn.execute(
        "INSERT INTO notifications (id, kind, item_id, title, body, created_at) "
        "VALUES ('ntf_old', 'change', ?, '旧通知', '旧正文', '2026-12-15T00:00:00+08:00')",
        (notice,),
    )
    conn.commit()
    _reminder(conn, "rem_notice", notice, None, "pending")
    ident = _candidate(conn, notice, notice_revision, "update", [target])

    detail = client.get(f"/api/items/{notice}").json()["change_candidate"]
    assert detail["acceptable"] is True
    assert detail["impact_preview"] is None and detail["impact_token"] is None

    rev_before = conn.execute("SELECT revision FROM items WHERE id = ?", (target,)).fetchone()[0]
    response = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "accept", "item_revision": notice_revision,
    })
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["results"]["merged_into"] == target
    assert first["results"]["target_item_ids"] == [target]
    assert first["results"]["schedule_ids_cancelled"] == []
    assert first["results"]["reminder_ids_cancelled"] == ["rem_notice"]
    assert first["results"]["notification_id"] == f"ntf_change_{target}_r{rev_before + 1}"

    row = conn.execute("SELECT * FROM items WHERE id = ?", (target,)).fetchone()
    assert row["title"] == "合成讲座" and row["venue"] == "第二教学楼"
    assert row["start_at"] == "2026-12-06T19:00:00+08:00"
    assert row["kind"] == "activity" and row["lifecycle_status"] == "active"
    assert row["user_status"] == "interested"
    assert row["evidence_json"] == "[]" and row["change_info_json"] is None
    assert row["revision"] == rev_before + 1
    assert json.loads(row["match_info_json"])["time_conflict"] == "unknown"
    sources = {
        r[0] for r in conn.execute("SELECT source_id FROM item_sources WHERE item_id = ?", (target,))
    }
    assert sources == {src1, src2}
    assert conn.execute("SELECT 1 FROM items WHERE id = ?", (notice,)).fetchone() is None
    assert conn.execute("SELECT 1 FROM events WHERE id = ?", (notice,)).fetchone() is None
    assert conn.execute("SELECT title FROM events WHERE id = ?", (target,)).fetchone()[0] == "合成讲座"
    assert conn.execute("SELECT item_id FROM notifications WHERE id = 'ntf_old'").fetchone()[0] == target
    assert conn.execute("SELECT status FROM reminders WHERE id = 'rem_notice'").fetchone()[0] == "cancelled"
    # Schedules are not auto-confirmed; the target revision only becomes a pending update.
    entry = conn.execute("SELECT item_revision, status, title FROM schedule_entries WHERE id = ?",
                         (schedule_id,)).fetchone()
    assert tuple(entry) == (1, "confirmed", "参加合成讲座")

    # Same decision replay works even though the notice item was deleted.
    again = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "accept", "item_revision": notice_revision,
    })
    assert again.status_code == 200 and again.json() == first
    assert client.get(f"/api/items/{notice}").status_code == 404
    assert client.get(f"/api/items/{target}").json()["change_candidate"] is None
    conn.close()


def test_update_accept_rejects_notice_referenced_by_schedule_but_reject_still_works(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "合成讲座", "2026-12-06T19:00:00+08:00")
    _schedule(client, notice)
    ident = _candidate(conn, notice, 1, "update", [target])
    user = client.get(f"/api/items/{notice}").json()["change_candidate"]
    assert user["acceptable"] is False

    refused = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "accept", "item_revision": 1,
    })
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "CANDIDATE_NOT_ACCEPTABLE"
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 2

    rejected = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "reject", "item_revision": 1,
    })
    assert rejected.status_code == 200
    assert rejected.json()["candidate"]["status"] == "rejected"
    assert rejected.json()["results"] == {
        "merged_into": None, "target_item_ids": [], "schedule_ids_cancelled": [],
        "reminder_ids_cancelled": [], "notification_id": None,
    }
    # Rejection changed nothing else.
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 2
    assert conn.execute("SELECT lifecycle_status FROM items WHERE id = ?", (target,)).fetchone()[0] == "active"
    conn.close()


def test_update_accept_does_not_bump_revision_when_content_is_identical(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "合成讲座", "2026-12-05T19:00:00+08:00")
    # Same title/time/venue/content except evidence source id and change_info.
    ident = _candidate(conn, notice, 1, "update", [target])
    # Make source ids identical in content? evidence differs (source id) -> content changes.
    # Instead compare a target with no evidence and a notice with no content differences.
    conn.execute("UPDATE items SET evidence_json = '[]' WHERE id IN (?, ?)", (target, notice))
    conn.execute("UPDATE items SET summary = '合成摘要', eligibility_text = '面向全校', "
                 "category = '讲座', relevance = 'opportunity', review_status = 'ready', "
                 "review_reasons_json = '[]', change_info_json = NULL WHERE id IN (?, ?)",
                 (target, notice))
    conn.commit()
    response = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "accept", "item_revision": 1,
    })
    assert response.status_code == 200, response.text
    assert response.json()["results"]["merged_into"] == target
    row = conn.execute("SELECT revision FROM items WHERE id = ?", (target,)).fetchone()
    assert row[0] == 1
    assert response.json()["results"]["notification_id"] is None
    conn.close()


def test_decision_validation_and_preconditions(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "取消通知：合成讲座", "2026-12-06T19:00:00+08:00")
    ident = _candidate(conn, notice, 1, "cancellation", [target])

    # Invalid bodies.
    for body in (
        {},
        {"candidate_id": ident, "decision": "maybe", "item_revision": 1},
        {"candidate_id": ident, "decision": "accept", "item_revision": 0},
        {"candidate_id": ident, "decision": "reject", "item_revision": 1, "unknown": 1},
        {"candidate_id": ident, "decision": "accept", "item_revision": 1, "impact_token": ""},
    ):
        response = client.post(f"/api/items/{notice}/change-decision", json=body)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_CHANGE_DECISION"

    # Cancellation accept requires the impact token.
    missing = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "accept", "item_revision": 1,
    })
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "INVALID_CHANGE_DECISION"

    # Unknown candidate / item.
    assert client.post("/api/items/item_missing/change-decision", json={
        "candidate_id": ident, "decision": "reject", "item_revision": 1,
    }).json()["error"]["code"] == "ITEM_NOT_FOUND"
    assert client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": "cand_missing", "decision": "reject", "item_revision": 1,
    }).json()["error"]["code"] == "CANDIDATE_NOT_FOUND"

    # Stale revision (item revision changed after the candidate was created).
    conn.execute("UPDATE items SET revision = 2 WHERE id = ?", (notice,))
    conn.commit()
    stale = client.post(f"/api/items/{notice}/change-decision", json={
        "candidate_id": ident, "decision": "reject", "item_revision": 1,
    })
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "ITEM_REVISION_STALE"
    conn.close()


def test_candidate_acceptability_matrix_and_read_only_targets(client):
    conn = _conn(client)
    _src1, target = _ingest(conn, 1, "合成讲座")
    _src2, notice = _ingest(conn, 2, "通用通知", "2026-12-06T19:00:00+08:00")

    def check(change_type: str, related: list[str], expected: bool):
        conn.execute("DELETE FROM change_candidates")
        conn.commit()
        ident = _candidate(conn, notice, 1, change_type, related)
        candidate = client.get(f"/api/items/{notice}").json()["change_candidate"]
        assert candidate["acceptable"] is expected
        if not expected:
            response = client.post(f"/api/items/{notice}/change-decision", json={
                "candidate_id": ident, "decision": "accept", "item_revision": 1,
                **({"impact_token": "0" * 64} if change_type == "cancellation" else {}),
            })
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "CANDIDATE_NOT_ACCEPTABLE"
        return ident

    # Multiple targets, empty targets, missing target and cross-kind target are read-only.
    other = _ingest(conn, 3, "合成讲座", "2026-12-07T19:00:00+08:00")[1]
    cross_kind = _ingest(conn, 4, "通用通知", "2026-12-07T19:00:00+08:00",
                         kind="general_notice")[1]
    check("update", [target, other], False)
    check("update", [], False)
    check("update", ["item_missing"], False)
    check("update", [cross_kind], False)  # kinds differ: activity vs general_notice
    # Same-kind active target is acceptable for update.
    check("update", [target], True)
    # Inactive target is not acceptable.
    conn.execute("UPDATE items SET lifecycle_status = 'cancelled' WHERE id = ?", (target,))
    conn.commit()
    check("update", [target], False)
    conn.close()


# ---------------------------------------------------------------- migration

def test_change_candidates_table_has_its_own_backup(tmp_path):
    path = tmp_path / "old.db"
    old_schema = SCHEMA.split("CREATE TABLE IF NOT EXISTS change_candidates")[0]
    conn = connect(path)
    conn.executescript(old_schema)
    conn.execute("INSERT INTO database_mode VALUES (1, 'fixture')")
    conn.execute(
        "INSERT INTO items (id, kind, relevance, title, updated_at) "
        "VALUES ('item_x', 'activity', 'opportunity', '合成讲座', '2026-12-15T00:00:00+08:00')"
    )
    conn.commit()
    init_db(conn, "fixture")
    backup_path = tmp_path / "old.db.pre-change-candidates-v03.bak"
    assert backup_path.is_file()
    import sqlite3
    backup = sqlite3.connect(backup_path)
    assert backup.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'change_candidates'"
    ).fetchone() is None
    assert backup.execute("SELECT title FROM items").fetchone()[0] == "合成讲座"
    backup.close()
    assert conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'change_candidates'"
    ).fetchone() is not None
    # Re-running initialization keeps the existing backup and data.
    init_db(conn, "fixture")
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    conn.close()
