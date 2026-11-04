import contextlib
import io
import itertools
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import factors_v1_analysis as analysis


class FactorsAnalysisTests(unittest.TestCase):
    def test_exact_question_block_test_matches_enumeration(self):
        deltas = [2, -1, 0, 3, 1, -2]
        outcomes = [sum(s * abs(d) for s, d in zip(signs, deltas))
                    for signs in itertools.product((-1, 1), repeat=len(deltas))]
        expected = sum(abs(x) >= abs(sum(deltas)) for x in outcomes) / len(outcomes)
        self.assertEqual(analysis.exact_block_p(deltas), expected)

    def test_official_scores_and_paired_denominator(self):
        refs = [['Blue.'], ['blue chair', 'chair'], ['two', '2'], ['white wall']]
        predictions = ['Blue.', 'chair', '2', 'white table']
        rows = [dict(scene_id='scene0000_00', qid=i, obj_id=1, answer=p, ref_captions=r,
                     question_type='计数' if i == 2 else '其他', latency_seconds=2)
                for i, (p, r) in enumerate(zip(predictions, refs, strict=True))]
        with TemporaryDirectory() as tmp, patch.object(analysis.metrics, 'OUT', Path(tmp)):
            modules = analysis.metrics.load_official_modules(analysis.metrics.ensure_dependencies())
            scored = analysis.ConditionScores(rows, modules)
            points = scored.point(tuple(scored.rows))['metrics']
            data = [dict(scene_id=r['scene_id'], qid=r['qid'], gt_id=r['obj_id'],
                         pred=r['answer'], ref_captions=r['ref_captions']) for r in rows]
            with contextlib.redirect_stdout(io.StringIO()):
                official = modules['evaluation'].calc_scanqa_score(data, modules['tokenizer'].PTBTokenizer(),
                    [(modules['rouge'].Rouge(), 'ROUGE_L'), (modules['cider'].Cider(), 'CIDEr')])
            for metric in ('EM1', 'EM1_refined', 'ROUGE_L', 'CIDEr'):
                self.assertAlmostEqual(official[f'[scanqa] {metric}'], points[metric])
            self.assertEqual(points['count_v2'], 1.)
            other = analysis.ConditionScores(rows[1:], modules)
            with patch.object(analysis.metrics, 'resample_indices', side_effect=lambda n: np.tile(np.arange(n), (4, 1))):
                pair = analysis.compare([('old', 'new', 1)], {'old': scored, 'new': other})
            self.assertEqual(pair['n'], 3)
            self.assertTrue(all(value == 0. for value in pair['delta'].values()))
            self.assertEqual(pair['delta_ci95']['CIDEr'], [0., 0.])

    def test_exchangeable_gee_question_and_scene(self):
        rng = np.random.default_rng(0)
        keys = [(f'scene{i // 6}', str(i)) for i in range(90)]
        scores = {}
        for column, rate in [('U_N', .4), ('M_N', .6)]:
            for frame in analysis.FRAMES:
                scores[f'{column}_{frame}'] = SimpleNamespace(rows={
                    key: {'strict_em': int(value)} for key, value in zip(keys, rng.binomial(1, rate, size=len(keys)))})
        question = analysis.gee(scores, ('U_N', 'M_N'), 'question')
        scene = analysis.gee(scores, ('U_N', 'M_N'), 'scene')
        self.assertEqual(question['n_clusters'], 90)
        self.assertEqual(scene['n_clusters'], 15)
        for result in (question, scene):
            self.assertEqual(result['n_rows'], 540)
            self.assertEqual(set(result['factor_by_frames']), {'4', '8', '32'})
            self.assertGreater(result['factor_by_frames']['32']['odds_ratio'], 1)


if __name__ == '__main__':
    unittest.main()
