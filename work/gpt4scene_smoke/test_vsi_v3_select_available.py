from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json
import vsi_v3_select_available as s


class AvailableTests(unittest.TestCase):
    def cell(self):
        return dict(cell_id='testprobe',candidate=s.CANDIDATES[0],priority=1,images=['x']*32,
                    prompt='Question',question_type='object_abs_distance',options=[],
                    image_expectation={'expected_image_tokens':6208},generation=s.generation(s.CANDIDATES[0]))

    def attempt(self):
        u=dict(prompt_tokens=6281,completion_tokens=2,prompt_tokens_details=dict(image_tokens=6208))
        return dict(status='ok',http_status=200,answer='2',finish_reason='stop',usage=u,
                    response_json=dict(model=s.CANDIDATES[0],usage=u,choices=[dict(message=dict(content='2',reasoning_content=''),finish_reason='stop')]))

    def test_four_gates_and_no_scoring(self):
        c=self.cell();a=self.attempt()
        with patch.object(s.scoring,'score',side_effect=AssertionError('No scoring')):
            self.assertTrue(s.outcome(c,a)['passed'])
            for change in (dict(http_status=403),dict(answer='Unknown'),dict(finish_reason='length')):
                self.assertFalse(s.outcome(c,dict(a,**change))['passed'])
        a=self.attempt();a['usage']['prompt_tokens']=73
        self.assertFalse(s.outcome(c,a)['checks']['a']['passed'])
        a=self.attempt();a['usage']['prompt_tokens_details']['image_tokens']=6014
        self.assertFalse(s.outcome(c,a)['checks']['a']['passed'])
        a=self.attempt();a['response_json']['choices'][0]['message']['reasoning_content']='reason'
        self.assertFalse(s.outcome(c,a)['checks']['c']['passed'])
        a=self.attempt();a['response_json']['usage']['completion_tokens_details']={'reasoning_tokens':1}
        self.assertFalse(s.outcome(c,a)['checks']['c']['passed'])
        c=self.cell();c['generation']['temperature']=.6
        self.assertFalse(s.outcome(c,self.attempt())['checks']['d']['passed'])

    def test_prices_and_all_thinking_disabled(self):
        self.assertEqual(s.known_cost(s.CANDIDATES[0],{'prompt_tokens':6281,'completion_tokens':2}),12586)
        self.assertEqual(s.settlement(dict(requested_model=s.CANDIDATES[0],usage=None,status='transport_failure'),1_000_000),(0,1_000_000))
        for model in s.CANDIDATES:self.assertFalse(s.generation(model)['enable_thinking'])
        self.assertEqual(s.CANDIDATES,('qwen3.6-plus-2026-04-02','kimi-k2.5','qwen3.5-plus-2026-04-20','qwen3.5-397b-a17b'))

    def test_one_request_and_verified_accounting(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);image=root/'f.jpg';image.write_bytes(b'fake')
            c=self.cell();c.update(images=[str(image)]*32,image_sha256=[s.sha(image)]*32,
                                  stage='selection_round2',phase='selection_round2',config='M_N_32',
                                  qid=4890,scene_id='scene0144_00',reserved_cost_microcny=1_000_000)
            c['cell_sha256']=s.engine.canonical_sha(c);sent=[]
            body=self.attempt()['response_json']
            class Response:
                status_code=200;text=json.dumps(body)
                def json(self):return body
            class Session:
                def post(self,*args,**kwargs):sent.append(json.loads(kwargs['data']));return Response()
                def close(self):pass
            with patch.object(s.engine,'OUT',root/'runtime'),patch.object(s.engine,'BUDGET_MICROCNY',24_000_000),patch.object(s.engine.requests,'Session',Session):
                client=s.Client('https://example.invalid','fake-key',s.prior.old_runtime.FrozenGuard({}))
                self.assertEqual(client.request(c),'ok');self.assertEqual(client.request(c),'ok')
                self.assertEqual(len(sent),1);self.assertEqual(len(sent[0]['messages'][0]['content']),33)
                self.assertEqual(client.budget_snapshot()['known_settled_cny'],.012586)
                self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'],0)


if __name__=='__main__':unittest.main()
