from collections import Counter
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
import vsi_reason_pilot_v1_amended as a
import vsi_reason_pilot_v1_amended_analysis as sa
import vsi_reason_pilot_v1_runtime as r
import vsi_reason_pilot_v1_inputs as i
from test_vsi_reason_pilot_v1 import cell


def selection():
    rows=[];pilot=[]
    for j,(t,n) in enumerate(i.COUNTS.items()):
        ids=[1000*j+x for x in range(n)];rows += [dict(id=q,scene_name=str(q%10),question_type=t) for q in ids];pilot+=ids[:5]
    order=[x['id'] for x in rows]
    return dict(rows=rows,all_ids=order,pilot_ids=pilot,allowed_development_ids=order)


def test_stratified_subset_includes_entire_pilot_room_and_is_reproducible():
    s=selection();v=a.subset(s);ids=set(v['thinking_ids']);assert len(ids)==100 and set(s['pilot_ids'])<=ids
    assert Counter(x['question_type'] for x in s['rows'] if x['id'] in ids)==a.COUNTS
    assert set(range(2000,2014))<=ids
    assert v==a.subset(dict(s,rows=s['rows'][::-1]))


def test_amended_queue_is_exact_filter_not_new_cells_or_repeated_pilot():
    s=selection();ids=set(a.subset(s)['thinking_ids']);cells=[dict(qid=q,config=c,cell_sha256=str((q,c))) for q in s['all_ids'] for c in i.CONDITIONS];included=a.included(cells,ids)
    assert len(included)==730 and Counter(c['config'] for c in included)==dict(TH=100,THL=100,U32=265,U64=265)
    assert len([c for c in included if c['qid'] not in s['pilot_ids']])==650
    assert all(x is y for x,y in zip(included,[c for c in cells if c['qid'] in ids or c['config'] in ('U32','U64')]))


def test_budget_survives_resume_and_enforces_forty_not_thirty(tmp_path,monkeypatch):
    monkeypatch.setattr(r.engine,'OUT',tmp_path);monkeypatch.setattr(r,'PRIVATE',tmp_path)
    monkeypatch.setattr(r.engine,'BUDGET_MICROCNY',30_000_000);monkeypatch.setattr(r.engine,'write',r.base.raw_write);a.activate_budget()
    c=cell('U32');c['reserved_cost_microcny']=31_000_000
    client=a.AmendedClient('https://example.invalid','stub',MagicMock());record=client.admit(c,1,tmp_path/'q')
    assert record is not None;record.update(status='transport_failure',usage=None);client.settle(c,1,record)
    new=a.AmendedClient('https://example.invalid','stub',MagicMock());assert new.budget_snapshot()['budget_exposure_cny']==31
    c2=dict(c,cell_id='another',reserved_cost_microcny=9_000_001);assert new.admit(c2,1,tmp_path/'q2') is None
    assert i.read(tmp_path/'budget_stop.json')['budget_cny']==40 and len(list((tmp_path/'attempt_starts').glob('*')))==1


def test_finalized_pilot_skipped_both_success_and_transport_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(r.engine,'OUT',tmp_path);cs=[]
    for config,status in [('TH','ok'),('U32','transport_failure')]:
        c=cell(config);cs.append(c);r.write(tmp_path/'responses'/(c['cell_id']+'.json'),dict(c,status=status))
    new=cell('U64');assert a.pending(cs+[new])==[new]


def test_unknown_completion_never_reissued(tmp_path,monkeypatch):
    monkeypatch.setattr(r.engine,'OUT',tmp_path);monkeypatch.setattr(r,'PRIVATE',tmp_path);monkeypatch.setattr(a,'A',tmp_path/'audit')
    c=cell('TH');client=r.engine.Client('https://example.invalid','stub');client.admit(c,1,tmp_path/'file')
    with pytest.raises(ValueError,match='Unsettled'):a.verify_scope([c])
    assert len(list((tmp_path/'audit/events').glob('interrupted_*.json')))==1


def test_early_analysis_rejects_before_any_reference_is_opened(tmp_path,monkeypatch):
    monkeypatch.setattr(sa,'P',tmp_path);monkeypatch.setattr(a,'verified',lambda *args: ({},[],{}));monkeypatch.setattr(sa,'read_rows',lambda *args: pytest.fail('reference opened'))
    with pytest.raises(FileNotFoundError):sa.analyze()


def val(score,cost):
    return dict(score=score,usage={'prompt_tokens':2,'completion_tokens':2},token_breakdown={'reasoning_tokens':0,'answer_tokens':2,'output_tokens':2},known_cost_microcny=cost,unknown_reserve_microcny=0,parse_valid=True,finish_reason='stop',status='ok')


def test_paired_denominators_interaction_and_equal_question_costs():
    rows=[];ids={0,1}
    for q in range(4):
        d={'R_G32':val(.2 if q in ids else 1.,1000),'U32':val(.5,2000),'U64':val(.6,4000)}
        if q in ids:d.update(RL=val(.3,2000),TH=val(.4,3000),THL=val(.7,9000))
        rows.append(dict(qid=q,scene_id=str(q%2),question_type=i.TASKS[0],conditions=d))
    scores=sa.summarize(rows,ids);think=scores['thinking100']['by_task']['all'];unif=scores['uniform265']['by_task']['all']
    assert think['n']==2 and unif['n']==4;assert think['means']['R_G32']==pytest.approx(.2) and unif['means']['R_G32']==pytest.approx(.6)
    assert think['comparisons']['list_x_thinking']['difference']==pytest.approx(.2)
    assert think['comparisons']['TH - R_G32']['passes'] and not unif['comparisons']['U32 - R_G32']['passes']
    pair=think['comparisons']['THL - TH']['cost_effectiveness'];assert pair['gain_points']==pytest.approx(30) and pair['cny_per_point_gained']==pytest.approx(.006/30)
    assert think['resources']['THL']['cost_vs_R_G32']['cny_per_point_gained']==pytest.approx(.008/50)


def test_no_gain_zero_and_savings_are_not_spurious_cost_effectiveness():
    assert sa.cost_effect(.05,0)['signed_ratio'] is None
    assert sa.cost_effect(.05,-1)['cny_per_point_gained'] is None and sa.cost_effect(.05,-1)['signed_ratio']==-.05
    assert sa.cost_effect(-.05,2)['interpretation']=='省钱且提分' and sa.cost_effect(None,2)['cny_per_point_gained'] is None
