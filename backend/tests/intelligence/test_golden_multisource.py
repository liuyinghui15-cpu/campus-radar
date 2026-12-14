from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

try:
    from app.extraction import extract_items, reset_model_client, set_model_client
    from app.matching import suggest_item_links
except ModuleNotFoundError:  # Run from repository root before backend cwd.
    from backend.app.extraction import extract_items, reset_model_client, set_model_client
    from backend.app.matching import suggest_item_links

FIXTURE_PATH = Path(__file__).with_name("multisource_same_title_reschedule.json")


class MultiSourceGoldenTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        reset_model_client()

    def tearDown(self):
        reset_model_client()

    def _extract(self, source: dict) -> dict:
        response = self.case["model_outputs"][source["source_id"]]
        set_model_client(lambda _prompt, value=response: value)
        return extract_items(source)["items"][0]

    def test_fixed_clock_same_title_change_does_not_touch_other_occurrence(self):
        sources = {source["source_id"]: source for source in self.case["sources"]}
        self.assertEqual(len(sources), 3)
        self.assertEqual(sources["mail-lecture-update-a"]["sent_at"], self.case["clock"])
        self.assertEqual(
            {source["source_type"] for source in self.case["sources"]}, {"email", "wecom"}
        )

        original_a = self._extract(sources["mail-lecture-original-a"])
        original_b = self._extract(sources["wecom-lecture-original-b"])
        update = self._extract(sources["mail-lecture-update-a"])
        expected = self.case["human_expected"]

        # Human annotation identifies the first occurrence by its old time;
        # the second same-title occurrence must retain its own independent time.
        self.assertEqual(original_a["start_at"], expected["changed_from"])
        self.assertEqual(original_b["start_at"], expected["unchanged_at"])
        self.assertEqual(update["start_at"], expected["changed_to"])
        self.assertEqual(update["change_info"]["change_type"], expected["change_type"])
        self.assertEqual(update["change_info"]["related_item_ids"], [])
        for evidence in update["evidence"]:
            self.assertIn(evidence["quote"], sources["mail-lecture-update-a"]["body_text"])

        candidates = [
            {**original_a, "id": self.case["candidate_ids"]["changed_item"], "revision": 1},
            {**original_b, "id": self.case["candidate_ids"]["unchanged_item"], "revision": 1},
        ]
        before = copy.deepcopy(candidates)
        self.assertEqual([candidate["title"] for candidate in candidates], [update["title"]] * 2)

        # The old-time clue is clear to a human, but the current C linker only
        # has a unique-title rule. It must defer rather than guess either ID.
        proposal = suggest_item_links(update, candidates)
        self.assertEqual(proposal["related_item_ids"], expected["automatic_related_item_ids"])
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["review_status"], expected["automatic_review_status"])
        self.assertTrue(any(expected["automatic_link_reason_contains"] in reason
                            for reason in proposal["reasons"]))
        self.assertEqual(candidates, before)  # C proposes only; it does not mutate stored items.


if __name__ == "__main__":
    unittest.main()
