"""Synthetic/local-only tests. No dataset reference reads and no real requests."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch,MagicMock

import vsi_reason_pilot_v1_inputs as i
import vsi_reason_pilot_v1_runtime as r
import vsi_reason_pilot_v1_analysis as a


def cell(condition='TH',qid=1):
    c=dict(cell_id=f'dev_{condition}_s_{qid}',cell_sha256=f'hash_{condition}_{qid}',qid=qid,scene_id='s',
           stage='dev',phase='dev',config=condition,question_type=i.TASKS[0],prompt='Answer directly.',
           images=[],image_sha256=[],reserved_cost_microcny=1_100_000,
           generation=dict(i.GEN,enable_thinking=condition in ('TH','THL'),max_tokens=4096 if condition in ('TH','THL') else 256))
    if condition in ('TH','THL'):c['generation'].update(stream=True,stream_options={'include_usage':True})
    return c


class InputTests(unittest.TestCase):
    def test_pilot_selection_deterministic_balanced_not_extra_questions(self):
        q=[dict(id=1000*t+n,question_type=task) for t,task in enumerate(i.TASKS) for n in range(i.COUNTS[task])]
        p,left=i.choose_pilot(q)
        self.assertEqual((p,left),i.choose_pilot(list(reversed(q))))
        self.assertEqual(len(p),20);self.assertEqual(len(left),245);self.assertFalse(set(p)&set(left))
        self.assertEqual(len(set(p+left)),265)
        task_by_id={x['id']:x['question_type'] for x in q}
        self.assertEqual([task_by_id[x] for x in p],list(i.TASKS)*5)

    def test_uniform_includes_ends_and_rounded_sequence(self):
        import numpy as np
        self.assertEqual(i.uniform_indices(101),np.rint(np.linspace(0,100,64)).astype(int).tolist())
        self.assertEqual(i.uniform_indices(64),list(range(64)))

    def test_cells_reuse_exact_prompt_images_and_no_new_detail(self):
        q=dict(id=1,scene_name='s',question_type=i.TASKS[0])
        rg=dict(cell_id='rg',prompt='Original question.',images=[f'g{x}' for x in range(32)])
        rl=dict(cell_id='rl',prompt='List\n\nOriginal question.',images=rg['images'])
        ru=dict(images=[f'u{x}' for x in range(32)])
        manifest=dict(scenes={'s':{'U64':[f'v{x}' for x in range(64)]}},images={p:'sha' for p in rg['images']+ru['images']+[f'v{x}' for x in range(64)]})
        cells=[i.make_cell(q,c,(rg,rl,ru),manifest) for c in i.CONDITIONS]
        self.assertEqual([len(c['images']) for c in cells],[32,32,32,64])
        self.assertEqual([c['prompt'] for c in cells],[rg['prompt'],rl['prompt'],rg['prompt'],rg['prompt']])
        self.assertEqual([c['generation']['max_tokens'] for c in cells],[4096,4096,256,256])
        self.assertEqual([c['generation']['enable_thinking'] for c in cells],[True,True,False,False])
        self.assertTrue(all('thinking_budget' not in c['generation'] for c in cells))
        self.assertEqual(cells[0]['reserved_cost_microcny'],cells[0]['input_upper']*2+(81920+4096)*12)

    def test_payload_ends_with_original_text(self):
        c=cell('U32')
        payload=r.payload_for(c)
        self.assertEqual(payload['messages'],[{'role':'user','content':[{'type':'text','text':c['prompt']}]}])
        self.assertNotIn('stream',payload)

    def test_reference_fields_rejected(self):
        with self.assertRaises(ValueError):i.lists.reject_references({'x':[{'ground_truth':'2'}]})


class StreamTests(unittest.TestCase):
    def feed(self,collector,delta=None,finish=None,usage=None):
        collector.feed('data: '+json.dumps(dict(model=i.MODEL,id='test',choices=[dict(index=0,delta=delta or {},finish_reason=finish)] if usage is None else [],usage=usage)))

    def test_reasoning_and_final_answer_separated(self):
        c=r.SSECollector()
        self.feed(c,{'reasoning_content':'Maybe 999. '});self.feed(c,{'reasoning_content':'Think.'})
        self.feed(c,{'content':'2'});self.feed(c,{'content':' meters'},'stop')
        self.feed(c,usage={'prompt_tokens':10,'completion_tokens':20,'completion_tokens_details':{'reasoning_tokens':17,'text_tokens':20}})
        c.feed('data: [DONE]');result=c.fields()
        self.assertEqual(result['answer'],'2 meters');self.assertEqual(result['reasoning_content'],'Maybe 999. Think.')
        self.assertEqual(r.scoring.parsed_answer(result['answer'],i.TASKS[0]),2)
        self.assertTrue(result['stream_done']);self.assertEqual(result['finish_reason'],'stop')

    def test_reasoning_alone_is_not_an_answer(self):
        c=r.SSECollector();self.feed(c,{'reasoning_content':'3 meters'},'length');c.feed('data: [DONE]')
        self.assertEqual(c.fields()['answer'],'')
        self.assertIsNone(r.scoring.parsed_answer(c.fields()['answer'],i.TASKS[0]))

    def test_partial_stream_not_complete(self):
        c=r.SSECollector();self.feed(c,{'content':'2'})
        self.assertFalse(c.done);self.assertIsNone(c.finish)
        self.assertEqual(c.fields()['answer'],'2')

    def test_unknown_split_not_inferred_from_characters(self):
        x=r.output_tokens({'completion_tokens':10},True,'a long chain')
        self.assertIsNone(x['reasoning_tokens']);self.assertIsNone(x['answer_tokens'])
        self.assertEqual(x['output_tokens'],10)

    def test_output_token_details_are_subset_not_added(self):
        u={'prompt_tokens':100,'completion_tokens':1000,'completion_tokens_details':{'text_tokens':1000,'reasoning_tokens':990}}
        x=r.output_tokens(u,True,'reasoning')
        self.assertEqual(x['answer_tokens'],10);self.assertEqual(x['reasoning_tokens'],990)
        self.assertEqual(r.known_cost(u),12200)
        self.assertEqual(r.output_tokens(u,False,'')['reasoning_tokens'],990)

    def test_non_thinking_absent_reasoning_is_zero(self):
        self.assertEqual(r.output_tokens({'completion_tokens':8},False,'')['answer_tokens'],8)
        self.assertEqual(r.output_tokens({'completion_tokens':8},False,'')['reasoning_tokens'],0)


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)
        self.patches=[patch.object(r.engine,'OUT',self.path),patch.object(r,'PRIVATE',self.path)]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    def test_settlement_missing_usage_retains_full_bound(self):
        self.assertEqual(r.engine.settlement({'status':'transport_failure','usage':None},1000000),(0,1000000))
        u=dict(prompt_tokens=100,completion_tokens=10)
        self.assertEqual(r.engine.settlement({'status':'ok','usage':u},1000000),(320,0))
        self.assertEqual(r.engine.settlement({'status':'transport_failure','usage':u},1000000),(320,999680))

    def test_budget_admission_settlement_and_restart(self):
        c=cell();client=r.engine.Client('https://example.invalid','secret')
        rec=client.admit(c,1,self.path/'req.json');rec.update(status='ok',usage={'prompt_tokens':100,'completion_tokens':10})
        client.settle(c,1,rec)
        self.assertEqual(client.budget_snapshot()['budget_exposure_cny'],.00032)
        recovered=r.engine.Client('https://example.invalid','secret')
        self.assertEqual(recovered.reserved,320)

    def test_unknown_start_blocks_and_is_not_reissued(self):
        c=cell();client=r.engine.Client('https://example.invalid','secret');client.admit(c,1,self.path/'req.json')
        self.assertEqual(r.engine.state(c),'unknown_dispatch')
        new=r.Client('https://example.invalid','secret',MagicMock())
        with patch.object(requests_stub(),'post',side_effect=AssertionError('No request')):
            self.assertEqual(new.request(c),'unknown_dispatch')
        self.assertEqual(new.budget_snapshot()['uncertain_reserve_cny'],1.1)

    def test_budget_refuses_before_new_start(self):
        c=cell();client=r.engine.Client('https://example.invalid','secret')
        with patch.object(r.engine,'BUDGET_MICROCNY',100):
            self.assertIsNone(client.admit(c,1,self.path/'req.json'))
        self.assertFalse((self.path/'attempt_starts').exists())

    def test_completed_cell_not_reissued(self):
        c=cell();r.write(self.path/'responses'/f'{c["cell_id"]}.json',dict(c,status='ok'))
        client=r.Client('https://example.invalid','secret',MagicMock())
        self.assertEqual(client.request(c),'ok')

    def test_redacts_key_preserves_other_text(self):
        self.assertEqual(r.engine.redact_secret({'x':'before SECRET after'},'SECRET'),{'x':'before [REDACTED] after'})

    def test_fake_stream_complete_and_checkpoint_prevents_duplicate(self):
        c=cell();client=r.Client('https://example.invalid','SECRET',MagicMock())
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200
        messages=[{'choices':[{'index':0,'delta':{'reasoning_content':'Possibly 9. '},'finish_reason':None}]},
                  {'choices':[{'index':0,'delta':{'content':'2'},'finish_reason':'stop'}]},
                  {'choices':[],'usage':{'prompt_tokens':100,'completion_tokens':20,'completion_tokens_details':{'reasoning_tokens':19,'text_tokens':20}}}]
        response.iter_lines.return_value=[('data: '+json.dumps(dict(x,model=i.MODEL,id='fake'))).encode() for x in messages]+[b'data: [DONE]']
        session=MagicMock();session.post.return_value=response
        with patch.object(r.requests,'Session',return_value=session):
            self.assertEqual(client.request(c),'ok');self.assertEqual(client.request(c),'ok')
        self.assertEqual(session.post.call_count,1)
        saved=r.read(self.path/'responses'/f'{c["cell_id"]}.json')
        self.assertEqual(saved['answer'],'2');self.assertEqual(saved['reasoning_content'],'Possibly 9. ')
        self.assertEqual(saved['token_breakdown']['answer_tokens'],1)
        self.assertEqual(client.budget_snapshot()['known_settled_cny'],.00044)
        self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'],0)

    def test_timeout_then_success_retains_first_reserve(self):
        c=cell('U32');client=r.Client('https://example.invalid','SECRET',MagicMock())
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200
        response.text=json.dumps(dict(model=i.MODEL,id='fake',choices=[dict(message=dict(content='2'),finish_reason='stop')],usage=dict(prompt_tokens=100,completion_tokens=1)))
        session=MagicMock();session.post.side_effect=[r.requests.ReadTimeout('test only'),response]
        with patch.object(r.requests,'Session',return_value=session),patch.object(client.stop,'wait',return_value=False):
            self.assertEqual(client.request(c),'ok')
        self.assertEqual(session.post.call_count,2)
        self.assertEqual(len(list((self.path/'attempt_starts').glob('*.json'))),2)
        self.assertEqual(len(list((self.path/'attempts').glob('*.json'))),2)
        self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'],1.1)
        self.assertEqual(client.budget_snapshot()['known_settled_cny'],.000212)

    def test_invalid_final_content_is_terminal_not_retried(self):
        c=cell('U32');client=r.Client('https://example.invalid','SECRET',MagicMock())
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200
        response.text=json.dumps(dict(model=i.MODEL,choices=[dict(message=dict(content='I think 2'),finish_reason='length')],usage=dict(prompt_tokens=100,completion_tokens=256)))
        session=MagicMock();session.post.return_value=response
        with patch.object(r.requests,'Session',return_value=session):self.assertEqual(client.request(c),'ok')
        self.assertEqual(session.post.call_count,1)
        saved=r.read(self.path/'responses'/f'{c["cell_id"]}.json')
        self.assertEqual(saved['finish_reason'],'length')
        self.assertIsNone(r.scoring.parsed_answer(saved['answer'],i.TASKS[0]))


def requests_stub():return r.requests.Session


class GateTests(unittest.TestCase):
    def fixture(self):
        rows=[]
        for t,task in enumerate(i.TASKS):
            for k in range(5):
                for cond in i.CONDITIONS:
                    rows.append(dict(cell(cond,100*t+k),question_type=task,status='ok',answer='2',finish_reason='stop',
                                     usage={'prompt_tokens':100+t*100,'completion_tokens':20},token_breakdown={'reasoning_tokens':10,'answer_tokens':10},returned_model=i.MODEL))
        known=sum(r.known_cost(x['usage']) for x in rows)/1e6
        return rows,dict(budget_exposure_cny=known,known_settled_cny=known,uncertain_reserve_cny=0)

    def test_task_weighted_estimate_counts_pilot_once(self):
        rows,ledger=self.fixture();s=r.pilot_summary(rows,rows,{},ledger)
        expected=sum(n*4*((100+100*t)*2+20*12)/1e6 for t,n in enumerate(i.COUNTS.values()))
        self.assertAlmostEqual(s['projected_total_cny'],expected);self.assertTrue(s['passed'])

    def test_failure_union_gate_per_thinking_condition(self):
        rows,ledger=self.fixture();th=[x for x in rows if x['config']=='TH']
        th[0]['answer']='UNKNOWN';th[0]['finish_reason']='length';th[1]['finish_reason']='length'
        self.assertTrue(r.pilot_summary(rows,rows,{},ledger)['passed'])
        th[2]['answer']='UNKNOWN'
        s=r.pilot_summary(rows,rows,{},ledger)
        self.assertFalse(s['passed']);self.assertEqual(s['invalid']['TH']['invalid_or_truncated'],3)

    def test_missing_usage_or_expensive_estimate_stops(self):
        rows,ledger=self.fixture();rows[0]['usage']=None
        self.assertFalse(r.pilot_summary(rows,rows,{},ledger)['passed'])
        rows,ledger=self.fixture()
        for row in rows:row['usage']['completion_tokens']=10000
        self.assertFalse(r.pilot_summary(rows,rows,{},ledger)['passed'])


class AnalysisTests(unittest.TestCase):
    def test_interaction_is_same_question_difference_of_differences(self):
        rows=[dict(scene_id='s',conditions={c:{'score':v} for c,v in zip(a.ALL_CONDITIONS,(.2,.3,.4,.8,.5,.6))})]
        x=a.paired(rows,a.CONTRASTS['list_x_thinking'])
        self.assertAlmostEqual(x['difference'],.3)

    def test_inference_blocks_reference_and_old_scores(self):
        guard=r.InferenceGuard()
        for path in (i.ROOT/'results/vsi_v2/local_data/test_pruned.parquet',i.ROOT/'results/vsi_objlist_v1/paired_scores.json',i.ROOT/'results/vsi_metric_confirm_v2/README.md'):
            with self.assertRaises(RuntimeError):guard('open',(str(path),'r',0))
        guard('open',(str(i.OUT/'selection.json'),'r',0))


if __name__=='__main__':unittest.main()
