import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import gpt4o_vsi_v1_direction as direction
import gpt4o_vsi_v1_scoring as scoring


class DirectionTests(TestCase):
    def test_use_r_even_if_m_failed_and_leave_failed_r_out(self):
        rows = [
            dict(qid=1, question_type='object_counting', scores={'R': .8, 'M': .7}),
            dict(qid=2, question_type='object_size_estimation', scores={'R': .4}),
            dict(qid=3, question_type='object_size_estimation', scores={'R': 0.}),
            dict(qid=4, question_type='object_size_estimation', scores={'M': 1.}),
        ]
        report = direction.baseline_summary(rows, -.1)
        self.assertEqual(report['received'], 3)
        self.assertAlmostEqual(report['R_micro_points'], 40)
        self.assertAlmostEqual(report['R_official_macro_points'], 50)
        self.assertEqual(report['direction'], 'positive')
        self.assertEqual(report['missing_R_ids'], [4])
        self.assertIn('与正向预期不一致', direction.describe(report))

    def test_threshold_uses_unrounded_micro_mean(self):
        rows = [dict(qid=1, question_type='object_counting', scores={'R': .69})]
        self.assertEqual(direction.baseline_summary(rows, 0)['direction'],'at_threshold')
        rows[0]['scores']['R'] = .690001
        self.assertEqual(direction.baseline_summary(rows, 0)['direction'],'near_zero_or_negative')
        rows[0]['scores'] = {}
        self.assertEqual(direction.baseline_summary(rows,None)['direction'],'unavailable')

    def test_frozen_table_keeps_paired_mean_and_replaces_direction(self):
        rows = [dict(qid=i, question_type='object_counting',
                     scores={'R': .8, 'M': .7} if i == 1 else {'R': .5}) for i in range(570)]
        effect = dict(n=1, R=.8, M=.7, difference=-.1, ci95=[-.1,-.1], scene_ci95=[-.1,-.1], p=1.)
        result = dict(protocol='original', by_parser={'original':dict(per_question=rows,
                      effect=effect, by_task={}, by_type={})}, three_models={})
        lines = []
        with TemporaryDirectory() as tmp, patch.object(scoring, 'OUT', Path(tmp)), direction.amended_report():
            scoring.b_tables(lines,result)
            report = json.loads((Path(tmp)/'B_direction.json').read_bytes())
            self.assertEqual(report['direction'],'positive')
            self.assertEqual(report['received'],570)
        self.assertTrue(any('80.00' in line and '70.00' in line for line in lines))
        self.assertTrue(any('50.05 分' in line and '与正向预期不一致' in line for line in lines))
