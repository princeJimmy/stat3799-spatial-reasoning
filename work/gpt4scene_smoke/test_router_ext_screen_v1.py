"""Synthetic cases only; no archived predictions or references are opened."""
import itertools
import math
from pathlib import Path

import pytest

import router_ext_screen_v1 as screen


def box(object_id, x, y=0, size=(0, 0, 0)):
    return dict(id=object_id, label='chair', center=[x, y, 0], size=list(size))


def role(*boxes):
    components = [dict(b, component_id=f"ids_{b['id']}") for b in boxes]
    return dict(components=components)


def test_relative_distance_template_preserves_option_mapping():
    q = 'Measuring from the closest point of each object, which of these objects (chair, lamp) is the closest to the trash bin?'
    names, choices = screen.parse_template(screen.REL, q, ['A. lamp', 'B. chair'])
    assert names == ['trash bin', 'chair', 'lamp']
    assert choices == {'lamp': 'A', 'chair': 'B'}
    assert screen.parse_template(screen.REL, q, ['A. bed', 'B. chair']) == ([], {})
    assert screen.parse_template(screen.REL, q, ['A. lamp', 'A. chair']) == ([], {})


@pytest.mark.parametrize('i,ending,options', [
    (0, 'the left or the right of the table?', ['B. left', 'A. right']),
    (1, 'my left, right, or back?\nAn object is to my back if I would have to turn at least 135 degrees in order to face it.',
     ['A. back', 'C. left', 'B. right']),
    (2, 'my front-left, front-right, back-left, or back-right?', ['D. back-left', 'B. front-left', 'A. back-right', 'C. front-right']),
])
def test_direction_templates(i, ending, options):
    q = 'If I am standing by the trash bin and facing the table, is the chair to ' + ending
    assert screen.parse_template(screen.DIRECTIONS[i], q, options)[0] == ['trash bin', 'table', 'chair']
    assert screen.parse_template(screen.DIRECTIONS[i], q.replace(ending, 'my nearest object?'), options) == ([], {})


def test_size_and_count_regex():
    q = 'What is the length of the longest dimension (length, width, or height) of the coffee table, measured in centimeters?'
    assert screen.parse_template(screen.SIZE, q)[0] == ['coffee table']
    assert screen.parse_template(screen.COUNT, 'How many trash bin(s) are in this room?')[0] == ['trash bin']
    assert screen.parse_template(screen.COUNT, 'How many desks are in this room?')[0] == ['desks']
    assert screen.parse_template(screen.COUNT, 'How many tables are near the couch?') == ([], {})


@pytest.mark.parametrize('task,point,answer', [
    (0, (-1, 1), 'left'), (0, (1, -5), 'right'), (0, (0, 1), None),
    (1, (-1, -1), 'back'), (1, (1, -1), 'back'), (1, (0, -2), 'back'),
    (1, (1, -.99), 'right'), (1, (-1, -.99), 'left'), (1, (0, 1), None),
    (2, (-1, 1), 'front-left'), (2, (1, 1), 'front-right'),
    (2, (-1, -1), 'back-left'), (2, (1, -1), 'back-right'),
    (2, (0, 1), None), (2, (-1, 0), None), (2, (0, 0), None),
])
def test_direction_in_observer_coordinates(task, point, answer):
    assert screen.direction((0, 0), (0, 1), point, screen.DIRECTIONS[task]) == answer


def test_rotated_observer_and_missing_forward_vector():
    assert screen.direction((2, 5), (4, 5), (3, 6), screen.DIRECTIONS[2]) == 'front-left'
    assert screen.direction((2, 5), (2, 5), (3, 6), screen.DIRECTIONS[2]) is None


def test_full_cartesian_product_with_an_unresolved_vote():
    pools = [[1, 2], [1, 2, 3], [1, 2]]
    seen = []
    def vote(indices):
        seen.append(indices)
        return None if indices == (1, 2, 1) else 'D'
    votes = screen.votes_for(pools, vote)
    assert seen == list(itertools.product(range(2), range(3), range(2)))
    assert votes == {'combinations': 12, 'winners': {'D': 11}, 'unresolved': 1, 'unanimous': None}


def test_unique_disagreement_consensus_and_minimum():
    labels = ['standing', 'bed', 'door']
    choices = {'bed': 'D', 'door': 'B'}
    pools = [role(box(0, 0), box(1, 9)), role(box(2, 1)), role(box(3, 12))]
    item = screen.choice_evidence(screen.REL, labels, pools, choices)
    assert item['winners'] == {'B': 1, 'D': 1}
    assert screen.choice_method(item, 'A_unique')[0] is None
    assert screen.choice_method(item, 'A_consensus')[0] is None
    assert screen.choice_method(item, 'A_min')[0] == 'D'
    pools[0] = role(box(0, 0), box(1, .25))
    item = screen.choice_evidence(screen.REL, labels, pools, choices)
    assert item['unanimous'] == 'D' and item['combinations'] == 2
    assert screen.choice_method(item, 'A_unique')[0] is None
    assert screen.choice_method(item, 'A_consensus')[0] == 'D'
    pools[0] = role(box(0, 0, size=(6, 1, 1)))
    pools[2] = role(box(3, 2))
    item = screen.choice_evidence(screen.REL, labels, pools, choices)
    assert item['unique'] and item['unresolved'] == 1 and item['minimum'] is None
    assert screen.choice_method(item, 'A_unique')[0] is None
    assert screen.choice_evidence(screen.REL, labels, [pools[0], role(), pools[2]], choices)['reason'] == 'missing_category'


def test_nearest_points_of_boxes_not_center_distance():
    roles = [role(box(0, 0)), role(box(1, 8, size=(15, 1, 1))), role(box(2, 2))]
    item = screen.choice_evidence(screen.REL, ['stand', 'bed', 'desk'], roles, {'bed': 'B', 'desk': 'A'})
    assert item['minimum_distance_by_letter'] == {'B': .5, 'A': 2.}
    assert item['unanimous'] == item['minimum'] == 'B'


def test_direction_consensus_returns_actual_letter_and_rejects_axis():
    choices = {'left': 'B', 'right': 'A'}
    pools = [role(box(0, 0)), role(box(1, 0, 1)), role(box(2, -1, 2), box(3, -2, -2))]
    item = screen.choice_evidence(screen.DIRECTIONS[0], ['a', 'b', 'c'], pools, choices)
    assert item['winners'] == {'B': 2} and screen.choice_method(item, 'B_consensus')[0] == 'B'
    pools[-1]['components'].append(box(4, 0, 2))
    item = screen.choice_evidence(screen.DIRECTIONS[0], ['a', 'b', 'c'], pools, choices)
    assert item['unresolved'] == 1 and screen.choice_method(item, 'B_consensus')[0] is None


def test_size_selection_log_tie_gate_and_fusion():
    comps = role(box(1, 0, size=(.5, .1, .1)), box(2, 5, size=(2, .1, .1)))['components']
    group = screen.size_methods('100 cm', comps)
    assert group['C1']['selected_component'] == 'ids_1'
    assert group['C2']['covered'] and group['C2']['tool_candidate'] == 50.
    assert float(group['C3']['answer']) == pytest.approx(math.sqrt(5000))
    group = screen.size_methods('500', comps)
    assert group['C1']['covered'] and not group['C2']['covered'] and group['C3']['answer'] == '500'
    assert not screen.size_methods('0', comps)['C1']['covered']
    assert not screen.size_methods('unknown', comps)['C1']['covered']
    assert not screen.size_methods('100', [])['C1']['covered']


def test_count_zero_matches_differs_from_template_failure():
    assert screen.counting_methods('3', 0)['D1']['answer'] == '0'
    assert not screen.counting_methods('3', 0)['D2']['covered']
    assert screen.counting_methods('1', 0)['D2']['covered']
    assert screen.counting_methods('3', 0)['D3']['answer'] == '0'
    r = screen.counting_methods('2 chairs', 4)['D3']
    assert r['covered'] and r['answer'] == '2 chairs' and r['tool_candidate'] == 4
    assert screen.counting_methods('unknown', 1)['D1']['covered']
    assert not screen.counting_methods('unknown', 1)['D3']['covered']
    assert not any(r['covered'] for r in screen.counting_methods('3', None).values())


def test_three_frame_median_requires_all_three():
    frames = {'U32': {'answer': '1', 'status': 'ok'}, 'U64': {'answer': '3', 'status': 'ok'}}
    assert screen.median_method('8', screen.COUNT, frames)['answer'] == '3.0'
    frames['U64']['status'] = 'transport_failure'
    assert screen.median_method('8', screen.COUNT, frames)['answer'] == '8'
    frames['U64'] = {'status': 'ok', 'answer': 'not numeric'}
    assert not screen.median_method('8', screen.COUNT, frames)['covered']


def test_synthetic_end_to_end_fallback_denominator_and_covered_baseline():
    qs = [dict(id=k, scene_name='s'+str(k), question_type=screen.REL, options=['A. desk', 'B. door'],
               question='Measuring from the closest point of each object, which of these objects (door, desk) is the closest to the bed?')
          for k in (1, 2)]
    objects = [dict(box(i, x), label=label) for i, x, label in [(0, 0, 'bed'), (1, 1, 'door'), (2, 9, 'desk')]]
    predicted = screen.predict(qs, {'s1': objects, 's2': objects[:-1]}, {m: {1: 'A', 2: 'B'} for m in screen.MODELS}, {})
    scored = screen.score_predictions(predicted, {1: 'B', 2: 'B'})
    r = screen.summarize(scored, (screen.REL,), screen.REL, 'q36', 'A_unique', True)
    assert (r['n'], r['covered'], r['score'], r['baseline'], r['gain']) == (2, 1, 1, .5, .5)
    assert (r['covered_tool'], r['covered_method'], r['covered_baseline']) == (1, 1, 0)
    assert r['question_ci95'] == [0, 1] and not r['passes']
    empty = screen.summarize([], (screen.DIRECTIONS[0],), screen.DIRECTIONS[0], 'q3', 'B_unique', True)
    assert empty['coverage'] is None and empty['passes'] is None


def test_prediction_identity_and_atomic_replay(tmp_path):
    qs = {1: {'scene_name': 'ok', 'question_type': screen.COUNT}}
    row = dict(qid=1, scene_id='ok', question_type=screen.COUNT)
    assert screen.index_rows([row], qs)[1] == row
    with pytest.raises(ValueError):
        screen.index_rows([row, row], qs)
    with pytest.raises(ValueError):
        screen.index_rows([dict(row, scene_id='wrong')], qs)
    p = Path(tmp_path) / 'sealed.json'
    screen.sealed(p, [1])
    screen.sealed(p, [1])
    with pytest.raises(ValueError):
        screen.sealed(p, [2])
    assert screen.read(p) == [1]


def test_exact_three_point_gain_can_pass_without_rounding():
    rows = []
    for i in range(100):
        baseline, score = (.3, .4 if i < 30 else .3)
        rows.append(dict(qid=i, scene_id=str(i % 5), question_type=screen.SIZE, models={
            'q36': dict(baseline_score=baseline, methods={'C1': dict(
                score=score, tool_score_on_covered=score, reason='nearest_log', covered=True)})}))
    result = screen.summarize(rows, (screen.SIZE,), screen.SIZE, 'q36', 'C1', True)
    assert result['gain'] == .03 and result['question_ci95'][0] > 0 and result['passes']
