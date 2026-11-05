import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_v1_runtime as r


class FakeResponse:
    def __init__(self,status=200):
        self.status_code=status
        self.body=dict(model='qwen3-vl-plus',id='fake',choices=[dict(message=dict(content='A'),finish_reason='stop')],
                       usage=dict(prompt_tokens=100,completion_tokens=1,total_tokens=101)) if status==200 else {'error':{'code':'Throttling'}}
        self.text=json.dumps(self.body)
    def json(self):
        return self.body


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.private=self.root/'local_data/runtime'
        self.patchers=[patch.object(r,'OUT',self.root),patch.object(r,'PRIVATE',self.private),patch.object(r.engine,'OUT',self.private)]
        for p in self.patchers:p.start()
        self.cell=dict(cell_id='pilot_T_0_fake_1',cell_sha256='abc',stage='pilot',phase='pilot',
            config='T_0',qid=1,scene_id='fake',images=[],image_sha256=[],prompt='private question',
            generation=r.inputs.GEN,reserved_cost_microcny=1000)
    def tearDown(self):
        for p in reversed(self.patchers):p.stop()
        self.temp.cleanup()
    def client(self):
        return r.Client('https://example.invalid/chat/completions','fake-secret',r.FrozenGuard({}))

    def test_success_resume_no_double_dispatch_and_private_public_split(self):
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session:
            session.return_value.post.return_value=FakeResponse()
            self.assertEqual(client.request(self.cell),'ok')
            self.assertEqual(client.request(self.cell),'ok')
            self.assertEqual(session.return_value.post.call_count,1)
        self.assertEqual(client.budget_snapshot()['known_settled_cny'],.00011)
        r.public_export()
        response=r.read(self.root/'runtime/responses/pilot_T_0_fake_1.json')
        self.assertNotIn('prompt',response)
        self.assertNotIn('private question',(self.root/'runtime/request_index.json').read_text())
        self.assertFalse((self.root/'runtime/requests').exists())

    def test_unknown_dispatch_and_budget_block_before_http(self):
        client=self.client()
        client.admit(self.cell,1,self.private/'requests/x.json')
        with patch.object(r.engine.requests,'Session') as session:
            self.assertEqual(client.request(self.cell),'unknown_dispatch')
            session.assert_not_called()
        self.assertTrue((self.private/'attempt_starts/pilot_T_0_fake_1_1.json').exists())
        # No in-flight request is actually sent by this synthetic test.
        with tempfile.TemporaryDirectory() as path,patch.object(r.engine,'OUT',Path(path)),patch.object(r.engine,'BUDGET_MICROCNY',999):
            other=self.client()
            with patch.object(r.engine.requests,'Session') as session:
                self.assertEqual(other.request(self.cell),'budget_stopped')
                session.return_value.post.assert_not_called()

    def test_429_retries_once_then_success_and_concurrency_reduced(self):
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session,patch.object(client.stop,'wait',return_value=False):
            session.return_value.post.side_effect=[FakeResponse(429),FakeResponse()]
            self.assertEqual(client.request(self.cell),'ok')
            self.assertEqual(session.return_value.post.call_count,2)
        self.assertEqual(client.limit,2)
        self.assertEqual(len(list((self.private/'attempts').glob('*.json'))),2)

    def test_source_change_rejected_before_dispatch(self):
        path=self.root/'frozen.txt';path.write_text('original')
        guard=r.FrozenGuard({str(path):r.sha(path)})
        guard.verify();path.write_text('modified')
        with self.assertRaises(ValueError):guard.verify()

    def test_all_ten_conditions_fake_pilot_no_reference_fields(self):
        from PIL import Image
        paths=[]
        for j in range(33):
            p=self.root/f'{j}.jpg';Image.new('RGB',(8,8)).save(p);paths.append(str(p))
        # factors identifies BEV by its name.
        bev=self.root/'scene_3D_with_text.jpg';Path(paths[0]).rename(bev);paths[0]=str(bev)
        entry=dict(P=paths,unmarked={p:p for p in paths[1:]})
        row=dict(id=2,scene_name='fake',question='Which?',options=['A. table','B. chair'],question_type='obj_appearance_order')
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session:
            session.return_value.post.return_value=FakeResponse()
            for c in r.inputs.CONDITIONS:
                cell=r.inputs.make_cell(row,'pilot',c,entry,{p:r.sha(p) for p in paths})
                self.assertEqual(client.request(cell),'ok')
                payload=json.loads(session.return_value.post.call_args.kwargs['data'])
                self.assertNotIn('ground_truth',json.dumps(payload))
                self.assertEqual(payload['messages'][0]['content'][-1]['text'],r.inputs.prompt(row))
        self.assertEqual(len(list((self.private/'responses').glob('*.json'))),10)


if __name__=='__main__':
    unittest.main()
