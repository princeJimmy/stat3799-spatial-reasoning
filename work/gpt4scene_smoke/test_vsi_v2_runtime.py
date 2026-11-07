import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import vsi_v1_inputs as v1
import vsi_v2_inputs as i
import vsi_v2_runtime as r


class FakeResponse:
    def __init__(self,status=200):
        self.status_code=status
        self.body=dict(model='qwen3-vl-plus',id='fake',choices=[dict(message=dict(content='A'),finish_reason='stop')],
            usage=dict(prompt_tokens=100,completion_tokens=1,total_tokens=101)) if status==200 else {'error':{'code':'Throttling'}}
        self.text=json.dumps(self.body)
    def json(self):return self.body


class RuntimeChecks(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        self.local=self.root/'local_data';self.private=self.local/'runtime'
        self.patchers=[patch.object(r,'OUT',self.root),patch.object(r,'LOCAL',self.local),patch.object(r,'PRIVATE',self.private),
            patch.object(r.base,'OUT',self.root),patch.object(r.base,'LOCAL',self.local),patch.object(r.base,'PRIVATE',self.private),
            patch.object(r.engine,'OUT',self.private),patch.object(i,'OUT',self.root),patch.object(i,'LOCAL',self.local)]
        for item in self.patchers:item.start()
        self.cell=dict(cell_id='pilot_T_0_fake_1',cell_sha256='abc',stage='pilot',phase='pilot',config='T_0',qid=1,scene_id='fake',
            images=[],image_sha256=[],prompt='private question',generation=i.GEN,reserved_cost_microcny=1000)
    def tearDown(self):
        for item in reversed(self.patchers):item.stop()
        self.temporary.cleanup()
    def client(self):return r.Client('https://example.invalid/chat/completions','fake-secret',r.FrozenGuard({}))

    def test_reuses_exact_prompt_gen_and_isolated_budget(self):
        self.assertIs(i.prompt,v1.prompt);self.assertIs(i.GEN,v1.GEN)
        self.assertEqual(r.engine.BUDGET_MICROCNY,25_000_000)
        self.assertEqual(self.client().budget_snapshot()['budget_cny'],25)
        self.assertEqual(r.engine.OUT,self.private)

    def test_success_no_double_dispatch_and_public_export_omits_prompt(self):
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session:
            session.return_value.post.return_value=FakeResponse()
            self.assertEqual(client.request(self.cell),'ok');self.assertEqual(client.request(self.cell),'ok')
            self.assertEqual(session.return_value.post.call_count,1)
        self.assertEqual(client.budget_snapshot()['known_settled_cny'],.00011)
        r.public_export()
        self.assertNotIn('prompt',r.read(self.root/'runtime/responses/pilot_T_0_fake_1.json'))
        self.assertNotIn('private question',(self.root/'runtime/request_index.json').read_text())

    def test_unknown_dispatch_refuses_rebilling(self):
        client=self.client();client.admit(self.cell,1,self.private/'requests/a.json')
        with patch.object(r.engine.requests,'Session') as session:
            self.assertEqual(client.request(self.cell),'unknown_dispatch');session.assert_not_called()
        self.assertEqual(len(list((self.private/'attempt_starts').glob('*.json'))),1)

    def test_budget_stops_before_dispatch(self):
        client=self.client()
        with patch.object(r.engine,'BUDGET_MICROCNY',999),patch.object(r.engine.requests,'Session') as session:
            self.assertEqual(client.request(self.cell),'budget_stopped');session.return_value.post.assert_not_called()
        self.assertEqual(r.read(self.private/'budget_stop.json')['budget_cny'],25)

    def test_429_lowers_concurrency_retry_and_keeps_both_attempts(self):
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session,patch.object(client.stop,'wait',return_value=False):
            session.return_value.post.side_effect=[FakeResponse(429),FakeResponse()]
            self.assertEqual(client.request(self.cell),'ok')
        self.assertEqual(client.limit,2);self.assertEqual(len(list((self.private/'attempts').glob('*.json'))),2)

    def test_failures_terminal_at_four_attempts_and_not_retried_later(self):
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session,patch.object(client.stop,'wait',return_value=False):
            session.return_value.post.side_effect=r.engine.requests.ReadTimeout('synthetic')
            self.assertEqual(client.request(self.cell),'transport_failure')
            self.assertEqual(client.request(self.cell),'transport_failure')
            self.assertEqual(session.return_value.post.call_count,4)
        self.assertEqual(client.budget_snapshot()['completed_uncertain_reserve_cny'],.004)

    def test_hash_guard_rejects_change_before_http(self):
        path=self.root/'source.txt';path.write_text('frozen')
        guard=r.FrozenGuard({str(path):i.sha(path)});guard.verify();path.write_text('changed')
        with self.assertRaises(ValueError):guard.verify()

    def test_full_fake_pilot_five_conditions_prompt_counts_and_gate(self):
        paths=[]
        for index in range(33):
            path=self.root/('scene_3D_with_text.jpg' if not index else f'{index}.jpg')
            Image.new('RGB',(8,8)).save(path);paths.append(str(path))
        entry=dict(P=paths,unmarked={path:path for path in paths[1:]},R_G32=paths[1:],R_U32=paths[1:])
        rows=[dict(id=n,scene_name='fake',question='Which?',options=['A. chair','B. desk'],question_type='obj_appearance_order') for n in range(10)]
        cells=[i.make_cell(row,'pilot',c,entry,{p:i.sha(p) for p in paths}) for row in rows for c in i.CONDITIONS]
        client=self.client()
        with patch.object(r.engine.requests,'Session') as session:
            session.return_value.post.return_value=FakeResponse()
            for index,cell in enumerate(cells):
                self.assertEqual(len(cell['images']),i.EXPECTED_IMAGES[index%5])
                self.assertEqual(client.request(cell),'ok')
                payload=json.loads(session.return_value.post.call_args.kwargs['data'])
                self.assertNotIn('ground_truth',json.dumps(payload))
                self.assertEqual(payload['messages'][0]['content'][-1]['text'],v1.prompt(rows[index//5]))
            self.assertEqual(session.return_value.post.call_count,50)
        i.save(self.local/'questions.json',dict(pilot=rows));i.save(self.root/'selection.json',dict(splits=dict(test=[{}]*570)))
        with patch.object(i,'load_plan',return_value=dict(cells=cells)):
            gate=r.pilot_gate()
        self.assertTrue(gate['passed']);self.assertEqual(gate['total'],50);self.assertEqual(gate['invalid'],0)

    def test_reference_field_is_rejected(self):
        with self.assertRaises(ValueError):i.make_cell(dict(ground_truth='hidden'),'pilot','T_0',{}, {})


if __name__=='__main__':unittest.main()
