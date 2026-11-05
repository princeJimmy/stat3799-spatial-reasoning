import ast
from pathlib import Path
from functools import partial
import unittest
import numpy as np
import vsi_v1_scoring as s


class OfficialScoringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / 'results/vsi_v1/local_data/official_vsibench_utils.py'
        tree = ast.parse(path.read_text())
        names = {'MCA_QUESTION_TYPES', 'NA_QUESTION_TYPES', 'METRICS_FOR_MCA', 'METRICS_FOR_NA',
                 'WORST_CASE_FOR_METRICS', 'fuzzy_matching', 'exact_match', 'abs_dist_norm',
                 'mean_relative_accuracy', 'to_float', 'vsibench_process_results'}
        body = [n for n in tree.body if (getattr(n, 'name', None) in names or
                isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names)]
        cls.official = {'np': np, 'partial': partial}
        exec(compile(ast.Module(body=body, type_ignores=[]), str(path), 'exec'), cls.official)

    def test_exact_official_code_and_examples(self):
        for prediction in ('A', 'b.', 'C because', '(A)', 'The answer is A', ' A', ''):
            result = self.official['vsibench_process_results'](
                {'question_type': 'route_planning', 'ground_truth': 'A'}, [prediction])
            self.assertEqual(s.score(prediction, 'route_planning', 'A'), result['vsibench_score']['accuracy'])
        self.assertEqual(s.score('a.', 'route_planning', 'A'), 1.)
        self.assertEqual(s.score('(A)', 'route_planning', 'A'), 0.)

    def test_mra_thresholds_and_numeric_parsing_match_official(self):
        self.assertEqual(s.score('8.1 meters', 'object_abs_distance', '10'), .7)
        self.assertEqual(s.score('10', 'object_counting', '10'), 1.)
        self.assertEqual(s.score('4.9', 'object_counting', '10'), 0.)
        for pred in ('8', '8.5', '9.5', '7.2', 'unknown', '1,000', '', 'nan'):
            expected = self.official['vsibench_process_results'](
                {'question_type': 'object_counting', 'ground_truth': '10'}, [pred])
            self.assertEqual(s.score(pred, 'object_counting', '10'), expected['vsibench_score']['MRA:.5:.95:.05'])

    def test_pilot_parsing_uses_options_not_reference(self):
        self.assertEqual(s.parsed_answer('B.', 'route_planning', ['A. left', 'B. right']), 'B')
        self.assertIsNone(s.parsed_answer('C', 'route_planning', ['A. left', 'B. right']))
        self.assertEqual(s.parsed_answer('12 cm', 'object_size_estimation'), 12.)
        self.assertIsNone(s.parsed_answer('nan', 'object_counting'))

    def test_official_macro_keeps_direction_difficulties_equal(self):
        rows = [{'question_type': 'object_rel_direction_easy', 'score': 1.}] * 6
        rows += [{'question_type': 'object_rel_direction_medium', 'score': 0.},
                 {'question_type': 'object_rel_direction_hard', 'score': 0.},
                 {'question_type': 'object_counting', 'score': 1.}]
        self.assertAlmostEqual(s.macro_score(rows)['overall'], 2/3)
        self.assertNotAlmostEqual(s.macro_score(rows)['overall'], np.mean([r['score'] for r in rows]))


if __name__ == '__main__':
    unittest.main()
