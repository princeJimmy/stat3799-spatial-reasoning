"""Revision 4 fixtures are synthetic. Tests never open reference datasets or send requests."""
from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_rate_run as run


def observation(qid, answer, *, task=None, arm='R', split='dev', refused=False, status='ok'):
    task = task or run.science.router.ROOM
    cell = dict(qid=qid, cell_id=str(qid) + arm, arm=arm, split=split, scene_id='scene',
                question_type=task, prompt='Example')
    response = dict(cell_id=cell['cell_id'], status=status, answer=answer,
                    finish_reason='stop', refusal='refused' if refused else None)
    with run.words.extended_parser():
        return run.science.observations([cell], {cell['cell_id']: response}, 'numeric')[0]


def test_audit_denominators_and_nonoverlapping_categories():
    rows = [observation(1, 'two'), observation(2, '4', refused=True), observation(3, 'n/a'),
            observation(4, '', status='transport_failure'), observation(1, '1', arm='RL')]
    base, listed = run.dispositions(rows)
    assert (base['planned'], base['received'], base['union_count']) == (4, 3, 2)
    assert base['refused'] == ['2R'] and base['other_unparseable'] == ['3R']
    assert base['transport_failures'] == ['4R']
    assert listed['received'] == 1 and listed['union_count'] == 0


def test_area_gate_uses_only_strictly_positive_parseable_received_estimates(tmp_path):
    with patch.object(run.flow, 'OUT', tmp_path):
        (tmp_path/run.REVISION).mkdir()
        rows = [observation(i, 'Three.') for i in range(14)]
        rows[-1] = observation(13, '1', refused=True)
        rows[-2] = observation(12, '-1')
        rows[-3] = observation(11, '0')
        rows[-4] = observation(10, '', status='transport_failure')
        ids = run.positive_area_ids(rows)
        assert ids == list(range(10))
        run.area_gate(ids)
        rows[9] = observation(9, 'unknown')
        with patch.object(run.science, 'published', return_value={'rows':rows}), patch.object(
                run, 'original_score_calibration', side_effect=AssertionError('must not read targets')):
            with pytest.raises(run.flow.transport.InterruptedRun):
                run.verified_fit()
        assert run.flow.read(f'{run.REVISION}/AREA_FIT_STOP.json')['available'] == 9
        assert not (tmp_path/'calibration_values.json').exists()


def test_missing_model_estimate_with_unique_distance_and_official_sensitivity(tmp_path):
    for rev in ('revision_3', 'revision_4'):
        (tmp_path/rev).mkdir()
        (tmp_path/rev/'AMENDMENT.md').write_text(rev)
    task = run.science.router.DIST
    rows = [observation(1, '99', task=task, split='h1', refused=True),
            observation(2, 'Two', task=task, split='h1')]
    pool = dict(mode='unique', unique=dict(answer=3.0, covered=True))
    with patch.object(run.flow, 'OUT', tmp_path), run.amended_scoring():
        pred = run.science.prepare_a(rows, dict(enable_size_list=False, coefficient=1),
                                     {'1':pool, '2':pool})
        run.science.freeze(tmp_path/'predictions_A.json', dict(rows=rows, predictions=pred))
    blob = run.science.read(tmp_path/'predictions_A.json')
    assert blob['rows'][0]['answer'] == '99'  # explicit refusal must suppress a numeric-looking answer
    assert blob['rows'][0]['refused']
    assert blob['run_amendment_sha256'] == run.flow.sha(tmp_path/'revision_4/AMENDMENT.md')
    assert blob['parser_spec']['revision'] == 'revision_3'
    assert pred[0]['outputs']['numeric'] == {'R':'','route':''}
    assert pred[1]['outputs']['numeric']['route'] == '3.0'
    assert pred[1]['outputs']['original']['route'] == ''
    assert run.science.vsi.score(pred[0]['outputs']['numeric']['route'], task, '3.0') == 0


def test_report_stratifies_refusals_by_original_task_and_condition(tmp_path):
    rows = [observation(1, 'unknown', split='h1'), observation(2, '5', split='h2', arm='RL')]
    (tmp_path/run.REVISION).mkdir()
    with patch.object(run.flow, 'OUT', tmp_path), patch.object(run.science, 'published', return_value={'rows':rows}):
        lines = []
        run.append_dispositions(lines, 'A')
        audit = run.flow.read(f'{run.REVISION}/answer_disposition_A.json')
    assert len(audit) == 2
    assert 'R_G32' in '\n'.join(lines) and 'R_U32+L' in '\n'.join(lines)
    assert 'room_size_estimation' in '\n'.join(lines)
