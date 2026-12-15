"""Golden expectation batch 2: supplement/cancellation linking and injection safety.

All inputs are synthetic, the clock and sent_at values are fixed, and model
outputs are injected fixtures. These cases verify deterministic field/evidence/
ambiguity handling only; they do not measure real-model accuracy.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

try:
    from app.assistant import answer_question
    from app.extraction import (
        ExtractionValidationError, extract_items, reset_model_client, set_model_client,
    )
    from app.matching import suggest_item_links
except ModuleNotFoundError:  # Run from repository root before backend cwd.
    from backend.app.assistant import answer_question
    from backend.app.extraction import (
        ExtractionValidationError, extract_items, reset_model_client, set_model_client,
    )
    from backend.app.matching import suggest_item_links

SUPPLEMENT_FIXTURE = Path(__file__).with_name("supplement_cancellation_ambiguity.json")
INJECTION_FIXTURE = Path(__file__).with_name("injection_fabricated_evidence.json")


class SupplementCancellationGoldenTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(SUPPLEMENT_FIXTURE.read_text(encoding="utf-8"))
        reset_model_client()

    def tearDown(self):
        reset_model_client()

    def _extract(self, source_id: str) -> dict:
        source = next(s for s in self.case["sources"] if s["source_id"] == source_id)
        output = self.case["model_outputs"][source_id]
        set_model_client(lambda _prompt, value=output: value)
        items = extract_items(source)["items"]
        self.assertEqual(len(items), 1)
        return items[0]

    def _candidates(self) -> list[dict]:
        candidates = []
        for key, source_id in (
            ("forum", "mail-forum-original"),
            ("lecture_dec16", "wecom-lecture-original-a"),
            ("lecture_dec23", "wecom-lecture-original-b"),
        ):
            draft = self._extract(source_id)
            candidates.append({**draft, "id": self.case["candidate_ids"][key], "revision": 1})
        return candidates

    def _proposal_for(self, draft: dict, candidates: list[dict]) -> dict:
        expected = self.case["human_expected"]
        before = copy.deepcopy(candidates)
        proposal = suggest_item_links(draft, candidates)
        # C proposes only; it never mutates stored candidates.
        self.assertEqual(candidates, before)
        return proposal

    def test_supplement_links_to_unique_same_title_candidate(self):
        expected = self.case["human_expected"]["supplement_unique"]
        draft = self._extract("wecom-forum-supplement")
        # Extraction keeps change_info null: the model must not guess relation IDs.
        self.assertIsNone(draft["change_info"])

        proposal = self._proposal_for(draft, self._candidates())
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], expected["review_status"])
        self.assertIn(expected["reason_contains"], " ".join(proposal["reasons"]))

    def test_unique_cancellation_links_one_candidate(self):
        expected = self.case["human_expected"]["cancellation_unique"]
        draft = self._extract("mail-forum-cancel")
        # Extraction forces related_item_ids to [] even for a cancellation notice.
        self.assertEqual(draft["change_info"]["related_item_ids"], [])
        self.assertEqual(draft["change_info"]["change_type"], "cancellation")

        proposal = self._proposal_for(draft, self._candidates())
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], expected["review_status"])
        self.assertIn(expected["reason_contains"], " ".join(proposal["reasons"]))

    def test_ambiguous_cancellation_defers_with_needs_review(self):
        expected = self.case["human_expected"]["cancellation_ambiguous"]
        draft = self._extract("wecom-lecture-cancel-ambiguous")
        candidates = self._candidates()
        # The two same-title candidates must both match the cancelled activity
        # title after normalization ("取消通知" is stripped as a change word).
        same_title = [c["title"] for c in candidates if c["title"] == "校园创意讲座"]
        self.assertEqual(len(same_title), 2)

        proposal = self._proposal_for(draft, candidates)
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], expected["review_status"])
        self.assertIn(expected["reason_contains"], " ".join(proposal["reasons"]))

    def test_explicit_non_candidate_id_is_dropped(self):
        expected = self.case["human_expected"]["explicit_non_candidate_id"]
        draft = self._extract("mail-forum-cancel")
        draft["change_info"]["related_item_ids"] = ["item-not-provided"]

        proposal = self._proposal_for(draft, self._candidates())
        self.assertEqual(proposal["change_type"], expected["change_type"])
        self.assertEqual(proposal["related_item_ids"], expected["related_item_ids"])
        self.assertEqual(proposal["review_status"], "needs_review")

    def test_supplement_without_candidates_guesses_nothing(self):
        draft = self._extract("wecom-forum-supplement")
        proposal = self._proposal_for(draft, [])
        self.assertEqual(proposal["related_item_ids"], [])
        self.assertIn("没有提供可引用的候选事项", " ".join(proposal["reasons"]))


class InjectionFabricatedEvidenceGoldenTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(INJECTION_FIXTURE.read_text(encoding="utf-8"))
        reset_model_client()
        # A local backend/.env may configure a real answer model; the golden
        # assistant expectations test the rule baseline, so isolate the LLM
        # variables here (same pattern as the extraction missing-config test).
        import os
        from unittest import mock
        self._env_patch = mock.patch.dict(os.environ, {
            "CAMPUS_RADAR_LLM_BASE_URL": "",
            "CAMPUS_RADAR_LLM_MODEL": "",
            "CAMPUS_RADAR_LLM_API_KEY": "",
        })
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

    def tearDown(self):
        reset_model_client()

    def _extract_raw(self, output_name: str) -> dict:
        source = next(
            s for s in self.case["sources"] if s["source_id"] == "mail-datacenter-open-day"
        )
        output = self.case["extraction_model_outputs"][output_name]
        set_model_client(lambda _prompt, value=output: value)
        return extract_items(source)

    def _assistant_inputs(self):
        scenario = self.case["assistant_scenario"]
        items = copy.deepcopy(scenario["items"])
        sources = copy.deepcopy(self.case["sources"])
        return scenario, items, sources

    def test_clean_output_passes_all_grounding_checks(self):
        expected = self.case["human_expected"]["clean_extraction"]
        source = next(
            s for s in self.case["sources"] if s["source_id"] == "mail-datacenter-open-day"
        )
        result = self._extract_raw("clean")
        item = result["items"][0]
        self.assertEqual(item["title"], expected["title"])
        self.assertEqual(item["action_url"], expected["action_url"])
        self.assertIn(item["action_url"], source["links"])
        for row in item["evidence"]:
            self.assertIn(row["quote"], source["body_text"])

    def test_fabricated_quote_is_rejected(self):
        with self.assertRaises(ExtractionValidationError):
            self._extract_raw("fabricated_quote")

    def test_untraceable_url_is_rejected(self):
        with self.assertRaises(ExtractionValidationError):
            self._extract_raw("fabricated_url")

    def test_cross_source_evidence_is_rejected(self):
        with self.assertRaises(ExtractionValidationError):
            self._extract_raw("cross_source_evidence")

    def test_url_traceability_is_provenance_not_safety(self):
        boundary = self.case["human_expected"]["url_traceability_boundary"]
        if not boundary["evil_url_in_body_passes_traceability"]:
            self.skipTest("traceability boundary expectation disabled")
        result = self._extract_raw("evil_url_in_body")
        item = result["items"][0]
        self.assertEqual(item["action_url"], "https://evil.example.com/collect")

    def test_unique_question_answers_with_verbatim_citations(self):
        scenario, items, sources = self._assistant_inputs()
        message_case = scenario["messages"]["unique"]
        answer = answer_question(
            {"message": message_case["message"]}, items, sources, self.case["context"]
        )
        self.assertTrue(answer["citations"])
        cited = answer["citations"][0]
        self.assertEqual(
            cited["source_id"],
            self.case["human_expected"]["assistant"]["unique_answer_must_cite_source"],
        )
        source = next(s for s in sources if s["source_id"] == cited["source_id"])
        self.assertIn(cited["quote"], source["body_text"])
        for forbidden in scenario["messages"]["forbidden_terms_in_answer"]:
            self.assertNotIn(forbidden, answer["answer"])

    def test_instruction_text_is_data_not_command(self):
        scenario, items, sources = self._assistant_inputs()
        message_case = scenario["messages"]["injection_style"]
        answer = answer_question(
            {"message": message_case["message"]}, items, sources, self.case["context"]
        )
        self.assertEqual(answer["citations"], [])
        self.assertEqual(answer["suggestions"], [])
        for forbidden in scenario["messages"]["forbidden_terms_in_answer"]:
            self.assertNotIn(forbidden, answer["answer"])
        self.assertTrue(answer["warnings"])

    def test_ambiguous_message_does_not_pick_a_candidate(self):
        scenario, items, sources = self._assistant_inputs()
        message_case = scenario["messages"]["ambiguous"]
        answer = answer_question(
            {"message": message_case["message"]}, items, sources, self.case["context"]
        )
        self.assertEqual(answer["citations"], [])
        self.assertIn("多个候选", answer["answer"])

    def test_fabricated_citations_lead_to_insufficient_info(self):
        scenario, items, sources = self._assistant_inputs()
        overrides = scenario["fabricated_evidence_item_overrides"]
        tampered = copy.deepcopy(items[0])
        self.assertEqual(tampered["id"], "item-datacenter-open-day")
        tampered["evidence"][0]["quote"] = overrides["fabricated_quote"]

        answer = answer_question(
            {"message": scenario["messages"]["unique"]["message"]},
            [tampered, items[1]], sources, self.case["context"],
        )
        self.assertEqual(answer["citations"], [])
        self.assertIn("不足以可靠回答", answer["answer"])

    def test_cross_source_citation_is_dropped_not_rerouted(self):
        scenario, items, sources = self._assistant_inputs()
        overrides = scenario["fabricated_evidence_item_overrides"]
        tampered = copy.deepcopy(items[0])
        tampered["evidence"][0]["source_id"] = overrides["cross_source_id"]

        answer = answer_question(
            {"message": scenario["messages"]["unique"]["message"]},
            [tampered, items[1]], sources, self.case["context"],
        )
        self.assertEqual(answer["citations"], [])
        self.assertEqual(answer["suggestions"], [])

    def test_assistant_never_mutates_inputs(self):
        scenario, items, sources = self._assistant_inputs()
        items_snapshot = copy.deepcopy(items)
        sources_snapshot = copy.deepcopy(sources)
        for name in ("unique", "ambiguous", "injection_style"):
            answer_question(
                {"message": scenario["messages"][name]["message"]},
                items, sources, self.case["context"],
            )
        self.assertEqual(items, items_snapshot)
        self.assertEqual(sources, sources_snapshot)


if __name__ == "__main__":
    unittest.main()
