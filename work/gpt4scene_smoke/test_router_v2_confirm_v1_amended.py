"""Registration, one-dispatch recovery and formal transport checks with fake responses only."""
import base64
import hashlib
import json
from unittest.mock import patch

import pytest

import router_v2_confirm_v1_amended as a
import router_v2_confirm_v1_inputs as i


def samples(lost=1, invalid=(), truncated=()):
    return [(dict(cell_id=str(n),question_type=i.REL),
             dict(status='transport_failure' if n<lost else 'ok',
                  answer='bad' if n in invalid else 'B',
                  finish_reason='length' if n in truncated else 'stop'),
             ['A. chair','B. bed']) for n in range(10)]


def test_amended_denominators_and_union():
    v=a.amended_gate(samples(),1.42)
    assert v['received']==9 and v['parse_failure_rate']==0 and v['passed']
    assert a.amended_gate(samples(2),5)['passed']
    assert not a.amended_gate(samples(3),1)['passed']
    x=a.amended_gate(samples(1,(2,),(2,)),1)
    assert not x['passed'] and x['invalid_cells']==['2'] and x['parse_failure_rate']==1/9
    assert not a.amended_gate(samples(0,(),(3,)),1)['passed']
    assert not a.amended_gate(samples(),5.01)['passed']
    assert not a.amended_gate(samples(10),1)['passed']


def make_cell(tmp_path, cell_id):
    img=tmp_path/'sample.jpg';img.write_bytes(b'fixture')
    q=dict(id=3034,scene_name='fake_00',question_type=i.REL,
           question='Which item is closest?',options=['A. bed','B. chair'],dataset='scannet')
    meta=dict(scenes={'fake_00':{'R_U32':[str(img)]*32}},images={str(img):i.sha(img)})
    cell=i.uniform.make_cell(q,'pilot' if cell_id==a.SUPPLEMENT else 'test','q3','R',meta,{})
    cell['cell_id']=cell_id
    cell.pop('cell_sha256');cell['cell_sha256']=i.canonical_sha(cell)
    content=[dict(type='image_url',image_url=dict(url='data:image/jpeg;base64,'+base64.b64encode(img.read_bytes()).decode()))]*32
    content.append(dict(type='text',text=cell['prompt']))
    payload=dict(cell['generation'],messages=[dict(role='user',content=content)])
    return cell,hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()


@pytest.mark.parametrize('supplemental,num',[(True,1),(False,4)])
def test_transport_timeout_and_exact_attempt_limits(tmp_path,monkeypatch,supplemental,num):
    private=tmp_path/'runtime'
    for module,name in ((a.engine,'OUT'),(a.base,'PRIVATE'),(a.original.transport,'PRIVATE'),(a,'PRIVATE')):
        monkeypatch.setattr(module,name,private)
    c,h=make_cell(tmp_path,a.SUPPLEMENT if supplemental else 'test_q3_R_fake_00_3034')
    calls=[]
    class Session:
        def post(self,url,**kw):
            calls.append((hashlib.sha256(kw['data']).hexdigest(),kw['timeout']))
            raise a.engine.requests.ReadTimeout('mock read timeout')
        def close(self): pass
    monkeypatch.setattr(a.engine.requests,'Session',Session)
    cl=a.Client('https://example.invalid','dummy',a.base.FrozenGuard({}),h)
    assert cl.limit==2
    if supplemental:
        monkeypatch.setattr(a,'client_for',lambda *_:cl)
        monkeypatch.setattr(a,'supplemental_cell',lambda:c)
        monkeypatch.setattr(a,'archive_public',lambda:None)
        monkeypatch.setattr(a,'AM',tmp_path/'amend')
        doc=dict(supplemental_cell_sha256=c['cell_sha256'],supplemental_body_sha256=h)
        a.supplemental(doc);a.supplemental(doc)
    else:
        with patch.object(cl.stop,'wait',return_value=False):
            assert cl.request(c)=='transport_failure'
            assert cl.request(c)=='transport_failure'
    assert calls==[(h,(20,180))]*num
    assert len(list((private/'attempts').glob('*.json')))==num
    assert cl.budget_snapshot()['uncertain_reserve_cny']==num*c['reserved_cost_microcny']/1e6
