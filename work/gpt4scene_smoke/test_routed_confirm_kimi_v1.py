import hashlib
import json
from unittest.mock import MagicMock

import pytest

import routed_confirm_kimi_v1 as probe


TASK='object_rel_distance'
OPTIONS=['A. table','B. chair']


def reply(**message):
    return {'choices':[{'message':dict(content='A',**message),'finish_reason':'stop'}],
            'usage':{'prompt_tokens':6500,'completion_tokens':2}}


def test_four_checks_and_observability():
    success=probe.checks(200,reply(),TASK,OPTIONS)
    assert [row['status'] for row in success.values()]==['pass']*4
    assert success['a']['provider_image_count'] is None and success['b']['parsed_final_answer']=='A'
    error={'error':{'code':'invalid_parameter','message':'temperature is not supported'}}
    fail=probe.checks(400,error,TASK,OPTIONS)
    assert [row['status'] for row in fail.values()]==['fail','unverified','unverified','fail']
    assert probe.checks(None,{},TASK,OPTIONS)['d']['status']=='unverified'
    body=reply(reasoning_content='synthetic example')
    body['usage']['image_count']=20
    body['parameters']={'top_p':.95}
    body['choices'][0]['finish_reason']='length'
    assert [c['status'] for c in probe.checks(200,body,TASK,OPTIONS).values()]==['fail']*4


def test_wire_freezes_all_images_and_original_text(tmp_path,monkeypatch):
    monkeypatch.setattr(probe,'ROOT',tmp_path)
    info=[]
    for i in range(32):
        name=f'{i}.jpg'; data=bytes([i]); (tmp_path/name).write_bytes(data)
        info.append(dict(path=name,sha256=hashlib.sha256(data).hexdigest()))
    b=json.loads(probe.wire('unchanged text',info))
    content=b['messages'][0]['content']
    assert len(content)==33 and content[-1]==dict(type='text',text='unchanged text')
    assert {k:v for k,v in b.items() if k!='messages'}==probe.GENERATE
    assert len({r['image_url']['url'] for r in content[:-1]})==32
    with pytest.raises(ValueError,match='Wrong image count'):
        probe.wire('unchanged text',info[:-1])
    (tmp_path/'0.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError,match='Image bytes'):
        probe.wire('unchanged text',info)


def test_once_on_http_failure_and_unknown_completion(tmp_path,monkeypatch):
    monkeypatch.setattr(probe,'OUT',tmp_path)
    client=MagicMock()
    client.__enter__.return_value=client
    mock=client.post.return_value
    mock.status_code=400
    mock.text='error with synthetic-secret'
    mock.json.return_value={'error':{'message':'synthetic-secret'}}
    monkeypatch.setattr(probe.requests,'Session',lambda:client)
    args=({'id':1},b'body','https://example.invalid','synthetic-secret')
    first=probe.dispatch(*args)
    assert probe.dispatch(*args)==first and client.post.call_count==1
    assert client.post.call_args.kwargs['timeout']==(20,180)
    assert not client.post.call_args.kwargs['allow_redirects']
    assert 'synthetic-secret' not in (tmp_path/'attempt.json').read_text()
    interrupted=tmp_path/'separate_interrupted_run'
    monkeypatch.setattr(probe,'OUT',interrupted)
    probe.put(interrupted/'attempt_start.json',{'status':'dispatched','reserve_cny':1})
    with pytest.raises(ValueError,match='unknown completion'):
        probe.dispatch(*args)
    assert client.post.call_count==1


def test_usage_and_unknown_reserve():
    assert probe.money(None) is None and probe.money({}) is None
    assert probe.money(dict(prompt_tokens=1000,completion_tokens=10))==pytest.approx(.00421)
    assert probe.money(dict(prompt_tokens=1000,completion_tokens=10,prompt_tokens_details={'cached_tokens':100}))==pytest.approx(.00389)
    assert probe.ledger(0,1,False)['exposure_cny']==1
