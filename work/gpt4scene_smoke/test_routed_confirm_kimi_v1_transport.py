import hashlib
import json
from unittest.mock import Mock,patch

import pytest
import routed_confirm_kimi_v1_transport as t


def test_real_checkpoint_transport_fake_response_and_no_repeat(tmp_path,monkeypatch):
    r=t.r
    private=tmp_path/'private'
    monkeypatch.setattr(r,'PRIVATE',private);monkeypatch.setattr(r.engine,'OUT',private)
    monkeypatch.setattr(r.engine,'BUDGET_MICROCNY',42000000)
    frame=tmp_path/'tiny.jpg';frame.write_bytes(b'fixture image')
    cell=dict(cell_id='fake',qid=3,arm='R',stage='development',phase='development',config='kimi_R',
              scene_id='fixture',images=[str(frame)]*32,image_sha256=[hashlib.sha256(frame.read_bytes()).hexdigest()]*32,
              generation=dict(r.k.GENERATE),prompt='question\n'+r.SUFFIX,reserved_cost_microcny=150000,cell_sha256='frozen')
    body={'choices':[{'message':{'content':'42'},'finish_reason':'stop'}],'model':r.k.GENERATE['model'],
          'usage':{'prompt_tokens':8500,'completion_tokens':2}}
    reply=Mock(status_code=200,text=json.dumps(body));reply.json.return_value=body
    carry={'exposure_cny':1.865984}
    with t.scoped_writer(),patch('requests.Session.post',return_value=reply) as net:
        r.configure_budget(carry)
        c=r.Client('https://example.invalid','fictional-credential',r.FrozenGuard({}),carry)
        assert c.request(cell)=='ok' and c.request(cell)=='ok'
        assert net.call_count==1 and net.call_args.kwargs['timeout']==(20,300)
        assert len(json.loads(net.call_args.kwargs['data'])['messages'][0]['content'])==33
        assert r.read(private/'budget_ledger.json')['inflight_attempts']==0
        assert r.read(private/'responses/fake.json')['answer']=='42'
        with pytest.raises(ValueError,match='Write outside'):
            r.engine.write(tmp_path/'outside.json',{})
