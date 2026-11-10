import hashlib
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

import metric_tool_check_v1 as m


def box(idx, label, center=(0, 0, 0), size=(2, 2, 2)):
    return dict(id=idx, label=label, center=list(center), size=list(size))


def question(idx, task, text, scene='scene_test'):
    return dict(id=idx, dataset='scannet', scene_name=scene, question_type=task, question=text, options=[])


DIST = 'Measuring from the closest point of each object, what is the distance between the door and the table (in meters)?'
SIZE = 'What is the length of the longest dimension (length, width, or height) of the door, measured in centimeters?'
ROOM = 'What is the size of this room (in square meters)? \nIf multiple rooms are shown, estimate the size of the combined space.'


class GeometryTests(unittest.TestCase):
    def test_question_templates(self):
        self.assertEqual(m.parse_question(DIST, 'object_abs_distance'), ['door', 'table'])
        self.assertEqual(m.parse_question(DIST.upper().replace('THE DOOR', 'THE TRASH BIN'), 'object_abs_distance'), ['trash bin', 'table'])
        self.assertEqual(m.parse_question(SIZE, 'object_size_estimation'), ['door'])
        self.assertEqual(m.parse_question(ROOM, 'room_size_estimation'), [])
        self.assertIsNone(m.parse_question('How far apart are door and table?', 'object_abs_distance'))

    def test_nearest_boxes_not_centers(self):
        a, b = box(0, 'a'), box(1, 'b', (5, 6, 0))
        self.assertAlmostEqual(m.box_distance(a, b), 5.)  # axis gaps 3,4,0
        self.assertEqual(m.box_distance(a, box(2, 'b', (1, 0, 0))), 0.)
        self.assertEqual(m.box_distance(a, box(2, 'b', (2, 0, 0))), 0.)
        self.assertAlmostEqual(m.box_distance(a, b), m.box_distance(b, a))

    def test_invalid_box(self):
        with self.assertRaises(ValueError):
            m.box_distance(box(0, 'a', size=(-1, 1, 1)), box(1, 'b'))
        with self.assertRaises(ValueError):
            m.box_distance(box(0, 'a', center=(float('nan'), 0, 0)), box(1, 'b'))

    def test_convex_hull_area(self):
        self.assertEqual(m.convex_hull_area([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1), (0, 0)]), 4.)
        self.assertEqual(m.convex_hull_area([(0, 0), (3, 0), (0, 4)]), 6.)
        self.assertEqual(m.convex_hull_area([(0, 0), (1, 0), (2, 0)]), 0.)
        self.assertEqual(m.convex_hull_area([]), 0.)

    def test_box_footprint_not_centers(self):
        self.assertEqual(m.projected_hull_area([box(0, 'a')]), 4.)
        self.assertEqual(m.projected_hull_area([box(0, 'a'), box(1, 'b', (4, 0, 0))]), 12.)

    def test_exact_labels_and_ambiguity(self):
        q = question(1, 'object_abs_distance', DIST)
        objects = [box(0, 'DOOR'), box(1, 'table', (4, 0, 0)), box(2, 'table', (8, 0, 0))]
        row = m.tool_answer(q, objects, [])
        self.assertEqual(row['matched_instance_ids'], [[0], [1, 2]])
        self.assertFalse(row['estimates']['strict']['covered'])
        self.assertEqual(row['estimates']['relaxed']['answer'], 2.)
        self.assertTrue(row['multiple_instances'])
        no_match = m.tool_answer(q, [box(0, 'doors'), box(1, 'table')], [])
        self.assertEqual(no_match['estimates']['strict']['reason'], 'no_exact_label_match')
        no_synonym = m.tool_answer(question(2, 'object_size_estimation', SIZE.replace('door', 'sofa')), [box(3, 'couch')], [])
        self.assertFalse(no_synonym['covered'])

    def test_size_cm_and_relaxed_median(self):
        q = question(1, 'object_size_estimation', SIZE)
        row = m.tool_answer(q, [box(0, 'door', size=(.8, .05, 2.1))], [])
        self.assertEqual(row['estimates']['strict']['answer'], 210.)
        row = m.tool_answer(q, [box(0, 'door', size=(1, 1, 1)), box(1, 'door', size=(3, 1, 1))], [])
        self.assertFalse(row['covered'])
        self.assertEqual(row['estimates']['relaxed']['answer'], 200.)

    def test_same_object_is_not_a_distance_pair(self):
        q = question(1, 'object_abs_distance', DIST.replace('table', 'door'))
        row = m.tool_answer(q, [box(0, 'door')], [])
        self.assertFalse(row['estimates']['relaxed']['covered'])
        row = m.tool_answer(q, [box(0, 'door'), box(1, 'door', (5, 0, 0))], [])
        self.assertEqual(row['estimates']['relaxed']['answer'], 3.)

    def test_floor_missing_unique_multiple(self):
        q = question(1, 'room_size_estimation', ROOM)
        row = m.tool_answer(q, [box(0, 'table')], [])
        self.assertEqual(row['estimates']['floor_box']['reason'], 'no_floor')
        self.assertEqual(row['estimates']['object_hull']['answer'], 4.)
        row = m.tool_answer(q, [box(0, 'table')], [box(5, 'floor', size=(3, 4, .1))])
        self.assertEqual(row['estimates']['floor_box']['answer'], 12.)
        row = m.tool_answer(q, [box(0, 'table')], [box(5, 'floor'), box(6, 'floor')])
        self.assertEqual(row['estimates']['floor_box']['reason'], 'multiple_floor_instances')


class AnalysisTests(unittest.TestCase):
    def test_log_zero_invalid_handling(self):
        v = m.direction_summary([1., 2., 4., 0., -1., None], [2.] * 6)
        self.assertEqual((v['over'], v['under'], v['equal']), (1, 3, 1))
        self.assertEqual((v['log_n'], v['invalid_prediction'], v['zero_prediction'], v['negative_prediction']), (3, 1, 1, 1))
        self.assertAlmostEqual(v['log_median'], 0.)
        self.assertAlmostEqual(v['log_iqr'], m.math.log(2))
        self.assertEqual(m.direction_summary([1.], [0.])['log_n'], 0)

    def test_bootstrap_is_paired_clustered_and_deterministic(self):
        a = m.paired_ci([.1, .1, .1], ['a', 'a', 'b'])
        self.assertAlmostEqual(a['difference'], .1)
        for x in a['ci95'] + a['scene_ci95']:
            self.assertAlmostEqual(x, .1)
        self.assertEqual(a, m.paired_ci([.1, .1, .1], ['a', 'a', 'b']))
        self.assertIsNone(m.paired_ci([], [])['difference'])
        b = m.paired_ci([0, 0, 1], ['a', 'a', 'b'])
        self.assertEqual(b['scene_ci95'], [0., 1.])

    def test_fixed_thresholds(self):
        s = dict(coverage=.5, comparisons={'q36_R_G32': dict(difference=.1)})
        self.assertTrue(m.assess('object_abs_distance', s)['passed'])
        s['coverage'] = .4999
        self.assertFalse(m.assess('object_abs_distance', s)['passed'])
        s['coverage'] = .5
        s['comparisons']['q36_R_G32']['difference'] = .099999
        self.assertFalse(m.assess('object_abs_distance', s)['passed'])

    def test_fake_end_to_end_and_official_scoring(self):
        qs = [question(1, m.TASKS[0], DIST), question(2, m.TASKS[1], SIZE),
              question(3, m.TASKS[2], ROOM), question(4, 'object_counting', 'How many chair(s) are in this room?')]
        objs = [box(0, 'door'), box(1, 'table', (4, 0, 0))]
        tool = dict(rows=[m.tool_answer(q, objs, []) for q in qs])
        targets = {1: '2', 2: '200', 3: '12', 4: '2'}
        refs = {q['id']: dict(q, ground_truth=targets[q['id']]) for q in qs}
        models = {c: {q['id']: dict(answer=targets[q['id']], score=m.scoring.score(targets[q['id']], q['question_type'], targets[q['id']])) for q in qs} for c in m.CONDITIONS}
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'OUT', Path(tmp)):
            m.write_new(m.OUT/'tool_answers.json', tool)
            result = m.analyze(tool, qs, refs, models)
        self.assertEqual(result['A'][m.TASKS[0]]['methods']['strict']['tool_mra'], 1.)
        self.assertEqual(result['A'][m.TASKS[1]]['methods']['strict']['model_mra'][m.BASELINES[0]], 1.)
        self.assertEqual(result['C']['closer_counts']['tie'], 1)
        self.assertEqual(result['conclusion'], 'Mask3D 度量不足以支撑该路线')
        self.assertEqual(result['A'][m.TASKS[2]]['methods']['floor_box']['n_covered'], 0)
        self.assertIn('NA', m.report(result))
        models[m.BASELINES[0]][1]['score'] = 0.
        with self.assertRaisesRegex(ValueError, 'score mismatch'):
            m.method_summary([tool['rows'][0]], 'strict', refs, models)

    def test_closeness_zero_tool_exclusion(self):
        q = question(1, m.TASKS[0], DIST)
        row = m.tool_answer(q, [box(0, 'door'), box(1, 'table')], [])
        models = {c: {1: dict(answer='1')} for c in m.CONDITIONS}
        v = m.closeness([row], models)
        self.assertEqual(v['exclusion_counts'], {'tool_not_positive': 1})
        self.assertEqual(v['n'], 0)


class IsolationTests(unittest.TestCase):
    def test_network_denied(self):
        with m.offline():
            with self.assertRaisesRegex(RuntimeError, 'Network forbidden'):
                socket.create_connection(('example.invalid', 443))

    def test_reference_filter_and_protected_guard(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        qs = [question(1, m.TASKS[0], DIST)]
        rows = [dict(qs[0], ground_truth='2'), dict(question(99, m.TASKS[0], DIST), ground_truth='999')]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'fixture.parquet'
            pq.write_table(pa.Table.from_pylist(rows), path)
            original = pq.read_table
            calls = []
            def tracked(*args, **kwargs):
                calls.append(kwargs)
                return original(*args, **kwargs)
            with patch.object(pq, 'read_table', tracked):
                got = m.load_references(qs, {200}, path)
            self.assertEqual(set(got), {1})
            self.assertEqual(calls[0]['columns'], ['id'])
            self.assertEqual(calls[1]['filters'], [('id', 'in', [1])])
            calls.clear()
            with patch.object(pq, 'read_table', tracked), self.assertRaisesRegex(ValueError, 'isolation failed'):
                m.load_references(qs, {99}, path)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]['columns'], ['id'])

    def test_changed_frozen_source_refused(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'OUT', Path(tmp)):
            src = m.OUT/'source.txt'; src.write_text('original')
            manifest = dict(sources={str(src): m.sha(src)}, criteria=m.CRITERIA, seed=0, bootstrap_reps=1000)
            m.write_new(m.OUT/'freeze.json', manifest)
            m.write_new(m.OUT/'freeze.sha256', m.sha(m.OUT/'freeze.json'))
            m.verify_freeze()
            src.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'Frozen source changed'):
                m.verify_freeze()

    def test_build_reuses_hash_verified_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'OUT', Path(tmp)), patch.object(m, 'verify_freeze'), patch.object(m, 'load_scope', side_effect=AssertionError('must not rebuild')):
            m.write_new(m.OUT/'tool_answers.json', {'rows': [], 'reference_values_read': False})
            m.write_new(m.OUT/'tool_answers.sha256', m.sha(m.OUT/'tool_answers.json'))
            self.assertEqual(m.build()['rows'], [])


if __name__ == '__main__':
    unittest.main()
