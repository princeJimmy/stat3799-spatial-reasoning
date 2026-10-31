"""Synthetic omission-comparison checks; never open actual blind references or use an API."""
import copy
import unittest

import analyze_object_verify as analysis


class InventoryComparisonTests(unittest.TestCase):
    def setUp(self):
        self.cell = {"cell_id": "I_fixture", "scene_id": "scene_fixture", "frame_id": "20"}

    @staticmethod
    def candidate(**updates):
        candidate = {"object_id": "4", "association": "clear", "category": "chair", "scope": "yes",
                     "location": "Left of the table.", "evidence": "Visible chair back and seat.",
                     "uncertainties": []}
        candidate.update(updates)
        return candidate

    def references(self, **updates):
        inv = {"inventory_id": self.cell["cell_id"], "candidates": [self.candidate(**updates)]}
        return {"inventories_a": [copy.deepcopy(inv)], "inventories_b": [copy.deepcopy(inv)]}

    def baseline(self, frame="10"):
        observations = [] if frame is None else [{"object_id": "4", "frame_id": frame,
                                                 "category": "chair", "in_scope": "yes"}]
        return [{"cell_id": "OLD_C2", "scene_id": self.cell["scene_id"],
                 "observations": observations, "raw_answer": "An earlier observation of ID 4."}]

    def compare(self, candidate=None, baseline=None, reference=None):
        return analysis.inventory_comparison(
            self.cell, {"candidates": [candidate or self.candidate()]},
            baseline if baseline is not None else self.baseline(), reference or self.references())

    def test_id_known_in_another_frame_is_only_a_missing_frame_row(self):
        rows, _ = self.compare(candidate=self.candidate(scope="uncertain"))
        comparison = rows[0]["comparisons"][0]
        self.assertTrue(comparison["candidate_table_gap"])
        self.assertTrue(comparison["known_id_elsewhere"])
        self.assertTrue(comparison["id_mentioned_in_old_text"])
        self.assertTrue(comparison["provisional_added_chair_evidence"])
        self.assertFalse(comparison["provisional_added_in_scope_evidence"])

    def test_existing_same_frame_record_is_not_a_gap_or_elsewhere_record(self):
        rows, _ = self.compare(baseline=self.baseline(frame="20"))
        comparison = rows[0]["comparisons"][0]
        self.assertFalse(comparison["candidate_table_gap"])
        self.assertFalse(comparison["known_id_elsewhere"])
        self.assertFalse(comparison["provisional_added_chair_evidence"])
        self.assertFalse(comparison["provisional_added_in_scope_evidence"])

    def test_null_id_never_becomes_automatically_matched_discovery(self):
        rows, _ = self.compare(candidate=self.candidate(object_id=None, association="ambiguous"),
                               baseline=self.baseline(frame=None))
        row, = rows
        self.assertFalse(row["blind_both_clear_chair"])
        self.assertFalse(row["comparisons"][0]["candidate_table_gap"])
        self.assertFalse(row["comparisons"][0]["provisional_added_in_scope_evidence"])

    def test_scope_disagreement_or_concrete_uncertainty_is_not_count_repair(self):
        concrete = [{"kind": "concrete_count_relevant", "detail": "Two possible target tables."}]
        cases = [
            (self.candidate(scope="uncertain"), self.references()),
            (self.candidate(), self.references(scope="uncertain")),
            (self.candidate(uncertainties=concrete), self.references()),
            (self.candidate(), self.references(uncertainties=concrete)),
        ]
        for candidate, reference in cases:
            with self.subTest(candidate=candidate, reference=reference):
                rows, _ = self.compare(candidate=candidate, reference=reference)
                self.assertFalse(rows[0]["comparisons"][0]["provisional_added_in_scope_evidence"])

    def test_duplicate_api_id_does_not_establish_a_unique_physical_match(self):
        candidates = [self.candidate(location="Near left edge."), self.candidate(location="Far right edge.")]
        rows, coverage = analysis.inventory_comparison(
            self.cell, {"candidates": candidates}, self.baseline(), self.references())
        self.assertTrue(all(not row["comparisons"][0]["provisional_added_chair_evidence"] for row in rows))
        self.assertNotIn("4", coverage["returned_clear_chair_ids"])


if __name__ == "__main__":
    unittest.main()
