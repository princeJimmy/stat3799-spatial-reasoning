"""Synthetic checks of selection, phase gates and registered paired scoring."""
import contextlib
import hashlib
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np
import objlist_v1_analysis as a


def helpers():
    module = types.ModuleType('objlist_synthetic_official_helper')
    path = a.metrics.UPSTREAM / 'helper.py'
    exec(compile(path.read_text(), str(path), 'exec'), module.__dict__)
    return module.clean_answer, module.answer_match


class FakeScorer:
    def __init__(self):
        self.clean_answer, self.answer_match = helpers()

    def point(self, rows):
        result = {m: sum(r[m] for r in rows) / len(rows) for m in a.metrics.BINARY_METRICS}
        result.update({m: result['strict_em'] for m in a.metrics.OFFICIAL_METRICS if m not in result})
        return result

    def bootstrap(self, rows, point, indices, label):
        return {m: np.asarray([r[m if m in a.metrics.BINARY_METRICS else 'strict_em'] for r in rows])[indices].mean(axis=1).tolist()
                for m in self.point(rows)}


def scored(variant, qid=1, strict=1, refined=1, official=1, tokens=100):
    return dict(scene_id='s', qid=qid, strict_em=strict, EM1_refined=refined, EM1=official,
                usage={'prompt_tokens': tokens}, variant=variant)


class ObjectListAnalysisTests(unittest.TestCase):
    def test_selection_uses_only_four_way_intersection_and_actual_tokens(self):
        rows = {v: [scored(v, tokens=50 if v == 'L3' else 100)] for v in a.VARIANTS}
        rows['L1'].append(scored('L1', qid=2, strict=1))
        result = a.choose(rows)
        self.assertEqual(result['selected'], 'L3')
        self.assertEqual(result['selection_common_n'], 1)
        self.assertEqual(result['common_questions'], [['s', '1']])

    def test_selection_criteria_order(self):
        rows = {v: [scored(v, strict=0, refined=0, official=0, tokens=1)] for v in a.VARIANTS}
        rows['L1'] = [scored('L1', strict=1, refined=0, official=0, tokens=1000)]
        self.assertEqual(a.choose(rows)['selected'], 'L1')
        rows['L1'][0]['strict_em'] = 0
        rows['L2'][0]['EM1_refined'] = 1
        self.assertEqual(a.choose(rows)['selected'], 'L2')
        rows['L2'][0]['EM1_refined'] = 0
        rows['L4'][0]['EM1'] = 1
        self.assertEqual(a.choose(rows)['selected'], 'L4')

    def test_complete_tie_and_missing_usage_stop(self):
        rows = {v: [scored(v)] for v in a.VARIANTS}
        with self.assertRaisesRegex(RuntimeError, 'complete preregistered selection tie'):
            a.choose(rows)
        rows['L1'][0]['usage'] = None
        with self.assertRaisesRegex(ValueError, 'actual input token'):
            a.choose(rows)

    def test_h1_strict_p_boundary_and_positive_delta(self):
        self.assertEqual(a.h1(.01, .049), '支持')
        self.assertEqual(a.h1(.01, .05), '方向一致、未达显著')
        self.assertEqual(a.h1(0, .001), '不支持')
        self.assertEqual(a.h1(-.01, .001), '不支持')

    def test_postprocessing_only_when_requested_and_reasoning_never_scored(self):
        case = dict(scene_id='s', qid=1, prompt='What is beside the desk?', ref_captions=['chair'])
        response = dict(status='ok', answer='chair OBJ 7', reasoning_content='not an answer')
        raw = a.make_row(case, response, 'fake', False)
        processed = a.make_row(case, response, 'fake', True)
        self.assertEqual(raw['answer'], 'chair OBJ 7')
        self.assertEqual(processed['answer'], 'chair')
        self.assertEqual(processed['model_full_output'], raw['answer'])
        self.assertNotIn('reasoning_content', processed)

    def test_incomplete_phase_cannot_open_reference_file(self):
        with patch.object(a, 'terminal_phase', side_effect=RuntimeError('not terminal')), patch.object(a, 'reference_cases') as read_refs:
            with self.assertRaises(RuntimeError):
                a.phase_rows('dev')
            read_refs.assert_not_called()

    @contextlib.contextmanager
    def synthetic_dev(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out, dev, base = root / 'objlist', root / 'improve', root / 'baseline'
            (out / 'responses').mkdir(parents=True)
            (dev / 'responses').mkdir(parents=True)
            base.mkdir()
            def put(path, value):
                path.write_text(json.dumps(value))
            cases = [dict(scene_id='s', qid=i, obj_id=0, prompt='How many chairs?', ref_captions=['3']) for i in range(2)]
            put(dev / 'dev_set.json', cases)
            put(out / 'object_lists.json', {'source_sha256': 'synthetic'})
            put(out / 'execution_provenance.json', {'source_hash_exception': {'source_sha256': 'synthetic', 'equality_assertion_passed': True}})
            cells = []
            for v in a.VARIANTS:
                for case in cases:
                    cell = dict(cell_id=f'dev_{v}_s_{case["qid"]}', config=v, stage='dev', scene_id='s', qid=case['qid'], question=case['prompt'])
                    cell['cell_sha256'] = hashlib.sha256(json.dumps(cell, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                    cells.append(cell)
                    response = dict(cell, status='ok', answer='3', usage={'prompt_tokens': 50 if v == 'L3' else 100, 'completion_tokens': 1})
                    put(out / 'responses' / (cell['cell_id'] + '.json'), response)
            plan = dict(phase='dev', seed=0, variants=list(a.VARIANTS), cells=cells, prereg_sha256='synthetic',
                        source_sha256={str((dev / 'dev_set.json').resolve()): a.sha(dev / 'dev_set.json')})
            put(out / 'dev_request_plan.json', plan)
            put(out / 'dev_request_plan.sha256.json', {'sha256': a.sha(out / 'dev_request_plan.json')})
            for case in cases:
                for control in ('P0', 'S2'):
                    put(dev / 'responses' / f'dev_{control}_s_{case["qid"]}.json', dict(status='ok', answer='3', usage={'prompt_tokens': 100, 'completion_tokens': 1}))
            with patch.multiple(a, OUT=out, DEV=dev, BASE=base), patch.dict(a.EXPECTED, dev=2):
                yield out, dev, plan, put

    def test_fake_dev_workflow_writes_selection_and_keeps_failures_separate(self):
        with self.synthetic_dev() as (out, _, _, put):
            p = out / 'responses/dev_L1_s_1.json'
            response = a.read(p)
            put(p, dict(response, status='transport_failure', answer=None))
            decision = a.select(FakeScorer())
            self.assertEqual(decision['selected'], 'L3')
            self.assertEqual(decision['selection_common_n'], 1)
            result = a.read(out / 'dev_results.json')
            self.assertEqual(result['all_successful']['L1']['n'], 1)
            self.assertEqual(result['all_successful']['L3']['n'], 2)
            self.assertEqual(len(result['exclusions']), 1)
            self.assertTrue((out / 'dev_log.md').exists())
            self.assertEqual(a.read(out / 'dev_selection.json')['selected'], 'L3')

    def test_changed_frozen_reference_and_response_identity_rejected(self):
        with self.synthetic_dev() as (out, dev, _, put):
            put(dev / 'dev_set.json', [])
            with self.assertRaisesRegex(ValueError, 'frozen_source_code_changed'):
                a.terminal_phase('dev')
        with self.synthetic_dev() as (out, _, _, put):
            p = out / 'responses/dev_L2_s_0.json'
            response = a.read(p)
            put(p, dict(response, cell_sha256='changed'))
            with self.assertRaisesRegex(ValueError, 'Response identity mismatch'):
                a.terminal_phase('dev')

    def test_paired_bootstrap_count_and_corrected_em_are_additional(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(a, 'OUT', Path(directory)):
            scorer = FakeScorer()
            cases = [dict(scene_id='s', qid=1, prompt='How many chairs?', ref_captions=['3']),
                     dict(scene_id='s', qid=2, prompt='What color?', ref_captions=['blue'])]
            old = [a.make_row(case, dict(status='ok', answer=answer, usage={'prompt_tokens': 100}), 'fake')
                   for case, answer in zip(cases, ['2', 'blue'])]
            new = [a.make_row(case, dict(status='ok', answer=answer, usage={'prompt_tokens': 50}), 'fake')
                   for case, answer in zip(cases, ['3', 'blue'])]
            old, new = a.binary(old, scorer), a.binary(new, scorer)
            self.assertEqual(new[0]['EM1'], 0)
            self.assertEqual(new[0]['EM1_corrected'], 1)
            result = a.compare(old, new, scorer, 'synthetic', bootstrap=True)
            self.assertEqual(result['delta']['strict_em'], .5)
            self.assertEqual(result['paired_tests']['strict_em']['new_only_correct'], 1)
            self.assertEqual(result['baseline']['count_n'], 1)
            self.assertEqual(result['delta']['count_v2'], 1)
            self.assertEqual(result['ci95']['count_v2']['delta'], [1, 1])
            data = a.read(Path(directory) / 'statistics/bootstrap_synthetic.json')
            self.assertEqual(len(data['new_samples']['CIDEr']), 1000)
            self.assertEqual(data['seed'], 0)

    def test_save_refuses_changed_artifacts_and_path_escape(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(a, 'OUT', Path(directory)):
            a.save('result.json', {'n': 1})
            a.save('result.json', {'n': 1})
            with self.assertRaises(RuntimeError):
                a.save('result.json', {'n': 2})
            with self.assertRaises(ValueError):
                a.save('../outside.json', {})


if __name__ == '__main__':
    unittest.main()
