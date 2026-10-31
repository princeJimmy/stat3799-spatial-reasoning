"""Offline, invented declarations inspired by old pilot failure types.

These are parser/policy examples, NOT model responses, human labels, or visual
ground truth. Tests neither read reference answers nor call the API.
"""
import copy
import json
import unittest
from unittest.mock import patch

from integration_protocol import INTEGRATION_INSTRUCTION, audit_review, parse_review


FRAMES = ["101", "202", "303", "404", "505", "606", "707", "808"]


def example(answer="4", changed=False):
    return {"answer": answer, "unit": "white chairs", "anchor": "side table",
            "scope": "around the specified table", "changed": changed, "changes": [],
            "global_frames": ["101", "202"],
            "global_note": "Partial chair remains visible in montage."}


def modification(op, reason, frames=None):
    return {"op": op, "subject": "partly visible chair", "reason": reason,
            "frames": frames if frames is not None else ["101", "202"],
            "evidence": "Two views support the corrected interpretation."}


class IntegrationProtocolTests(unittest.TestCase):
    def test_unchanged_answer_and_no_change_records_are_valid(self):
        result = audit_review(example(), "4", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertTrue(result["policy_valid"])
        self.assertFalse(result["answer_changed"])

    def test_q19_crop_only_decrease_flagged_without_clamping_answer(self):
        obj = example("3", True)
        obj["changes"] = [modification("exclude", "partial_visibility", ["101"])]
        result = audit_review(obj, "4", FRAMES)
        self.assertEqual(result["answer"], "3")
        self.assertTrue(result["metadata_valid"])
        self.assertFalse(result["policy_valid"])
        self.assertTrue(any("absence_or_crop" in s for s in result["policy_violations"]))
        self.assertFalse(result["fallback_applied"])

    def test_not_seen_does_not_authorize_global_deletion(self):
        obj = example("2", True)
        obj["changes"] = [modification("exclude", "not_seen")]
        self.assertFalse(audit_review(obj, "4", FRAMES)["policy_valid"])

    def test_legitimate_cross_view_duplicate_decrease_allowed(self):
        obj = example("3", True)
        obj["changes"] = [modification("merge", "duplicate")]
        result = audit_review(obj, "4", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertTrue(result["policy_valid"])

    def test_q18_reference_interpretation_can_change(self):
        obj = example("2", True)
        obj["anchor"] = "table holding the identified cup"
        obj["changes"] = [modification("reinterpret", "scope_correction")]
        result = audit_review(obj, "4", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertTrue(result["policy_valid"])
        self.assertEqual(result["fields"]["anchor"], obj["anchor"])

    def test_category_and_relation_exclusion_can_reduce_count(self):
        for reason in ("category_mismatch", "relation_mismatch"):
            with self.subTest(reason=reason):
                obj = example("2", True)
                obj["changes"] = [modification("exclude", reason)]
                self.assertTrue(audit_review(obj, "4", FRAMES)["policy_valid"])

    def test_decrease_must_cite_two_views_for_actual_removal(self):
        obj = example("3", True)
        obj["changes"] = [modification("merge", "duplicate", ["101"])]
        result = audit_review(obj, "4", FRAMES)
        self.assertIn("decrease:requires_cross_view_supported_removal", result["policy_violations"])

    def test_global_frames_must_also_include_two_views_for_decrease(self):
        obj = example("3", True)
        obj["global_frames"] = ["101"]
        obj["changes"] = [modification("merge", "duplicate")]
        self.assertIn("decrease:requires_two_global_frames", audit_review(obj, "4", FRAMES)["policy_violations"])

    def test_q15_addition_does_not_need_removal_evidence(self):
        obj = example("1", True)
        obj.update(unit="cola bottles", anchor="none", scope="in the scene")
        obj["global_frames"] = ["101"]
        obj["changes"] = [modification("add", "new_visible", ["101"])]
        result = audit_review(obj, "0", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertTrue(result["policy_valid"])

    def test_q11_unknown_can_remain_unknown_with_unit_uncertainty(self):
        obj = example("UNKNOWN")
        obj.update(unit="individual pictures, grouping unclear", scope="left of whiteboard")
        obj["changes"] = [modification("reinterpret", "uncertain")]
        result = audit_review(obj, "UNKNOWN", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertTrue(result["policy_valid"])
        self.assertFalse(result["numeric_decrease"])

    def test_numeric_to_unknown_is_not_treated_as_decrease(self):
        obj = example("UNKNOWN", True)
        obj["changes"] = [modification("reinterpret", "uncertain")]
        result = audit_review(obj, "4", FRAMES)
        self.assertTrue(result["metadata_valid"])
        self.assertFalse(result["numeric_decrease"])
        self.assertTrue(result["policy_valid"])

    def test_unknown_to_count_must_declare_change(self):
        obj = example("2", False)
        result = audit_review(obj, "UNKNOWN", FRAMES)
        self.assertEqual(result["answer"], "2")
        self.assertFalse(result["metadata_valid"])
        self.assertIn("changed:does_not_match_answer_comparison", result["metadata_issues"])

    def test_missing_metadata_does_not_invalidate_count_for_accuracy(self):
        result = parse_review('{"answer":"3"}', "4", FRAMES)
        self.assertEqual(result["answer"], "3")
        self.assertFalse(result["metadata_valid"])
        self.assertFalse(result["policy_valid"])

    def test_invalid_numeric_answer_is_invalid_output(self):
        for answer in (True, -1, "two", "2 chairs", 2.5, None):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                audit_review({"answer": answer}, "4", FRAMES)

    def test_non_json_or_no_answer_is_invalid_output(self):
        for response in ("three", '[]', '{"note":"unknown"}', '{"answer":'):
            with self.subTest(response=response), self.assertRaises(ValueError):
                parse_review(response, "4", FRAMES)

    def test_canonical_answers_and_json_fence(self):
        obj = example("004")
        result = parse_review("```json\n" + json.dumps(obj) + "\n```", 4, FRAMES)
        self.assertEqual(result["answer"], "4")
        self.assertFalse(result["answer_changed"])
        self.assertTrue(result["metadata_valid"])

    def test_unallowed_frame_cannot_satisfy_cross_view_policy(self):
        obj = example("3", True)
        obj["global_frames"] = ["101", "999"]
        obj["changes"] = [modification("merge", "duplicate", ["101", "999"])]
        result = audit_review(obj, "4", FRAMES)
        self.assertFalse(result["metadata_valid"])
        self.assertFalse(result["policy_valid"])

    def test_repeated_frame_cannot_satisfy_cross_view_policy(self):
        obj = example("3", True)
        obj["global_frames"] = [101, "0101"]
        obj["changes"] = [modification("merge", "duplicate", [101, "0101"])]
        result = audit_review(obj, "4", FRAMES)
        self.assertFalse(result["metadata_valid"])
        self.assertFalse(result["policy_valid"])

    def test_boolean_or_unhashable_frames_are_metadata_failures(self):
        obj = example()
        obj["global_frames"] = [True, {}, []]
        result = audit_review(obj, "4", FRAMES)
        self.assertFalse(result["metadata_valid"])
        self.assertEqual(result["answer"], "4")

    def test_more_than_three_changes_flagged_but_not_discarded(self):
        obj = example("5", True)
        obj["changes"] = [modification("add", "new_visible") for _ in range(4)]
        result = audit_review(obj, "4", FRAMES)
        self.assertIn("changes:more_than_three", result["metadata_issues"])
        self.assertEqual(len(result["fields"]["changes"]), 4)

    def test_wrong_change_types_do_not_crash_answer_extraction(self):
        obj = example("3", True)
        obj["changes"] = [None, {"op": [], "reason": {}, "frames": "101"}]
        result = audit_review(obj, "4", FRAMES)
        self.assertEqual(result["answer"], "3")
        self.assertFalse(result["metadata_valid"])

    def test_does_not_mutate_input(self):
        obj = example()
        before = copy.deepcopy(obj)
        audit_review(obj, "4", FRAMES)
        self.assertEqual(obj, before)

    def test_no_network_is_needed(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            self.assertTrue(parse_review(json.dumps(example()), "4", FRAMES)["metadata_valid"])

    def test_prompt_keeps_reference_revisions_and_decreases_allowed(self):
        self.assertIn("Decreases remain allowed", INTEGRATION_INSTRUCTION)
        self.assertIn("interpretation are hypotheses", INTEGRATION_INSTRUCTION)
        self.assertIn("No chain of thought", INTEGRATION_INSTRUCTION)


if __name__ == "__main__":
    unittest.main()
