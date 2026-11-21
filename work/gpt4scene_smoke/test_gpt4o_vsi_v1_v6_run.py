"""Synthetic transport outcomes, immutable receipts, seal identities and registration checks."""
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_v6_run as run


def ledger_fixture():
    history = defaultdict(list)
    starts, records = {}, {}
    def add(cell, number, error, part='A', pending=False):
        start = dict(identity=cell, cell_id=cell, namespace='main', part=part, attempt=number)
        name = f'{cell}__{number:02d}'
        starts[name] = start
        if not pending:
            row = dict(start, error=error, retry_class='server' if error else None,
                       http_status=None if error else 200, status='transport_failure' if error else 'ok')
            records[name] = row
            history[cell].append(row)
    add('one', 1, 'ConnectTimeout')
    add('one', 2, 'ReadTimeout')
    add('one', 3, None)
    add('two', 1, 'ConnectTimeout', 'B')
    add('three', 1, 'ConnectTimeout', 'B')
    add('three', 2, None, 'B', pending=True)
    parts = {p:dict(attempt_count=sum(s['part']==p for s in starts.values()), known_usd=.021 if p=='A' else 0,
                    unknown_usd=.12, inflight_usd=0 if p=='A' else .06, exposure_usd=.141 if p=='A' else .18)
             for p in ('A','B')}
    return SimpleNamespace(starts=starts, records=records, history=history,
                           snapshot=lambda:dict(parts=parts, total={}))


def test_timeouts_distinguished_by_attempt_and_followed_to_last_retry():
    audit = run.transport_audit(ledger_fixture())
    a, b = (audit['parts'][x] for x in ('A','B'))
    assert a['timeouts'] == dict(ConnectTimeout=1, ReadTimeout=1, Timeout=0)
    assert a['timeout_outcomes'] == {'received_after_retry':2}
    assert a['known_usd']==.021 and a['unknown_usd']==.12 and a['retry_count']==2
    assert b['timeout_outcomes'] == {'retry_pending':1, 'inflight':1}
    assert audit['timeout_attempts'][0]['retry_attempts'] == [2,3]


def test_immutable_stage_budget_is_reused_if_later_stages_run(tmp_path, monkeypatch):
    (tmp_path/'revision_6').mkdir()
    monkeypatch.setattr(run.flow, 'OUT', tmp_path)
    lines = []
    first = run.append_transport_report(lines, 'calibration', run.transport_audit(ledger_fixture()))
    assert any('读取超时' in line for line in lines)
    with patch.object(run.flow.transport, 'Ledger', side_effect=AssertionError('unexpected late budget read')):
        assert run.append_transport_report([], 'calibration') == first
    with pytest.raises(ValueError):
        run.append_transport_report([], 'calibration', dict(first, total_budget=dict(changed=True)))


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    for name in ('revision_3','revision_5','revision_6'):
        (tmp_path/name).mkdir()
        (tmp_path/name/'AMENDMENT.md').write_text(name)
    monkeypatch.setattr(run.flow, 'OUT', tmp_path)
    return tmp_path


def test_seal_keeps_frozen_parser_and_binds_both_monitoring_policies(sandbox):
    path = sandbox/'predictions_A.json'
    with run.methods():
        run.science.freeze(path, {'rows':[]})
    seal = run.science.read(path)
    assert seal['parser_spec']['revision'] == 'revision_3'
    assert seal['format_monitoring_amendment_sha256'] == run.flow.sha(sandbox/'revision_5/AMENDMENT.md')
    assert seal['run_amendment_sha256'] == run.flow.sha(sandbox/'revision_6/AMENDMENT.md')


def test_registration_carries_over_supplement_scope_and_new_cost_rules(sandbox):
    (sandbox/'PREREGISTRATION_DRAFT.md').write_text('确证预注册草稿')
    (sandbox/'calibration_values.json').write_text('{}')
    with run.methods(), patch.object(run.words, 'verify_published'), patch.object(run.words, 'publish_registration') as reg:
        run.prior.preregister(dict(coefficient=1, enable_size_list=False))
    text = reg.call_args.args[1]
    assert run.POLICY in text and run.v5.SUPPLEMENT in text
    assert '批内 Holm 校正三项' in text
