import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import metric_tool_check_v2 as m


def box(idx, label, center=(0, 0, 0), size=(.1, .1, .1)):
    return dict(id=idx, label=label, center=list(center), size=list(size))


DIST = 'Measuring from the closest point of each object, what is the distance between the door and the table (in meters)?'
SIZE = 'What is the length of the longest dimension (length, width, or height) of the door, measured in centimeters?'
ROOM = 'What is the size of this room (in square meters)? If multiple rooms are shown, estimate the size of the combined space.'


def question(qid, task, text):
    return dict(id=qid, scene_name='synthetic_scene', dataset='scannet', question_type=task, question=text)


class AlignmentTests(unittest.TestCase):
    def test_normalization_reuses_singular(self):
        self.assertEqual(m.norm(' OFFICE   CHAIRS '), 'office chair')
        self.assertEqual(m.norm('Shelves'), 'shelf')
        self.assertEqual(m.align('shelf', [box(1, 'shelves')])[0], 'exact')

    def test_synonyms_collect_all_allowed_labels(self):
        step, rows = m.align('table', [box(2, 'end table'), box(1, 'desk'), box(3, 'counter')])
        self.assertEqual(step, 'synonym')
        self.assertEqual([r['id'] for r in rows], [1, 2])
        self.assertEqual(m.align('sofa', [box(1, 'couch')])[0], 'synonym')
        self.assertEqual(m.align('closet', [box(1, 'closet door')])[0], 'unmatched')

    def test_exact_stops_even_when_ambiguous(self):
        step, rows = m.align('table', [box(1, 'table'), box(2, 'table'), box(3, 'desk')])
        self.assertEqual(step, 'exact')
        self.assertEqual([r['id'] for r in rows], [1, 2])

    def test_headword_only_after_synonyms_and_full_query(self):
        self.assertEqual(m.align('door', [box(1, 'closet door')])[0], 'headword')
        self.assertEqual(m.align('chair', [box(1, 'armchair'), box(2, 'office chair')])[0], 'synonym')
        self.assertEqual(m.align('trash bin', [box(1, 'storage bin')])[0], 'unmatched')
        self.assertEqual(m.align('clock', [box(1, 'alarm clock')])[0], 'headword')


class MergingTests(unittest.TestCase):
    def test_strict_positive_intersection(self):
        a = box(0, 'chair', size=(2, 2, 2))
        b = box(1, 'chair', (1, 0, 0), (2, 2, 2))
        self.assertEqual(m.intersection_volume(a, b), 4.)
        self.assertEqual(len(m.merge_components([a, b])[0]), 1)
        touching = box(2, 'chair', (2, 0, 0), (2, 2, 2))
        self.assertEqual(m.intersection_volume(a, touching), 0.)
        self.assertEqual(len(m.merge_components([a, touching])[0]), 2)

    def test_strict_center_threshold(self):
        a = box(0, 'chair')
        self.assertEqual(len(m.merge_components([a, box(1, 'chair', (.5, 0, 0))])[0]), 2)
        self.assertEqual(len(m.merge_components([a, box(1, 'chair', (.499, 0, 0))])[0]), 1)

    def test_transitive_components_and_union_bounds(self):
        rows = [box(2, 'chair', (.8, 0, 0)), box(0, 'chair'), box(1, 'chair', (.4, 0, 0))]
        components, edges = m.merge_components(rows)
        self.assertEqual(len(components), 1)
        self.assertEqual(components[0]['member_ids'], [0, 1, 2])
        self.assertEqual(len(edges), 2)
        self.assertAlmostEqual(components[0]['lower'][0], -.05)
        self.assertAlmostEqual(components[0]['upper'][0], .85)
        self.assertAlmostEqual(components[0]['size'][0], .9)

    def test_union_box_does_not_add_new_edges(self):
        rows = [box(0, 'chair', (0, 0, 0), (.2, .8, .2)),
                box(1, 'chair', (.4, .4, 0), (.8, .2, .2)),
                box(2, 'chair', (.7, -.3, 0), (.1, .1, .1))]
        components, edges = m.merge_components(rows)
        self.assertEqual([c['member_ids'] for c in components], [[0, 1], [2]])
        self.assertEqual(len(edges), 1)

    def test_largest_and_deterministic_tie(self):
        components, _ = m.merge_components([box(9, 'chair', (4, 0, 0), (2, 2, 2)), box(1, 'chair', (0, 0, 0), (1, 1, 1))])
        self.assertIsNone(m.choose(components, 'V_unique'))
        self.assertEqual(m.choose(components, 'V_largest')['member_ids'], [9])
        same, _ = m.merge_components([box(9, 'chair', (4, 0, 0)), box(1, 'chair')])
        self.assertEqual(m.choose(list(reversed(same)), 'V_largest')['member_ids'], [1])

    def test_aligned_synonym_labels_share_candidate_graph(self):
        r = m.category_record('chair', [box(1, 'armchair'), box(2, 'office chair', (.2, 0, 0))])
        self.assertEqual((r['before_count'], r['after_count']), (2, 1))


class ToolAndAnalysisTests(unittest.TestCase):
    def test_shared_instance_is_uncovered(self):
        q = question(1, m.TASKS[0], DIST.replace('door', 'nightstand'))
        r = m.tool_answer(q, [box(1, 'end table')])
        for v in m.VERSIONS:
            self.assertFalse(r['estimates'][v]['covered'])
            self.assertEqual(r['estimates'][v]['reason'], 'shared_source_instance')

    def test_unique_and_largest_different_coverage(self):
        q = question(1, m.TASKS[1], SIZE)
        r = m.tool_answer(q, [box(1, 'door', size=(1, 1, 1)), box(2, 'door', (5, 0, 0), (2, 2, 2))])
        self.assertFalse(r['estimates']['V_unique']['covered'])
        self.assertEqual(r['estimates']['V_largest']['answer'], 200.)

    def test_fallback_preserves_original_even_if_invalid(self):
        self.assertEqual(m.hybrid_answer(dict(covered=False, answer=None), 'UNKNOWN'), 'UNKNOWN')
        self.assertEqual(m.hybrid_answer(dict(covered=True, answer=0.), '42'), '0.0')

    def test_alignment_exclusive_and_multi_counts(self):
        fake = lambda steps, before, after: dict(categories=[dict(alignment=s, before_count=b, after_count=a) for s,b,a in zip(steps,before,after)])
        rows = [fake(['exact', 'exact'], [1, 1], [1, 1]), fake(['exact', 'synonym'], [2, 2], [1, 2]),
                fake(['headword', 'exact'], [1, 1], [1, 1]), fake(['unmatched', 'exact'], [0, 2], [0, 1])]
        r = m.alignment_summary(rows)
        self.assertEqual(r['question_exclusive'], {s:1 for s in m.STEPS})
        self.assertEqual((r['multi_before'], r['multi_after']), (2, 1))
        self.assertEqual(sum(r['category_queries'].values()), 8)

    def test_hybrid_whole_denominator_and_paired_coverage_identity(self):
        qs = [question(1, m.TASKS[0], DIST), question(2, m.TASKS[0], DIST.replace('door', 'telephone'))]
        obs = [box(0, 'door', size=(2,2,2)), box(1, 'table', (3,0,0), (2,2,2))]
        rows = [m.tool_answer(q, obs) for q in qs]
        refs = {1: {'ground_truth':'1'}, 2: {'ground_truth':'2'}}
        predictions = {'q36_R_G32': {1: {'answer':'2','score':0.},2:{'answer':'2','score':1.}}}
        r = m.evaluate(rows, 'V_unique', 'q36_R_G32', refs, predictions)
        self.assertEqual((r['n'], r['covered']), (2,1))
        self.assertEqual((r['hybrid_mra'],r['baseline_mra']), (1.,.5))
        self.assertEqual(r['comparison']['difference'], r['coverage']*r['covered_comparison']['difference'])

    def test_decision_requires_gain_and_strict_positive_lower_ci(self):
        make = lambda gain,lo: {'comparison':{'difference':gain,'ci95':[lo,.1]}}
        self.assertTrue(m.decision(make(.03,.001))['passed'])
        self.assertFalse(m.decision(make(.0299,.001))['passed'])
        self.assertFalse(m.decision(make(.04,0.))['passed'])

    def test_fake_full_analysis_report(self):
        qs = [question(1,m.TASKS[0],DIST), question(2,m.TASKS[1],SIZE),question(3,m.TASKS[2],ROOM)]
        obs = [box(0,'door',size=(2,2,2)),box(1,'table',(3,0,0),(2,2,2))]
        rows = [m.tool_answer(q,obs) for q in qs]
        targets = {1:'1',2:'200',3:'10'}
        refs = {k:{'ground_truth':v} for k,v in targets.items()}
        models = {name:{q['id']:{'answer':'UNKNOWN','score':0.} for q in qs} for name in m.MODELS}
        tool = dict(rows=rows,alignment={t:m.alignment_summary([r for r in rows if r['question_type']==t]) for t in m.TASKS[:2]})
        tool['alignment']['distance_and_size'] = m.alignment_summary(rows[:2])
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,'OUT',Path(tmp)):
            m.write_new(m.OUT/'freeze.json',{'settings':{}})
            m.write_new(m.OUT/'tool_answers.json',tool)
            result=m.analyze(tool,refs,models)
        self.assertEqual(result['comparisons']['distance_and_size']['V_unique']['q36_R_G32']['n'],2)
        self.assertTrue(all(d['passed'] for d in result['decisions'].values()))
        self.assertIn('需要headword',m.report(result))
        self.assertIn('面积（仅描述）',m.report(result))


if __name__ == '__main__':
    unittest.main()
