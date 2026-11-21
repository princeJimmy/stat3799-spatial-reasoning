from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_v6_guard as guard
from test_gpt4o_vsi_v1_rate_guard import api_answer, cell, row, t, w


def journal(n, timeouts):
    starts = {f'attempt_{i}':dict(started_at=f'2026-11-22T00:{i//60:02d}:{i%60:02d}Z')
              for i in range(n)}
    records = {f'attempt_{i}':dict(http_status=None if i in timeouts else 200,
                                   error='ConnectTimeout' if i in timeouts else None)
               for i in reversed(range(n))}
    return starts, records


def test_rolling_window_strict_boundary_and_dispatch_order():
    starts, records = journal(52, {0, 10, 20, 30, 40, 50})
    data = guard.connection_windows(starts,records)
    assert data['window_count'] == 3 and data['max_connect_timeouts'] == 5
    assert data['first_violation'] is None
    records['attempt_1'] = dict(error='ConnectTimeout',http_status=None)
    data = guard.connection_windows(starts,records)
    hit = data['first_violation']
    assert (hit['first_index'],hit['last_index']) == (1,50)
    assert [x.split('_')[-1] for x in hit['connection_timeouts']] == ['0','1','10','20','30','40']


def test_read_errors_unresolved_and_nontransport_do_not_count_as_connect_timeouts():
    starts, records = journal(50,set(range(6)))
    del records['attempt_10']
    records['attempt_0'] = dict(error='ReadTimeout',http_status=None)
    records['attempt_20'] = dict(error='ConnectTimeout',http_status=502)
    records['attempt_21'] = dict(error='unknown_completion',http_status=None)
    assert guard.connection_windows(starts,records)['first_violation'] is None
    records['attempt_0'] = dict(error='ConnectTimeout',http_status=None)
    assert guard.connection_windows(starts,records)['first_violation']['unsettled'] == ['attempt_10']
    del starts['attempt_49'], records['attempt_49']
    assert guard.connection_windows(starts,records)['window_count'] == 0


def monitor(cells):
    sched = {('main',c['cell_id']) for c in cells} | {('probe',cells[0]['cell_id'])}
    return guard.KnownCost('A',cells,sched,set(),pilot=True)


def test_reserve_and_projection_do_not_trigger_known_cost_gate():
    cs = [cell(i,arm='R' if i<10 else 'RL') for i in range(70)]
    price = monitor(cs)
    for c in cs[:10]:
        price.observe(row(c,usage=None,reserve_nanos=10**10))
    # The only measured RL is expensive enough that the projected cost of 59
    # remaining RL calls would exceed the old projected gate. Actual spend is low.
    price.observe(row(cs[10],usage=dict(prompt_tokens=20000,completion_tokens=0),reserve_nanos=999))
    state = price.snapshot()
    assert state['known_usd'] == .05 and state['matched_cells'] == 11 and not state['exceeded']
    price.observe(row(cs[10],usage=dict(prompt_tokens=200000,completion_tokens=0),reserve_nanos=999))
    assert price.snapshot()['exceeded'] and price.snapshot()['matched_cells'] == 11


def test_cost_at_twenty_percent_and_at_one_token_over():
    c = cell(7)
    price = monitor([c])
    price.expected[c['cell_id']] = 10000000
    price.observe(row(c,usage=dict(prompt_tokens=4800,completion_tokens=0)))
    assert price.snapshot()['known_usd'] == .012 and not price.snapshot()['exceeded']
    price.observe(row(c,usage=dict(prompt_tokens=1,completion_tokens=0)))
    assert price.snapshot()['exceeded']


@pytest.mark.parametrize('prior_count,expected_sends',[(49,1),(50,0)])
def test_recover_and_enforce_first_window_with_old_unknown_reserves(tmp_path,prior_count,expected_sends):
    cs = [cell(i, split='h1') for i in range(53)]
    scheduled = {('main',c['cell_id']) for c in cs} | {('probe',cs[0]['cell_id'])}
    with (patch.object(t,'OUT',tmp_path), patch.object(w,'OUT',tmp_path),
          patch.object(w.inputs,'load_cells',return_value=cs),
          patch.object(guard.prior.previous,'plans',return_value=(scheduled,set())),
          patch.object(w.inputs,'body_bytes',return_value=b'{}'),
          patch.object(t.scanqa,'api_key',return_value='fake'),
          patch.object(t,'transmit',return_value=api_answer()) as mocked):
        ledger = t.Ledger()
        for i,c in enumerate(cs[:prior_count]):
            identity = t.identity(c['cell_id'],'numeric','main')
            with patch.object(t,'now',return_value=f'2025-11-22T00:00:{i:02d}.000+00:00'):
                name = ledger.start(c,identity,'A','numeric','main',5000000,100,c['body_sha256']['numeric'])
                reply = t.empty_result('ConnectTimeout') if i < 6 else api_answer()
                t.finish(ledger.settle(name,reply))
        with pytest.raises(guard.prior.previous.GuardStop), guard.enforce():
            t.run_cells(cs,'A','numeric')
        assert mocked.call_count == expected_sends
        receipt=t._read(tmp_path/'revision_6/GUARD_STOP.json')
        assert receipt['reasons'] == ['connect_timeouts_over_10pct_in_50_consecutive_attempts']
        assert receipt['windows']['first_violation']['last_index'] == 50
        assert not receipt['cost']['exceeded']
        drained=t._read(tmp_path/'revision_6/AFTER_DRAIN.json')
        assert drained['budget']['total']['unknown_usd'] == .03
        assert drained['budget']['total']['inflight_usd'] == 0
        assert drained['windows']['first_violation']['unsettled'] == []
