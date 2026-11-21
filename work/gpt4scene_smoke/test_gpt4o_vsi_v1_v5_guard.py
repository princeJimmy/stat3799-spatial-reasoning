"""Revision five stop rules tested against synthetic cached and in-flight replies."""
import hashlib
from threading import Event
from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_v5_guard as guard
from test_gpt4o_vsi_v1_rate_guard import api_answer, area_cells, cell, row, t, w


def reply(monitor, c, text='2', **fields):
    monitor.observe([row(c, text, **fields)])


def test_live_gate_waits_for_thirty_and_checks_refusal_separately():
    cs = [cell(i, split='h1') for i in range(32)]
    monitor = guard.AnswerRates('holdouts', cs)
    for c in cs[:29]:
        reply(monitor, c, 'Sorry.' if c['qid'] < 13 else '2')
        assert monitor.stop_reasons() == []
    reply(monitor, cs[29])
    assert monitor.stop_reasons() == ['refusals_over_40pct:' + w.SIZE]


def test_five_and_forty_percent_exactly_are_accepted():
    cs = [cell(i, split='h1') for i in range(41)]
    monitor = guard.AnswerRates('holdouts', cs)
    for c in cs[:40]:
        n = c['qid']
        reply(monitor, c, 'Sorry.' if n < 16 else '2-4' if n < 18 else '2')
    assert monitor.stop_reasons() == []
    reply(monitor, cs[40], 'two point five')
    assert monitor.stop_reasons() == ['non_refusal_unparseable_over_5pct:' + w.SIZE]


def test_short_group_checked_on_own_completion_and_retry_is_not_terminal():
    areas = area_cells()
    cs = [cell(20), cell(21), cell(22, arm='RL')]
    monitor = guard.AnswerRates('calibration', areas + cs)
    reply(monitor, cs[0], 'one to four')
    assert monitor.stop_reasons() == []
    timeout = row(cs[1], status='transport_failure', retry_class='server')
    monitor.observe([timeout])
    assert monitor.stop_reasons() == []
    monitor.observe([timeout, dict(timeout, retry_class=None, attempt=2)])
    assert monitor.stop_reasons() == ['non_refusal_unparseable_over_5pct:' + w.SIZE + '/R']
    group = monitor.snapshot()['groups'][w.SIZE + '/R']
    assert group['received'] == 1 and group['complete'] and group['transport_failure'] == 1


@pytest.mark.parametrize('positive, stops', [(9, True), (10, False)])
def test_area_fit_evaluated_only_after_all_fourteen_terminal(positive, stops):
    areas = area_cells()
    monitor = guard.AnswerRates('calibration', areas)
    for i, c in enumerate(areas):
        assert monitor.stop_reasons() == []
        reply(monitor, c, '0' if i < 14 - positive else '4')
    assert bool(monitor.stop_reasons()) == stops
    assert monitor.snapshot()['area_fit']['positive'] == positive


def test_zero_received_does_not_divide_by_zero_and_b_reuses_calibration():
    c = cell(5)
    other = cell(5, arm='M')
    monitor = guard.AnswerRates('B', [c, other])
    reply(monitor, c, status='transport_failure', retry_class=None)
    reply(monitor, other, status='transport_failure', retry_class=None)
    assert monitor.stop_reasons() == []
    assert monitor.snapshot()['groups'][w.SIZE]['received'] == 0
    monitor = guard.AnswerRates('B', [c, other])
    reply(monitor, c, 'Sorry.', part='A')
    reply(monitor, c, 'Sorry.', part='A')
    assert not monitor.stop_reasons()
    reply(monitor, other, '5', part='B')
    assert monitor.stop_reasons() == ['refusals_over_40pct:' + w.SIZE]


def test_transport_resumes_old_cells_and_drains_admitted_requests(tmp_path):
    cs = [cell(i, split='h1') for i in range(33)]
    for c in cs:
        c['body_sha256']['numeric'] = hashlib.sha256(str(c['qid']).encode()).hexdigest()
    schedule = {('main', c['cell_id']) for c in cs} | {('probe', cs[0]['cell_id'])}
    (tmp_path/'revision_4').mkdir()
    (tmp_path/'revision_4/GUARD_STOP.json').write_text('historical')
    stopped = Event()
    write = t._write

    def write_and_signal(path, data, **kwargs):
        write(path, data, **kwargs)
        if path == tmp_path/'revision_5/GUARD_STOP.json':
            stopped.set()

    def fake_request(body, key):
        if body == b'29':
            return api_answer('10-11')
        assert body == b'30' and stopped.wait(5)
        return api_answer('3')

    pacer = t.Pacer()
    pacer.workers = 2
    with (patch.object(t, 'OUT', tmp_path), patch.object(w, 'OUT', tmp_path),
          patch.object(w.inputs, 'load_cells', return_value=cs),
          patch.object(guard.prior.previous, 'plans', return_value=(schedule, set())),
          patch.object(w.inputs, 'body_bytes', side_effect=lambda c,p: str(c['qid']).encode()),
          patch.object(t.scanqa, 'api_key', return_value='fake'), patch.object(t, '_write', write_and_signal),
          patch.object(t, 'Pacer', return_value=pacer), patch.object(t, 'transmit', side_effect=fake_request) as send):
        ledger = t.Ledger()
        for i,c in enumerate(cs[:29]):
            key = t.identity(c['cell_id'], 'numeric', 'main')
            name = ledger.start(c, key, 'A', 'numeric', 'main', 5000000, 100, c['body_sha256']['numeric'])
            t.finish(ledger.settle(name, api_answer('two point five' if i == 0 else '2')))
        with pytest.raises(guard.prior.previous.GuardStop), guard.enforce():
            t.run_cells(cs, 'A', 'numeric')
        assert send.call_count == 2
        assert (tmp_path/'revision_4/GUARD_STOP.json').read_text() == 'historical'
        hit = t._read(tmp_path/'revision_5/GUARD_STOP.json')
        drained = t._read(tmp_path/'revision_5/AFTER_DRAIN.json')
        assert hit['reasons'] == ['non_refusal_unparseable_over_5pct:' + w.SIZE]
        assert hit['answers']['groups'][w.SIZE]['received'] == 30
        assert drained['answers']['groups'][w.SIZE]['received'] == 31
        assert drained['budget']['total']['inflight_usd'] == 0
        assert t.get_response(cs[31]['cell_id'], 'numeric') is None
        with pytest.raises(guard.prior.previous.GuardStop), guard.enforce():
            pytest.fail('A persisted revision five stop must prevent a retry')
