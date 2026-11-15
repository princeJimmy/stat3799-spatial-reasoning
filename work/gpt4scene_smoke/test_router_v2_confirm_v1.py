"""No network, references, or empirical scores are needed for the interface tests."""
import math
import pytest
import router_v2_confirm_v1_inputs as i
import router_v2_confirm_v1_runtime as runtime


def question(qid=1):
    return dict(id=qid,question_type=i.REL,scene_name='scan_01',dataset='scannet',
                question='Measuring from the closest point of each object, which of these objects (lamp, desk) is the closest to the chair?',
                options=['A. desk','B. lamp'])


def test_original_uniform_payload_and_two_model_order():
    paths=[f'frame_{j}' for j in range(32)]
    manifest=dict(images={p:'sha-'+p for p in paths},scenes={'scan_01':{'R_U32':paths}})
    cells=i.make_plan([question(1),question(2)],'test',manifest)
    assert [(c['qid'],c['model_key']) for c in cells]==[(1,'q3'),(1,'q36'),(2,'q3'),(2,'q36')]
    assert all(c['images']==paths and c['prompt']==i.vsi.prompt(question()) for c in cells)
    assert all(c['generation']==i.MODELS[c['model_key']] for c in cells)
    assert cells[0]['reserved_cost_microcny']<cells[1]['reserved_cost_microcny']
    with pytest.raises(ValueError):
        i.make_plan([dict(question(),ground_truth='FORBIDDEN')],'test',manifest)


def test_pilot_gate_and_conservative_missing_usage():
    qs={n:question(n) for n in range(5)}
    rows=[(dict(qid=n,config=m+'_R',model_key=m,cell_id=f'{m}_{n}',reserved_cost_microcny=18000),
           dict(answer='B.',status='ok',usage={'prompt_tokens':4000,'completion_tokens':3},finish_reason='stop'))
          for n in qs for m in i.MODELS]
    counts={'q3':58,'q36':58}
    passed=runtime.assess(rows,qs,counts,.1)
    assert passed['passed'] and math.isclose(passed['projected_total_cny'],.1+58*(4030+8036)/1e6)
    c,r=rows[0]
    bad=runtime.assess([(c,dict(r,answer='lamp',usage=None)),*rows[1:]],qs,counts,.12)
    assert not bad['passed'] and bad['failure_rate']==.1
    assert bad['models']['q3']['projected_formal_cny']>passed['models']['q3']['projected_formal_cny']
    assert not runtime.assess(rows,qs,counts,5.01)['passed']


def test_geometric_candidate_and_category_fallback():
    objs=[dict(id=j,center=[x,0,0],size=[.25,.25,.25],label=cat)
          for j,(cat,x) in enumerate([('chair',0),('lamp',1),('desk',4)])]
    assert i.evidence(question(),objs)['answer']=='B'
    assert i.evidence(question(),objs[:-1])['answer'] is None
    sizeq=dict(question(),question_type=i.SIZE,
               question='What is the length of the longest dimension (length, width, or height) of the lamp, measured in centimeters?',options=None)
    out=i.ext.size_methods('50',i.evidence(sizeq,objs)['components'])
    assert out['C2']['covered'] and out['C2']['tool_candidate']==25
    assert float(out['C3']['answer'])==pytest.approx(math.sqrt(50*25))
