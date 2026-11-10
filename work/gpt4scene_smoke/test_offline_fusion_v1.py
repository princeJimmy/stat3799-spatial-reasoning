"""Synthetic tests only: never open reference/model result datasets."""
from copy import deepcopy
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import offline_fusion_v1 as f


def record(qid, scene, prediction, target, task=f.TASKS[0], model=f.MODELS[0]):
    raw = str(prediction) if prediction is not None else 'UNKNOWN'
    return dict(qid=qid, scene_id=scene, question_type=task, model=model,
                raw_answer=raw, prediction=prediction, target=target)


def component(i, x):
    return dict(component_id=f'ids_{i}', member_ids=[i], center=[x, 0, 0], size=[1, 1, 1])


def pool(values, unique=False, covered=False, answer=None, qid=1, task=f.TASKS[0]):
    return dict(qid=qid, scene_id='s1', question_type=task,
                unique=dict(covered=covered or unique, answer=answer),
                mode='unique' if unique else 'multiple' if values else 'unmatched_or_rejected',
                candidates=[dict(index=i, distance=v, component_ids=[f'a{i}', f'b{i}'],
                                 member_ids=[[i], [100+i]], shared_source_ids=[])
                            for i, v in enumerate(values)])


class BiasTests(unittest.TestCase):
    def test_coefficients_are_median_log_not_mean_ratio(self):
        rows = [record(1, 's1', 2, 1), record(2, 's2', 8, 1)]
        self.assertAlmostEqual(f.fit_coefficient(rows)['coefficient'], .25)

    def test_whole_scene_excluded_and_heldout_targets_cannot_change_predictions(self):
        rows = [record(1, 's1', 10, 1), record(2, 's1', 20, 1),
                record(3, 's2', 2, 1), record(4, 's3', 4, 2)]
        preds, folds, final = f.loso(rows)
        self.assertEqual(folds['s1']['all_training_ids'], [3, 4])
        self.assertEqual(folds['s1']['heldout_ids'], [1, 2])
        self.assertAlmostEqual(float(preds[1]['answer']), 5)
        changed = deepcopy(rows)
        changed[0]['target'], changed[1]['target'] = 1e6, .001
        altered, _, _ = f.loso(changed)
        self.assertEqual(preds[1], altered[1])
        self.assertEqual(preds[2], altered[2])
        self.assertNotEqual(final['coefficient'], folds['s1']['coefficient'])

    def test_nonpositive_and_invalid_preserved_but_not_fit(self):
        rows = [record(1, 's1', 0, 2), record(2, 's2', -1, 2), record(3, 's3', None, 2)]
        p, folds, final = f.loso(rows)
        self.assertEqual([p[i]['answer'] for i in (1, 2, 3)], ['0', '-1', 'UNKNOWN'])
        self.assertEqual(final['n_valid'], 0)
        self.assertTrue(all(x['coefficient'] == 1 for x in folds.values()))
        self.assertEqual(final['reason'], 'no_valid_training_pairs')

    def test_single_scene_cannot_train_on_itself(self):
        p, folds, _ = f.loso([record(1, 'same', 10, 1), record(2, 'same', 20, 2)])
        self.assertEqual(folds['same']['n_valid'], 0)
        self.assertEqual(p[1]['answer'], '10.0')

    def test_invalid_target_stops(self):
        for target in (0, -1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                f.fit_coefficient([record(1, 's1', 2, target)])

    def test_numeric_parser_is_existing_official_parser(self):
        self.assertEqual(f.numeric('12.5 meters', f.TASKS[0]), 12.5)
        self.assertIsNone(f.numeric('about 12.5', f.TASKS[0]))
        self.assertIsNone(f.numeric('nan', f.TASKS[0]))


class FusionTests(unittest.TestCase):
    def test_b2_uncovered_falls_back_to_raw_not_corrected(self):
        u = dict(covered=False, answer=None)
        self.assertEqual(f.fuse('8', '2', f.TASKS[0], u, corrected=True)['answer'], '8')

    def test_b1_b2_geometric_values(self):
        u = dict(covered=True, answer=2.)
        self.assertAlmostEqual(float(f.fuse('8', '2', f.TASKS[0], u)['answer']), 4)
        self.assertAlmostEqual(float(f.fuse('8', '2', f.TASKS[0], u, corrected=True)['answer']), 2)

    def test_zero_is_covered_and_negative_or_invalid_models_fall_back(self):
        u = dict(covered=True, answer=0.)
        self.assertEqual(float(f.fuse('8', '2', f.TASKS[0], u)['answer']), 0)
        for raw in ('-2', 'UNKNOWN'):
            self.assertEqual(f.fuse(raw, raw, f.TASKS[0], u)['answer'], raw)

    def test_stable_geometric_and_nonfinite_rejection(self):
        self.assertAlmostEqual(f.geometric(1e300, 1e300) / 1e300, 1)
        with self.assertRaises(ValueError):
            f.geometric(-1, 1)
        with self.assertRaises(ValueError):
            f.finite_answer(math.inf)


class CandidateTests(unittest.TestCase):
    def test_all_cartesian_pairs_including_overlap_and_shared_ids(self):
        row = dict(qid=1, scene_id='s1', question_type=f.TASKS[0],
                   estimates={'V_unique': dict(covered=False, answer=None, reason='multiple_components')},
                   categories=[dict(components=[component(1, 0), component(2, 4)]),
                               dict(components=[component(1, 0), component(3, 8)])])
        p = f.candidate_record(row)
        self.assertEqual(len(p['candidates']), 4)
        self.assertEqual([c['distance'] for c in p['candidates']], [0, 7, 3, 3])
        self.assertEqual(p['candidates'][0]['shared_source_ids'], [1])

    def test_singleton_shared_rejection_is_retained(self):
        row = dict(qid=1, scene_id='s1', question_type=f.TASKS[0],
                   estimates={'V_unique': dict(covered=False, answer=None, reason='shared_source_instance')},
                   categories=[dict(components=[component(1, 0)]), dict(components=[component(1, 0)])])
        p = f.candidate_record(row)
        self.assertEqual(p['mode'], 'unmatched_or_rejected')
        self.assertEqual(f.instance_predictions('2', p)['C1']['answer'], '2')

    def test_unique_is_direct_for_all_methods_even_zero_and_invalid_model(self):
        for raw in ('8', 'UNKNOWN'):
            r = f.instance_predictions(raw, pool([], unique=True, answer=0.))
            self.assertTrue(all(float(x['answer']) == 0 for x in r.values()))
            self.assertTrue(all(x['reason'] == 'unique_tool_direct' for x in r.values()))

    def test_zero_rank_infinity_and_ties_first(self):
        p = pool([0, 2, 2])
        self.assertEqual(f.choose_candidate(p['candidates'], 2)['index'], 1)
        self.assertEqual(f.choose_candidate(pool([0, 0])['candidates'], 2)['index'], 0)
        self.assertEqual(f.choose_candidate(pool([.5, 2])['candidates'], 1)['index'], 0)

    def test_gate_is_inclusive_and_c3_uses_raw_model(self):
        for d in (1, 4):
            r = f.instance_predictions('2', pool([d]))
            self.assertTrue(r['C2']['gate_accept'])
            self.assertEqual(float(r['C2']['answer']), d)
            self.assertAlmostEqual(float(r['C3']['answer']), math.sqrt(d*2))
        r = f.instance_predictions('2', pool([4.00001]))
        self.assertEqual(float(r['C1']['answer']), 4.00001)
        self.assertEqual(r['C2']['answer'], '2')
        self.assertEqual(r['C3']['answer'], '2')

    def test_all_zero_candidates_c1_zero_c2_c3_fallback(self):
        r = f.instance_predictions('2', pool([0, 0]))
        self.assertEqual(float(r['C1']['answer']), 0)
        self.assertEqual(r['C2']['answer'], '2')
        self.assertEqual(r['C3']['answer'], '2')

    def test_nonpositive_model_fallback_for_multi(self):
        for raw in ('0', '-1', 'UNKNOWN'):
            self.assertTrue(all(v['answer'] == raw for v in f.instance_predictions(raw, pool([1, 2])).values()))

    def test_oracle_relative_error_differs_from_log_and_does_not_change_c(self):
        p = pool([.6, 1.5])
        methods = f.instance_predictions('1', p)
        self.assertEqual(float(methods['C1']['answer']), 1.5)
        oracle = f.oracle_prediction('1', p, 1)
        self.assertEqual(float(oracle['answer']), .6)
        self.assertEqual(methods, f.instance_predictions('1', p))


class EvaluationTests(unittest.TestCase):
    def synthetic(self):
        records, pools = [], {}
        for t, task in enumerate(f.TASKS):
            for k, scene in enumerate(('s1', 's2', 's3')):
                qid = 10*t+k
                for model in f.MODELS:
                    factor = 2 if model == f.MODELS[0] else .5
                    records.append(record(qid, scene, factor*(k+2), k+2, task, model))
                pools[qid] = pool([k+1, k+2], qid=qid, task=task)
                pools[qid]['scene_id'] = scene
                if task != f.TASKS[0]:
                    pools[qid]['mode'] = 'not_distance'
                    pools[qid]['unique'] = dict(covered=True, answer=k+2.)
        return records, pools

    def test_synthetic_end_to_end_and_model_task_isolation(self):
        records, pools = self.synthetic()
        preds, folds, final = f.prepare_predictions(records, pools)
        self.assertEqual(len(preds), 18)
        for model in f.MODELS:
            for task in f.TASKS:
                expected = .5 if model == f.MODELS[0] else 2
                self.assertAlmostEqual(final[model][task]['coefficient'], expected)
                for fold in folds[model][task].values():
                    self.assertTrue(set(fold['all_training_ids']).isdisjoint(fold['heldout_ids']))
        scores, rows = f.evaluate(preds, records, pools)
        for model in f.MODELS:
            for task in f.TASKS:
                self.assertEqual(scores['summaries'][model][task]['A']['mra'], 1.)
                self.assertNotIn('ORACLE_candidate', scores['summaries'][model][task])
        self.assertEqual(scores['model_api_calls'], 0)
        self.assertEqual(len(rows), 18)
        self.assertIn('开发集结果，不能当作确证', f.report(scores, final))

    def test_criterion_boundaries(self):
        self.assertTrue(f.decision(.03, .0001))
        self.assertFalse(f.decision(.02999, .01))
        self.assertFalse(f.decision(.2, 0))
        self.assertFalse(f.decision(.2, -.001))

    def test_bootstrap_is_deterministic_and_paired(self):
        a = f.base.paired_ci([.1, -.2, .3], ['x', 'x', 'y'], 1000)
        b = f.base.paired_ci([.1, -.2, .3], ['x', 'x', 'y'], 1000)
        self.assertEqual(a, b)
        self.assertAlmostEqual(a['difference'], .2/3)
        self.assertEqual(a['scenes'], 2)

    def test_all_question_denominator_retained_for_invalid(self):
        records, pools = self.synthetic()
        records[0].update(raw_answer='UNKNOWN', prediction=None)
        predictions, _, _ = f.prepare_predictions(records, pools)
        scores, rows = f.evaluate(predictions, records, pools)
        self.assertEqual(scores['summaries'][f.MODELS[0]][f.TASKS[0]]['A']['n'], 3)
        self.assertEqual(next(r for r in rows if r['qid'] == 0 and r['model'] == f.MODELS[0])['baseline_mra'], 0)


class IsolationTests(unittest.TestCase):
    def test_protected_data_and_credentials_blocked_before_read(self):
        guard = f.AccessGuard()
        for name in ('results/vsi_v1/scores.json', 'results/vsi_metric_confirm_v1/paired_scores.json',
                     'results/vsi_metric_confirm_v2/scores.json', '.env', '.env.mainland',
                     'results/metric_tool_check_v2/scores.json'):
            with self.assertRaises(RuntimeError):
                guard('open', (str(f.ROOT / name), 'r', 0))

    def test_allowed_input_and_old_write_protection(self):
        guard = f.AccessGuard()
        guard('open', (str(f.MODEL_ANSWERS), 'r', 0))
        self.assertEqual(sum(guard.reads.values()), 1)
        with self.assertRaises(RuntimeError):
            guard('open', (str(f.MODEL_ANSWERS), 'w', 0))
        guard('open', (str(f.OUT / 'new.json'), 'x', 0))

    def test_network_and_subprocess_blocked_without_call(self):
        guard = f.AccessGuard()
        for name in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
            with self.assertRaises(RuntimeError):
                guard(name, ())

    def test_immutable_writer_does_not_replace(self):
        with patch.object(Path, 'open', side_effect=FileExistsError):
            with self.assertRaises(FileExistsError):
                f.write_new(f.OUT / 'dummy.json', {'a': 1})


if __name__ == '__main__':
    unittest.main()
