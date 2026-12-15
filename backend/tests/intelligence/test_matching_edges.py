"""Golden expectation batch 3: suggest_item_links edge behaviors.

Covers the matching edges named in PR #46's review: partial out-of-bounds
filtering of explicit IDs, keyword-derived change types without change_info,
normalized title matching across case/whitespace/marker differences, explicit
multi-ID ambiguity visibility, and deterministic repeat calls.

All inputs are synthetic and passed directly as dicts (no model injection):
these cases verify deterministic matching only; they do not measure
real-model accuracy.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

try:
    from app.matching import suggest_item_links
except ModuleNotFoundError:  # Run from repository root before backend cwd.
    from backend.app.matching import suggest_item_links

EDGE_FIXTURE = Path(__file__).with_name("candidate_matching_edges.json")


class CandidateMatchingEdgeTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(EDGE_FIXTURE.read_text(encoding="utf-8"))

    def _run(self, name: str) -> dict:
        case = self.case["cases"][name]
        draft = case["draft"]
        candidates = case["candidates"]
        before = copy.deepcopy(candidates)
        proposal = suggest_item_links(draft, candidates)
        # C proposes only; it never mutates stored candidates.
        self.assertEqual(candidates, before)
        expected = case["expected"]
        self.assertEqual(proposal["change_type"], expected["change_type"], name)
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"], name)
        self.assertEqual(proposal["review_status"], expected["review_status"], name)
        self.assertIn(expected["reason_contains"], " ".join(proposal["reasons"]), name)
        return proposal

    def test_update_with_explicit_in_bounds_id(self):
        # One legal explicit ID plus one out-of-bounds ID: the legal subset is
        # proposed, the unknown ID is dropped without guessing a replacement.
        self._run("update_with_explicit_in_bounds_id")

    def test_explicit_ids_all_out_of_bounds_propose_nothing(self):
        # Every supplied ID is unknown: nothing is proposed and title matching
        # is skipped entirely (the supplied relation is stale, not a hint).
        # The draft title normalizes to a unique candidate title on purpose:
        # if the implementation fell back to title matching here, this test
        # would fail with a proposed relation instead of passing silently.
        self._run("explicit_ids_all_out_of_bounds_propose_nothing")

    def test_explicit_multiple_ids_stay_visible(self):
        # Two legal explicit IDs keep the ambiguity visible for human review
        # instead of silently picking one.
        self._run("explicit_multiple_ids_stay_visible")

    def test_update_keyword_without_change_info_matches_unique_title(self):
        self._run("update_keyword_without_change_info_matches_unique_title")

    def test_cancellation_keyword_without_change_info_matches_unique_title(self):
        self._run("cancellation_keyword_without_change_info_matches_unique_title")

    def test_normalized_title_ignores_case_whitespace_and_marks(self):
        # "[场次] ai lecture  2026" and "[通知] AI Lecture 2026" normalize to
        # the same key (prefix marker stripped, casefolded, whitespace removed);
        # neither title carries a change keyword after prefix stripping, so the
        # unique exact match is promoted to "duplicate" for human review.
        self._run("normalized_title_ignores_case_whitespace_and_marks")

    def test_update_prefix_marker_triggers_keyword(self):
        # Anchors that keyword classification scans the raw title including a
        # prefix marker: "[更新] 校园创意讲座" carries no change word outside
        # the stripped prefix, yet classifies as update (and proposes the one
        # uniquely matched candidate). _normalized_title strips the prefix for
        # matching, but that strip does not apply to keyword detection.
        self._run("update_prefix_marker_triggers_keyword")

    def test_empty_candidates_guess_nothing_for_update(self):
        self._run("empty_candidates_guess_nothing_for_update")

    def test_repeat_calls_are_deterministic(self):
        # Every case produces byte-identical proposals across repeated calls.
        for name in self.case["cases"]:
            case = self.case["cases"][name]
            draft = copy.deepcopy(case["draft"])
            candidates = copy.deepcopy(case["candidates"])
            first = suggest_item_links(copy.deepcopy(draft), copy.deepcopy(candidates))
            second = suggest_item_links(copy.deepcopy(draft), copy.deepcopy(candidates))
            self.assertEqual(first, second, name)


if __name__ == "__main__":
    unittest.main()
