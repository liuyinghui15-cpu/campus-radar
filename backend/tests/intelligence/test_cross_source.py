"""Golden expectation batch 4: cross-source extraction and linking (#53 frozen protocol).

Sources from multiple source_types (wechat/wecom/website/email) flow through
``normalize_source -> extract_items -> suggest_item_links`` exactly as B's
multisource storage layer will feed them. Verifies:

- normalize preserves ``source_type``/``data_mode`` and allows an empty
  ``subject`` (wechat short messages);
- extraction invariants hold per source type: verbatim quotes from
  ``body_text``, action_url traced to ``links``;
- cross-source linking: a wecom cancellation notice proposes the single
  matching email activity; two same-title activities from different sources
  keep the ambiguity visible (related_item_ids stays empty).

All inputs are synthetic and the model outputs are injected fixtures; these
cases verify deterministic field/evidence/ambiguity handling only, they do not
measure real-model accuracy.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

try:
    from app.extraction import extract_items, reset_model_client, set_model_client
    from app.extraction.normalize import normalize_source
    from app.matching import suggest_item_links
except ModuleNotFoundError:  # Run from repository root before backend cwd.
    from backend.app.extraction import (
        extract_items, reset_model_client, set_model_client,
    )
    from backend.app.extraction.normalize import normalize_source
    from backend.app.matching import suggest_item_links

CROSS_FIXTURE = Path(__file__).with_name("cross_source_extract_match.json")


class CrossSourceExtractMatchTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(CROSS_FIXTURE.read_text(encoding="utf-8"))
        reset_model_client()

    def tearDown(self):
        reset_model_client()

    def _sources(self) -> dict:
        return {s["source_id"]: s for s in self.case["sources"]}

    def _extract(self, source_id: str) -> dict:
        source = self._sources()[source_id]
        output = self.case["model_outputs"][source_id]
        set_model_client(lambda _prompt, value=output: value)
        items = extract_items(source)["items"]
        self.assertEqual(len(items), len(output["items"]))
        return items[0]

    def _proposal_for(self, draft: dict, candidates: list[dict]) -> dict:
        before = copy.deepcopy(candidates)
        proposal = suggest_item_links(draft, candidates)
        # C proposes only; it never mutates stored candidates.
        self.assertEqual(candidates, before)
        return proposal

    def test_normalize_preserves_source_type_data_mode_and_empty_subject(self):
        source = self._sources()["wechat-task-short"]
        normalized = normalize_source(source)
        self.assertEqual(normalized["source_type"], "wechat")
        self.assertEqual(normalized["data_mode"], "fixture")
        self.assertEqual(normalized["subject"], "")
        # body_text passes through untouched: quotes stay verbatim-checkable.
        self.assertEqual(normalized["body_text"], source["body_text"])

    def test_wechat_short_message_extracts_task_with_body_quotes(self):
        source = self._sources()["wechat-task-short"]
        output = self.case["model_outputs"]["wechat-task-short"]
        set_model_client(lambda _prompt, value=output: value)
        items = extract_items(source)["items"]
        expected = self.case["human_expected"]["wechat_short_message"]
        self.assertEqual(len(items), expected["items"])
        self.assertEqual(items[0]["kind"], expected["kind"])
        # No subject on wechat short messages: every quote must come from body.
        for row in items[0]["evidence"]:
            self.assertIn(row["quote"], source["body_text"])
        self.assertTrue(expected["evidence_all_in_body"])

    def test_website_page_action_url_is_traced_to_links(self):
        source = self._sources()["website-open-day"]
        output = self.case["model_outputs"]["website-open-day"]
        set_model_client(lambda _prompt, value=output: value)
        items = extract_items(source)["items"]
        expected = self.case["human_expected"]["website_url_traceability"]
        self.assertEqual(items[0]["action_url"], expected["action_url"])
        self.assertIn(items[0]["action_url"], source["links"])
        self.assertTrue(expected["url_in_links"])

    def test_cross_source_cancellation_links_unique_email_activity(self):
        # The wecom cancellation draft proposes the single matching activity
        # that arrived via email: same normalized title, different source_type.
        cancel = self._extract("wecom-lecture-cancel")
        self.assertEqual(cancel["change_info"]["change_type"], "cancellation")
        self.assertEqual(cancel["change_info"]["related_item_ids"], [])

        lecture = self._extract("email-lecture-original")
        candidate = {**lecture, "id": self.case["candidate_ids"]["email_lecture"], "revision": 1}
        proposal = self._proposal_for(cancel, [candidate])
        expected = self.case["human_expected"]["cross_source_cancellation_unique"]
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], expected["review_status"])

    def test_cross_source_ambiguous_same_title_stays_empty(self):
        # Two same-title activities from different sources (email + wecom):
        # the wecom forum cancellation normalizes to the SAME title as both
        # candidates, so the matcher faces genuine ambiguity and must keep
        # related_item_ids empty instead of guessing a target.
        cancel = self._extract("wecom-forum-cancel")
        forum_email = self._extract("email-forum-original")
        forum_wecom = self._extract("wecom-forum-copy")
        candidates = [
            {**forum_email, "id": self.case["candidate_ids"]["forum_email"], "revision": 1},
            {**forum_wecom, "id": self.case["candidate_ids"]["forum_wecom"], "revision": 1},
        ]
        # Falsifiability guard: the cancellation title and BOTH candidate
        # titles must normalize to the same key, or this case would pass for
        # the wrong reason (no match at all) instead of preserved ambiguity.
        from app.matching import _normalized_title
        cancel_key = _normalized_title(cancel["title"])
        self.assertEqual(cancel_key, _normalized_title("湾区创新论坛取消通知"))
        for candidate in candidates:
            self.assertEqual(cancel_key, _normalized_title(candidate["title"]))
        proposal = self._proposal_for(cancel, candidates)
        expected = self.case["human_expected"]["cross_source_ambiguous_same_title"]
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], expected["review_status"])


if __name__ == "__main__":
    unittest.main()
