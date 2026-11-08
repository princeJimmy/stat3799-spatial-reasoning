import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_v3_select_model as s


class SelectionTests(unittest.TestCase):
    def test_priority_and_dated_versions(self):
        self.assertEqual(s.CANDIDATES,('qwen2.5-vl-72b-instruct','qwen-vl-max-latest',
                                    'qwen3-vl-235b-a22b-instruct','qwen3-vl-flash'))
        self.assertEqual(s.resolve_model('qwen-vl-max-latest',[
            'qwen-vl-max-2025-04-08','qwen-vl-max-2025-08-13','qwen-vl-max-2026-99-99']),
            'qwen-vl-max-2025-08-13')
        self.assertEqual(s.resolve_model('qwen3-vl-flash',[]),'qwen3-vl-flash')
        self.assertNotIn('enable_thinking',s.generation('qwen2.5-vl-72b-instruct','qwen2.5-vl-72b-instruct'))
        self.assertFalse(s.generation('qwen3-vl-flash','qwen3-vl-flash')['enable_thinking'])

    def cell(self, path):
        value=dict(cell_id='model_selection_01_example_4890',stage='model_selection',phase='model_selection',
                   candidate=s.CANDIDATES[0],priority=1,config='M_N_32',qid=4890,scene_id='scene0144_00',
                   prompt='Original pilot prompt',question_type='object_counting',options=[],
                   images=[str(path)]*32,image_sha256=[s.sha(path)]*32,
                   generation=s.generation(s.CANDIDATES[0],s.CANDIDATES[0]),reserved_cost_microcny=1_000_000)
        value['cell_sha256']=s.engine.canonical_sha(value)
        return value

    def test_one_call_even_on_retryable_or_transport_failure(self):
        for failure in ('http403','http429','timeout','ok'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as td:
                root=Path(td);path=root/'image.jpg';path.write_bytes(b'image')
                cell=self.cell(path);sent=[]
                class Response:
                    status_code=200 if failure=='ok' else int(failure[-3:]) if failure.startswith('http') else 500
                    body=({'model':s.CANDIDATES[0],'choices':[{'message':{'content':'2'},'finish_reason':'stop'}],
                           'usage':{'prompt_tokens':500,'completion_tokens':1}} if failure=='ok' else
                          {'error':{'code':'access_denied','message':'Access denied'}})
                    text=json.dumps(body)
                    def json(self):return self.body
                class Session:
                    def post(self,endpoint,**kw):
                        sent.append(json.loads(kw['data']))
                        if failure=='timeout':raise s.engine.requests.ReadTimeout('fake timeout')
                        return Response()
                    def close(self):pass
                with patch.object(s.engine,'OUT',root/'runtime'),patch.object(s.engine.requests,'Session',Session),\
                     patch.object(s.engine,'BUDGET_MICROCNY',28_000_000):
                    guard=s.prior.old_runtime.FrozenGuard({})
                    client=s.OneRequestClient('https://example.invalid','fake-key',guard)
                    expected='ok' if failure=='ok' else 'transport_failure'
                    self.assertEqual(client.request(cell),expected)
                    client2=s.OneRequestClient('https://example.invalid','fake-key',guard)
                    self.assertEqual(client2.request(cell),expected)
                    self.assertEqual(len(sent),1)
                    content=sent[0]['messages'][0]['content']
                    self.assertEqual(sum(p['type']=='image_url' for p in content),32)
                    self.assertEqual(content[-1]['text'],cell['prompt'])
                    attempt=s.read(s.engine.attempt_paths(cell['cell_id'],1)[1])
                    self.assertFalse(attempt['retry_allowed'])
                    self.assertEqual(s.outcome(cell,attempt)['passed'],failure=='ok')

    def test_parser_gate_does_not_score_answers(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'image';p.write_bytes(b'x');cell=self.cell(p)
            value=dict(status='ok',http_status=200,answer='7',finish_reason='stop',response_json={})
            with patch.object(s.scoring,'score',side_effect=AssertionError('Reference scoring forbidden')):
                self.assertTrue(s.outcome(cell,value)['passed'])
                self.assertFalse(s.outcome(cell,dict(value,finish_reason='length'))['passed'])
                self.assertFalse(s.outcome(cell,dict(value,answer='unknown'))['passed'])
                self.assertFalse(s.outcome(cell,dict(value,http_status=400))['passed'])
                cell['question_type']='object_rel_distance';cell['options']=['A. sofa','B. chair']
                self.assertTrue(s.outcome(cell,dict(value,answer='A'))['passed'])
                self.assertFalse(s.outcome(cell,dict(value,answer='D'))['passed'])

    def test_unknown_dispatch_never_resent(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);path=root/'image';path.write_bytes(b'x');cell=self.cell(path)
            with patch.object(s.engine,'OUT',root/'runtime'):
                started,_=s.engine.attempt_paths(cell['cell_id'],1)
                s.engine.write(started,dict(cell_sha256=cell['cell_sha256'],reserved_cost_microcny=1_000_000))
                client=s.OneRequestClient('https://example.invalid','fake-key',s.prior.old_runtime.FrozenGuard({}))
                with patch.object(s.engine.requests,'Session',side_effect=AssertionError('No redispatch')):
                    with self.assertRaises(RuntimeError):client.request(cell)


if __name__=='__main__':unittest.main()
