import unittest

from posthoc_decomposition import decompose


class DecompositionTests(unittest.TestCase):
    def test_double_changes_cancellation_and_nonword_remainder(self):
        def scored(pairs):
            rows = [dict(qid=i, question_type="object_counting", scene_id="room",
                         scores=dict(R=r, M=m)) for i, (r, m) in enumerate(pairs)]
            r, m = (sum(t[j] for t in pairs) / len(pairs) for j in range(2))
            return dict(per_question=rows, effect=dict(n=len(rows), paired_ids=list(range(len(rows))),
                                                       R=r, M=m, difference=m-r))

        parsers = dict(original=scored([(0, 0), (0.5, 0), (0, 0)]),
                       numeric=scored([(0.7, 0.7), (0.5, 1), (0.2, 0)]))
        predictions = [dict(qid=i, arm=arm, scene_id="room", status="ok",
                            question_type="object_counting") for i in range(3) for arm in ("R", "M")]
        result = decompose(predictions, parsers, {(0, "M"), (0, "R"), (1, "M"), (2, "M")})
        self.assertEqual(result["changed_questions"], 3)
        self.assertEqual(result["changed_cells"], 4)
        self.assertEqual(result["both_conditions_changed"], 1)
        self.assertEqual(result["paired_difference_changed_questions"], 2)
        self.assertEqual(result["both_changed_cancelled_questions"], 1)
        self.assertEqual(result["unchanged_english_cells"], 1)
        self.assertEqual(result["changed_non_english_cells"], 1)
        self.assertEqual(result["residual_points"], 0)
        self.assertAlmostEqual(result["english_effect_points"], 100 / 3)
        self.assertAlmostEqual(result["other_effect_points"], -20 / 3)
        self.assertAlmostEqual(result["means"]["effect"]["change"], 80 / 3)
        self.assertAlmostEqual(sum(r["effect_change_points"] for r in result["groups"]), 80 / 3)
