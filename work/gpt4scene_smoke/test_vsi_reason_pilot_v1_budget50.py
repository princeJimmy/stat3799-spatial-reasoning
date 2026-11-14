import json
from unittest.mock import MagicMock

import pytest
import vsi_reason_pilot_v1_budget50 as b
import vsi_reason_pilot_v1_runtime as runtime
import vsi_reason_pilot_v1_amended as previous
from test_vsi_reason_pilot_v1 import cell


def prepare_engine(root, monkeypatch):
    monkeypatch.setattr(runtime.engine, 'OUT', root)
    monkeypatch.setattr(runtime, 'PRIVATE', root)
    monkeypatch.setattr(runtime.engine, 'write', runtime.base.raw_write)
    monkeypatch.setattr(runtime.engine, 'BUDGET_MICROCNY', 30_000_000)
    monkeypatch.setattr(previous, 'BUDGET', b.LIMIT)
    previous.activate_budget()


def test_includes_prior_exposure_and_denies_over_fifty_before_sending(tmp_path,monkeypatch):
    prepare_engine(tmp_path,monkeypatch)
    c=cell('U32'); c['reserved_cost_microcny']=39_538_412
    first=previous.AmendedClient('https://example.invalid','stub',MagicMock())
    attempt=first.admit(c,1,tmp_path/'fixture');attempt.update(status='transport_failure',usage=None)
    first.settle(c,1,attempt)
    resumed=previous.AmendedClient('https://example.invalid','stub',MagicMock())
    c2=dict(c,cell_id='approved-pending',reserved_cost_microcny=1_076_808)
    second=resumed.admit(c2,1,tmp_path/'fixture2')
    assert second is not None and resumed.budget_snapshot()['budget_cny']==50
    second.update(status='transport_failure',usage=None);resumed.settle(c2,1,second)
    c3=dict(c,cell_id='will-not-fit',reserved_cost_microcny=9_384_781)
    assert resumed.admit(c3,1,tmp_path/'fixture3') is None
    assert b.inputs.read(tmp_path/'budget_stop.json')['budget_cny']==50
    assert not (tmp_path/'attempt_starts'/'will-not-fit_1.json').exists()


def test_one_failed_attempt_resumes_at_two_and_preserves_original_bytes(tmp_path,monkeypatch):
    prepare_engine(tmp_path,monkeypatch)
    c=cell('U32');client=previous.AmendedClient('https://example.invalid','stub',MagicMock())
    prior=client.admit(c,1,tmp_path/'req');prior.update(status='transport_failure',usage=None,retry_allowed=True)
    client.settle(c,1,prior);paths=runtime.engine.attempt_paths(c['cell_id'],1);hashes=[b.inputs.sha(p) for p in paths]
    response=MagicMock();response.__enter__.return_value=response;response.status_code=200
    response.text=json.dumps(dict(model=b.inputs.MODEL,id='fixture',choices=[dict(message=dict(content='2'),finish_reason='stop')],usage=dict(prompt_tokens=50,completion_tokens=1)))
    session=MagicMock();session.post.return_value=response;monkeypatch.setattr(runtime.requests,'Session',lambda:session)
    resumed=previous.AmendedClient('https://example.invalid','stub',MagicMock())
    assert resumed.request(c)=='ok' and resumed.request(c)=='ok' and session.post.call_count==1
    assert [b.inputs.sha(p) for p in paths]==hashes and b.inputs.read(tmp_path/'responses'/(c['cell_id']+'.json'))['attempts']==2
    assert resumed.budget_snapshot()['attempts_started']==2


def test_frozen_worker_receives_exact_budget_and_full_verifier(monkeypatch):
    monkeypatch.setattr(previous,'BUDGET',40);monkeypatch.setattr(previous,'verified',lambda:None)
    def observed():
        assert previous.BUDGET==50 and previous.verified is b.verified
        return 'original-worker'
    monkeypatch.setattr(previous,'worker',observed)
    assert b.worker()=='original-worker'
