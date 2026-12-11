from __future__ import annotations

import copy
import unittest

try:
    from app.matching import analyze_item, suggest_item_links
except ModuleNotFoundError:  # Run from repository root before/without backend cwd.
    from backend.app.matching import analyze_item, suggest_item_links


ITEM = {
    "kind": "activity", "title": "[合成] AI交流讲座", "start_at": "2026-12-09T19:00:00+08:00",
    "end_at": "2026-12-09T20:00:00+08:00", "due_at": "2026-12-08T18:00:00+08:00",
    "eligibility_text": "面向全校学生", "review_status": "needs_review",
}


def context(**overrides):
    result = {
        "now": "2026-12-07T08:00:00+08:00", "timezone": "Asia/Shanghai",
        "preferences": {"interests": ["人工智能"], "background_text": "", "commute_buffer_minutes": 15},
        "schedule_entries": [], "schedule_coverage_complete": False,
    }
    result.update(overrides)
    return result


class MatchingTests(unittest.TestCase):
    def test_overlapping_confirmed_schedule_is_conflict_eligibility_unknown(self):
        schedule = [{
            "id": "existing-1", "entry_type": "course", "title": "[合成] 示例课程",
            "start_at": "2026-12-09T18:30:00+08:00", "end_at": "2026-12-09T20:30:00+08:00",
            "status": "confirmed",
        }]
        result = analyze_item(ITEM, context(schedule_entries=schedule))
        self.assertEqual(result["time_conflict"], "conflict")
        self.assertEqual(result["eligibility_status"], "unknown")
        self.assertTrue(any("已确认安排重叠" in reason for reason in result["reasons"]))
        self.assertTrue(any("资格" in reason for reason in result["reasons"]))

    def test_free_text_that_looks_qualifying_still_does_not_prove_eligibility(self):
        preferences = {"background_text": "我是全校学生", "commute_buffer_minutes": 0}
        result = analyze_item(ITEM, context(preferences=preferences, schedule_coverage_complete=True))
        self.assertEqual(result["eligibility_status"], "unknown")
        self.assertTrue(any("需用户确认" in reason for reason in result["reasons"]))

    def test_missing_end_stays_unknown_even_with_empty_complete_schedule(self):
        item = {**ITEM, "end_at": None}
        result = analyze_item(item, context(schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "unknown")

    def test_empty_schedule_without_coverage_proof_is_unknown_not_free(self):
        result = analyze_item(ITEM, context())
        self.assertEqual(result["time_conflict"], "unknown")
        self.assertTrue(any("不能断言无冲突" in reason for reason in result["reasons"]))

    def test_free_requires_explicit_complete_schedule_coverage(self):
        result = analyze_item(ITEM, context(schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "free")
        self.assertEqual(result["eligibility_status"], "unknown")

    def test_tentative_overlap_is_unknown_not_conflict_or_free(self):
        schedule = [{
            "id": "tentative-1", "title": "[合成] 暂定事项",
            "start_at": "2026-12-09T19:15:00+08:00", "end_at": "2026-12-09T20:15:00+08:00",
            "status": "tentative",
        }]
        result = analyze_item(ITEM, context(schedule_entries=schedule, schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "unknown")

    def test_cancelled_schedule_entry_is_ignored(self):
        schedule = [{
            "id": "cancelled-1", "title": "[合成] 已取消课程",
            "start_at": "2026-12-09T18:30:00+08:00", "end_at": "2026-12-09T20:30:00+08:00",
            "status": "cancelled",
        }]
        result = analyze_item(ITEM, context(schedule_entries=schedule, schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "free")

    def test_item_does_not_conflict_with_its_own_accepted_schedule_entry(self):
        item = {**ITEM, "id": "item-1"}
        schedule = [{
            "id": "entry-1", "item_id": "item-1", "entry_type": "accepted_item",
            "title": ITEM["title"], "start_at": ITEM["start_at"], "end_at": ITEM["end_at"],
            "status": "confirmed",
        }]
        result = analyze_item(item, context(schedule_entries=schedule, schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "free")

    def test_commute_buffer_is_not_claimed_as_route_duration(self):
        result = analyze_item(ITEM, context(schedule_coverage_complete=True))
        self.assertTrue(any("不代表真实路线耗时" in reason for reason in result["reasons"]))

    def test_unique_existing_candidate_is_proposed_for_review_only(self):
        draft = {
            "title": "[合成] AI交流讲座改期", "review_status": "ready",
            "change_info": {"change_type": "update", "related_item_ids": [], "reasons": ["新时间"]},
        }
        candidates = [{"id": "item-lecture-1", "title": "[合成] AI交流讲座", "revision": 3}]
        result = suggest_item_links(draft, candidates)
        self.assertEqual(result["related_item_ids"], ["item-lecture-1"])
        self.assertEqual(result["change_type"], "update")
        self.assertEqual(result["review_status"], "needs_review")
        self.assertTrue(any("不自动修改已确认日程" in reason for reason in result["reasons"]))

    def test_exact_same_title_proposes_duplicate_not_automatic_merge(self):
        result = suggest_item_links(
            {"title": "[合成] AI交流讲座", "review_status": "ready"},
            [{"id": "existing-1", "title": "[合成] AI交流讲座"}],
        )
        self.assertEqual(result["related_item_ids"], ["existing-1"])
        self.assertEqual(result["change_type"], "duplicate")
        self.assertEqual(result["review_status"], "needs_review")

    def test_supplement_change_type_is_preserved_as_candidate(self):
        result = suggest_item_links(
            {"title": "[合成] AI交流讲座补充", "change_info": {"change_type": "supplement", "related_item_ids": []}},
            [{"id": "existing-1", "title": "[合成] AI交流讲座"}],
        )
        self.assertEqual(result["related_item_ids"], ["existing-1"])
        self.assertEqual(result["change_type"], "supplement")
        self.assertEqual(result["review_status"], "needs_review")

    def test_suggested_ids_are_always_subset_of_supplied_candidates(self):
        draft = {
            "title": "[合成] AI交流讲座取消", "change_info": {
                "change_type": "cancellation", "related_item_ids": ["made-up-id"], "reasons": []
            },
        }
        candidates = [{"id": "real-id", "title": "[合成] AI交流讲座"}]
        result = suggest_item_links(draft, candidates)
        self.assertEqual(result["related_item_ids"], [])
        self.assertTrue(set(result["related_item_ids"]).issubset({"real-id"}))

    def test_ambiguous_exact_title_candidates_are_not_auto_linked(self):
        draft = {"title": "[合成] AI交流讲座改期", "change_info": {"change_type": "update", "related_item_ids": []}}
        candidates = [{"id": "a", "title": "[合成] AI交流讲座"}, {"id": "b", "title": "[合成] AI交流讲座"}]
        result = suggest_item_links(draft, candidates)
        self.assertEqual(result["related_item_ids"], [])
        self.assertEqual(result["review_status"], "needs_review")

    def test_cancellation_with_explicit_candidate_stays_a_review_proposal(self):
        draft = {"title": "[合成] AI交流讲座取消", "change_info": {
            "change_type": "cancellation", "related_item_ids": ["existing-1"], "reasons": ["来源明示取消"]
        }}
        result = suggest_item_links(draft, [{"id": "existing-1", "title": "[合成] AI交流讲座", "revision": 2}])
        self.assertEqual(result["related_item_ids"], ["existing-1"])
        self.assertEqual(result["change_type"], "cancellation")
        self.assertEqual(result["review_status"], "needs_review")
        self.assertTrue(any("不自动修改已确认日程" in reason for reason in result["reasons"]))

    def test_cancellation_ambiguity_and_untrusted_id_do_not_select_a_candidate(self):
        draft = {"title": "[合成] AI交流讲座取消", "change_info": {
            "change_type": "cancellation", "related_item_ids": ["not-provided"], "reasons": []
        }}
        candidates = [{"id": "a", "title": "[合成] AI交流讲座"}, {"id": "b", "title": "[合成] AI交流讲座"}]
        result = suggest_item_links(draft, candidates)
        self.assertEqual(result["related_item_ids"], [])
        self.assertEqual(result["change_type"], "cancellation")
        self.assertEqual(result["review_status"], "needs_review")
        self.assertTrue(any("候选" in reason for reason in result["reasons"]))

    def test_analysis_and_link_suggestions_do_not_mutate_inputs(self):
        item = copy.deepcopy(ITEM)
        ctx = context(schedule_coverage_complete=True)
        draft = {"title": "[合成] AI交流讲座改期", "change_info": {"change_type": "update", "related_item_ids": []}}
        candidates = [{"id": "existing-1", "title": "[合成] AI交流讲座"}]
        originals = copy.deepcopy((item, ctx, draft, candidates))
        analyze_item(item, ctx)
        suggest_item_links(draft, candidates)
        self.assertEqual((item, ctx, draft, candidates), originals)

    def test_malformed_change_type_does_not_crash(self):
        draft = {"title": "[合成] AI交流讲座更新", "change_info": {"change_type": ["update"], "related_item_ids": []}}
        result = suggest_item_links(draft, [{"id": "candidate-1", "title": "[合成] AI交流讲座"}])
        self.assertEqual(result["change_type"], "update")
        self.assertEqual(result["related_item_ids"], ["candidate-1"])
        self.assertEqual(result["review_status"], "needs_review")

    def test_non_change_with_no_candidates_does_not_invent_relationship(self):
        result = suggest_item_links({"title": "[合成] 一般通知", "review_status": "ready"}, [])
        self.assertEqual(result["related_item_ids"], [])
        self.assertEqual(result["change_type"], "unknown")
        self.assertEqual(result["review_status"], "ready")

    def test_non_string_schedule_status_is_incomplete_and_does_not_crash(self):
        for malformed_status in (["confirmed"], {"state": "confirmed"}):
            with self.subTest(status=malformed_status):
                schedule = [{
                    "id": "bad-status", "title": "[合成] 状态异常安排",
                    "start_at": "2026-12-09T18:30:00+08:00", "end_at": "2026-12-09T20:30:00+08:00",
                    "status": malformed_status,
                }]
                result = analyze_item(ITEM, context(schedule_entries=schedule, schedule_coverage_complete=True))
                self.assertEqual(result["time_conflict"], "unknown")
                self.assertTrue(any("状态类型无效" in reason for reason in result["reasons"]))

    def test_other_explicit_conflict_remains_conflict_alongside_malformed_status(self):
        schedule = [
            {"id": "bad-status", "title": "[合成] 状态异常", "start_at": ITEM["start_at"], "end_at": ITEM["end_at"], "status": {"state": "confirmed"}},
            {"id": "confirmed", "title": "[合成] 已确认课程", "start_at": "2026-12-09T18:30:00+08:00", "end_at": "2026-12-09T20:30:00+08:00", "status": "confirmed"},
        ]
        result = analyze_item(ITEM, context(schedule_entries=schedule, schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "conflict")
        self.assertTrue(any("状态类型无效" in reason for reason in result["reasons"]))
        self.assertTrue(any("已确认安排重叠" in reason for reason in result["reasons"]))

    def test_invalid_schedule_datetime_cannot_prove_free(self):
        schedule = [{
            "id": "broken", "title": "未知安排", "start_at": "下周", "end_at": None,
            "status": "confirmed",
        }]
        result = analyze_item(ITEM, context(schedule_entries=schedule, schedule_coverage_complete=True))
        self.assertEqual(result["time_conflict"], "unknown")


if __name__ == "__main__":
    unittest.main()
