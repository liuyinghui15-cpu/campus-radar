"""Golden: content_hash -> re-extraction -> revision/change notification (#53 promise).

The multisource storage layer resets ``extract_status`` to pending when a
source's content_hash changes and leaves it untouched otherwise (covered by
B's test_multisource.py). This batch verifies the promised CHAIN on top of that:
pending -> process_pending (C extraction) -> items revision bump -> change
notification with old/new visible values, plus the negative cases (unchanged
hash, identical extraction output, internal-only field change).

Inputs are synthetic; model outputs are injected via C's extraction seam
(``extraction.set_model_client``) so every draft passes the real
``extract_items`` validation (per-field evidence anchors included).
"""
from __future__ import annotations

import unittest

try:
    from app.db import connect, init_db
    from app.store import upsert_source_message
    from app.sync import process_pending
    from app.extraction import reset_model_client, set_model_client
except ModuleNotFoundError:  # Run from repository root before backend cwd.
    from backend.app.db import connect, init_db
    from backend.app.store import upsert_source_message
    from backend.app.sync import process_pending
    from backend.app.extraction import reset_model_client, set_model_client


def _message(**overrides):
    base = {
        "source_type": "website",
        "account": "website-public",
        "folder": "example.invalid",
        "external_id": "https://example.invalid/open-day",
        "channel_label": "example.invalid",
        "subject": "开放日安排",
        "sent_at": None,
        "received_at": None,
        "body_text": "校园开放日于2026年12月20日09:00至11:00在体育馆举行。",
        "links": ["https://example.invalid/open-day"],
        "coverage_note": "Public page visible text only.",
    }
    base.update(overrides)
    return base


def _draft(source_id, title="校园开放日", start_at="2026-12-20T09:00:00+08:00",
           end_at="2026-12-20T11:00:00+08:00",
           quote="2026年12月20日09:00至11:00",
           venue_quote="在体育馆举行", **overrides):
    draft = {
        "kind": "activity", "relevance": "opportunity", "title": title,
        "summary": "校园开放日参观活动。", "category": "活动", "start_at": start_at,
        "end_at": end_at, "due_at": None, "venue": "体育馆",
        "eligibility_text": None, "action_url": None,
        "review_status": "needs_review", "review_reasons": [],
        # Anchor rule: every non-null date/venue field carries its own
        # verbatim same-field quote (validated by extract_items).
        "evidence": [
            {"source_id": source_id, "field": "start_at", "quote": quote},
            {"source_id": source_id, "field": "end_at", "quote": quote},
            {"source_id": source_id, "field": "venue", "quote": venue_quote},
        ],
        "change_info": None,
    }
    draft.update(overrides)
    return draft


class ContentHashReextractGoldenTests(unittest.TestCase):
    def setUp(self):
        reset_model_client()
        self.conn = connect(":memory:")
        init_db(self.conn, "fixture")

    def tearDown(self):
        reset_model_client()
        self.conn.close()

    def _use_model(self, draft):
        # Inject through C's extraction seam: extract_items normalizes and
        # validates the draft for real (anchor rule included).
        set_model_client(lambda _prompt: {"items": [draft], "warnings": []})

    def _item_id(self, source_id):
        row = self.conn.execute(
            "SELECT i.id FROM items i JOIN item_sources s ON s.item_id = i.id "
            "WHERE s.source_id = ? ORDER BY i.id",
            (source_id,),
        ).fetchone()
        return row[0]

    def _revision(self, item_id):
        return self.conn.execute(
            "SELECT revision FROM items WHERE id = ?", (item_id,)
        ).fetchone()[0]

    def _change_notifications(self):
        return self.conn.execute(
            "SELECT * FROM notifications WHERE kind = 'change' ORDER BY id"
        ).fetchall()

    def _ingest(self):
        row = upsert_source_message(self.conn, **_message())
        source_id = row["source_id"]
        self._use_model(_draft(source_id))
        written, failed = process_pending(self.conn)
        self.assertEqual((written, failed), (1, 0))
        item_id = self._item_id(source_id)
        self.assertEqual(self._revision(item_id), 1)
        self.assertEqual(self._change_notifications(), [])
        return source_id, item_id

    def test_content_hash_change_reextracts_bumps_revision_and_notifies(self):
        source_id, item_id = self._ingest()

        # Same content again: hash unchanged -> not pending -> no re-extraction,
        # no revision bump, no notification.
        same = upsert_source_message(self.conn, **_message())
        self.assertEqual(same["extract_status"], "succeeded")
        written, failed = process_pending(self.conn)
        self.assertEqual((written, failed), (0, 0))
        self.assertEqual(self._revision(item_id), 1)
        self.assertEqual(self._change_notifications(), [])

        # Content changes -> hash changes -> pending -> re-extract with the new
        # date -> revision 2 and exactly one change notification (old -> new).
        changed = upsert_source_message(
            self.conn,
            **_message(body_text="校园开放日改期：2026年12月21日09:00至11:00在体育馆举行。"),
        )
        self.assertEqual(changed["extract_status"], "pending")
        self._use_model(_draft(
            source_id, start_at="2026-12-21T09:00:00+08:00",
            end_at="2026-12-21T11:00:00+08:00",
            quote="2026年12月21日09:00至11:00")
        )
        written, failed = process_pending(self.conn)
        self.assertEqual((written, failed), (1, 0))
        self.assertEqual(self._revision(item_id), 2)
        notes = self._change_notifications()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["item_id"], item_id)
        self.assertIn("开始时间：", notes[0]["body"])
        self.assertIn("2026-12-20T09:00+08:00", notes[0]["body"])
        self.assertIn("2026-12-21T09:00+08:00", notes[0]["body"])

    def test_content_hash_change_with_identical_extraction_keeps_revision(self):
        source_id, item_id = self._ingest()

        # Body changes (hash changes -> pending), but the extractor returns the
        # exact same item content: the upsert WHERE clause matches nothing, so
        # revision stays 1 and no change notification is written.
        changed = upsert_source_message(
            self.conn,
            **_message(body_text="校园开放日于2026年12月20日09:00至11:00在体育馆举行（页面已更新）。"),
        )
        self.assertEqual(changed["extract_status"], "pending")
        self._use_model(_draft(source_id))
        written, failed = process_pending(self.conn)
        self.assertEqual((written, failed), (1, 0))
        self.assertEqual(self._revision(item_id), 1)
        self.assertEqual(self._change_notifications(), [])

    def test_internal_only_change_bumps_revision_without_notification(self):
        source_id, item_id = self._ingest()

        # Body changes; the extractor returns the same visible fields but
        # longer verbatim quotes (same start/end fields, different quote text —
        # an internal field). evidence_json differs, so revision becomes 2, but
        # no visible field changed -> no notification.
        changed = upsert_source_message(
            self.conn,
            **_message(body_text="校园开放日于2026年12月20日09:00至11:00在体育馆举行，欢迎参加。"),
        )
        self.assertEqual(changed["extract_status"], "pending")
        self._use_model(_draft(source_id, quote="2026年12月20日09:00至11:00在体育馆举行"))
        written, failed = process_pending(self.conn)
        self.assertEqual((written, failed), (1, 0))
        self.assertEqual(self._revision(item_id), 2)
        self.assertEqual(self._change_notifications(), [])


if __name__ == "__main__":
    unittest.main()
