"""Pairing, coverage and score-import checks on synthetic, answer-free fixtures."""
from unittest.mock import patch

import pytest
import router_v2_confirm_v1_analysis as a
import router_v2_confirm_v1_inputs as i


def test_uncovered_am_and_v1_relative_identity():
    ans,tr=a.component_answers(i.REL,'q3','C',None,dict(answer=None,reason='missing_category'))
    assert ans=={'R':'C','V1':'C','V2':'C','A_min':'C'}
    assert not tr['A_min']['covered']
    ans,tr=a.component_answers(i.REL,'q36','C',None,dict(answer='A',reason='minimum'))
    assert ans['A_min']=='A' and 'V2' not in ans and tr['A_min']['covered']


def test_failure_and_list_comparator_independent():
    pool={'components':[{'size':[.4,.1,.2],'component_id':'ids_1'}]}
    ans,tr=a.component_answers(i.SIZE,'q3','64',None,pool)
    assert set(ans)=={'R','C3','V2'} and tr['C3']['covered']
    assert float(ans['V2'])==pytest.approx((40*64)**.5)
    assert a.component_answers(i.SIZE,'q3',None,'60',pool)==({'L':'60'},{})
    ans,tr=a.component_answers(i.SIZE,'q36','UNKNOWN','60',pool)
    assert ans['C2']==ans['C3']=='UNKNOWN'
    assert not tr['C2']['covered'] and not tr['C3']['covered']


def test_imported_absolute_and_area_never_call_scorer():
    raw=[dict(group=1,scene='s',qid=1,task=i.DIST,
              models={'q3':{'answers':{'R':'3','V1':'2','V2':'2'}}})]
    src={1:dict(group=1,scene='s',task=i.DIST,scores={'R':.3,'route':.7})}
    with patch.object(a.official,'score',side_effect=AssertionError('should use saved score')):
        result=a.score_rows(raw,{},src)
    assert result[0]['models']['q3']['scores']=={'R':.3,'V1':.7,'V2':.7}


def test_coverage_and_reference_dependence_are_paired():
    def record(qid,score,raw,used,other):
        return dict(qid=qid,scene='s'+str(qid),geometric_coverage=True,models={
            'q3':dict(scores={'R':raw,'C3':score},covered={'C3':used},tool_score={'C3':1} if used else {}),
            'q36':dict(scores={} if other is None else {'R':other})})
    rows=[record(2,.8,.2,True,None),record(1,.5,.5,False,.7),record(3,.7,.6,True,.7)]
    v=a.comparison(rows,'q3','C3','R')
    assert v['paired_ids']==[1,2,3] and v['difference']==pytest.approx(.7/3)
    c=a.coverage(rows,'q3','C3')
    assert c['covered_n']==2 and c['n_all']==3 and c['geometry_n']==3
    assert c['baselines']['q3']=={'n':2,'score':.4}
    assert c['baselines']['q36']=={'n':1,'score':.7} and c['tool_score']==1


def test_four_task_intersection_and_prespecified_two_hypotheses():
    rows=[]
    for group in (1,2):
        for ti,task in enumerate(i.TASKS):
            for j in (0,1,2):
                k=100*group+10*ti+j
                item=dict(group=group,qid=k,scene='s'+str(group)+str(j),task=task,
                          geometric_coverage=True,models={})
                for m in (i.MODELS if task in (i.REL,i.SIZE) else ('q3',)):
                    base=[0.,.4,1.][j]
                    value=[.5,.6,.8][j]
                    scores={'R':base}
                    if task==i.REL: scores.update(A_min=value)
                    if task==i.SIZE:
                        scores['C3']=value
                        if m=='q36': scores['C2']=.5
                        if j!=1: scores['L']=.2
                    if m=='q3':
                        scores['V2']=value
                        if task!=i.SIZE or j!=1: scores['V1']=base
                    eligible=[s for s in scores if s in ('A_min','C2','C3')]
                    item['models'][m]=dict(scores=scores,covered={s:True for s in eligible},
                                           tool_score={s:.5 for s in eligible})
                rows.append(item)
    out=a.summarize(rows)
    for group in (1,2):
        assert set(out['primary'][group])=={'H1','H2'}
        for v in out['primary'][group].values():
            assert v['n']==3 and v['p_holm']>=v['p']
        assert out['secondary'][group]['d_vs_base']['n']==11
        assert out['secondary'][group]['d_vs_base']['eligible']==12
        assert out['secondary'][group]['d_vs_v1']['paired_ids']==out['secondary'][group]['d_vs_base']['paired_ids']
        assert out['secondary'][group]['c']['n']==2
    assert out['meta']['H1']['estimable'] and out['meta']['H2']['estimable']
