"""Synthetic execution-order and prediction-seal checks for the fifth amendment."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import gpt4o_vsi_v1_v5_run as run
from test_gpt4o_vsi_v1_rate_run import observation


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    for revision in ('revision_3', 'revision_5'):
        (tmp_path / revision).mkdir()
        (tmp_path / revision / 'AMENDMENT.md').write_text(revision)
    monkeypatch.setattr(run.flow, 'OUT', tmp_path)
    supplement = SimpleNamespace(append_refusal_rates=Mock(), append_supplement_a=Mock())
    monkeypatch.setitem(sys.modules, 'gpt4o_vsi_v1_v5_supplement', supplement)
    return tmp_path, supplement


def test_seal_binds_current_amendment_with_original_parser_and_missing_estimate_fallback(scratch):
    root, _ = scratch
    task = run.science.router.DIST
    rows = [observation(1, 'about 50', split='h1', task=task, refused=True)]
    with run.methods():
        pred = run.science.prepare_a(rows, dict(enable_size_list=False, coefficient=1), {
            '1':dict(mode='unique', unique=dict(answer=3.0, covered=True))})
        run.science.freeze(root / 'predictions_A.json', dict(rows=rows, predictions=pred))
    seal = run.science.read(root / 'predictions_A.json')
    assert seal['run_amendment_sha256'] == run.flow.sha(root/'revision_5/AMENDMENT.md')
    assert seal['parser_spec']['revision'] == 'revision_3'
    assert seal['predictions'][0]['outputs']['numeric'] == {'R':'','route':''}
    assert seal['rows'][0]['answer'] == 'about 50' and seal['rows'][0]['refused']
    with run.methods():
        pass  # Reopening the sealed stage is safe.


def test_calibration_gate_precedes_reference_read_and_counts_pos_only(scratch):
    root, supplement = scratch
    rows = [observation(i, 'two' if i < 9 else '0') for i in range(14)]
    with patch.object(run.science, 'published', return_value={'rows':rows}), patch.object(
            run.rate, 'original_score_calibration', side_effect=AssertionError('reference read')) as fit, run.methods():
        with pytest.raises(run.flow.transport.InterruptedRun):
            run.science.score_calibration()
    assert not fit.called and (root/'revision_5/AREA_FIT_STOP.json').is_file()
    assert not supplement.append_refusal_rates.called


def test_registration_records_primary_and_prespecified_supplement(scratch):
    root, _ = scratch
    (root/'PREREGISTRATION_DRAFT.md').write_text('确证预注册草稿，primary')
    (root/'calibration_values.json').write_text('{}')
    with run.methods(), patch.object(run.words, 'verify_published'), patch.object(run.words, 'publish_registration') as register:
        run.prior.preregister(dict(coefficient=1, enable_size_list=False))
    doc = register.call_args.args[1]
    assert run.MONITORING in doc and run.SUPPLEMENT in doc
    assert '批内 Holm 校正三项' in doc and run.flow.sha(root/'revision_5/AMENDMENT.md') in doc


def test_full_a_sequence_publishes_calibration_and_registration_before_holdouts(scratch):
    steps = []
    cells = [dict(arm='R'), dict(arm='RL')]
    def collect(stage, actual, calibration=None):
        steps.append('seal ' + stage)
        if stage == 'A':
            assert actual == [dict(arm='R')]
    def fit():
        assert steps[-1] == 'seal calibration'
        steps.append('read dev refs')
        return dict(enable_size_list=False, coefficient=1)
    def score():
        assert steps[-1] == 'seal A'
        steps.append('read heldout refs')
    with run.methods(), patch.object(run.prior, 'collect_then_seal', collect), patch.object(
            run.science, 'score_calibration', fit), patch.object(run.prior, 'publish', side_effect=lambda *_:steps.append('publish')), patch.object(
            run.science, 'published'), patch.object(run.prior.phase2, 'verify_published'), patch.object(
            run.prior, 'preregister', side_effect=lambda *_:steps.append('preregister')), patch.object(
            run.science, 'score_a', score), patch.object(run.science,'render_report'), patch.object(
            run.prior, 'report_state'), patch.object(run.prior,'final_report'):
        run.prior.stage_a({}, [dict(arm='R')], cells)
    assert steps == ['seal calibration','read dev refs','publish','preregister','seal A','read heldout refs']


def test_calibration_report_adds_rates_before_first_seal(scratch):
    root, supplement = scratch
    rows = [observation(1, 'I cannot tell')]
    supplement.append_refusal_rates.side_effect = lambda lines, stage, rows: lines.append('fixture 1/1')
    with run.methods(), patch.object(run.science, 'published', return_value=dict(rows=rows)):
        run.science.freeze(root/'CALIBRATION.md', 'calibration\n')
    assert (root/'CALIBRATION.md').read_text() == 'calibration\nfixture 1/1\n'
    assert supplement.append_refusal_rates.call_count == 1
