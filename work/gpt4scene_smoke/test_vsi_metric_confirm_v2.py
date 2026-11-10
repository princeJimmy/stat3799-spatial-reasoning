import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_metric_confirm_v2_inputs as i
import vsi_metric_confirm_v2_runtime as r
import vsi_metric_confirm_v2_analysis as a


def question(qid=1,task='object_abs_distance'):
    return dict(id=qid,scene_name='fake',dataset='scannet',question_type=task,
                question='Measuring from the closest point of each object, what is the distance between the desk and the bed (in meters)?',options=[])


def estimate(value=1.23456,covered=True):return dict(answer=value,covered=covered)


def tool(qid=1,covered=True):return {qid:dict(estimates={v:estimate(covered=covered) for v in i.metric.VERSIONS})}


class InputsTests(unittest.TestCase):
    def test_exact_hint_and_original_suffix(self):
        q=question();prompt=i.v2.prompt(q)
        self.assertEqual(i.add_hint(prompt,estimate(),i.TASKS[0]),
            'A 3D reconstruction of this room estimates the answer to be about 1.23 meters. This estimate can be wrong; use it together with the images.\n\n'+prompt)
        self.assertIn('1.23 square meters.',i.add_hint(prompt,estimate(),i.TASKS[1]))
        self.assertIn('0.00 meters.',i.add_hint(prompt,estimate(0),i.TASKS[0]))
        with self.assertRaises(ValueError):i.add_hint(prompt,estimate(covered=False),i.TASKS[0])
        with self.assertRaises(ValueError):i.add_hint(prompt,estimate(),'object_size_estimation')

    def test_original_prompt_images_order_and_generation(self):
        q=question();paths=[str(k)+'.jpg' for k in range(32)]
        manifest=dict(scenes={'fake':dict(R_U32=paths)},images={p:'digest'+p for p in paths})
        for model in i.MODELS:
            baseline=i.make_cell(q,'baseline',model,'R',manifest,tool())
            hint=i.make_cell(q,'hint',model,'H',manifest,tool())
            self.assertEqual(baseline['prompt'],i.v2.prompt(q))
            self.assertTrue(hint['prompt'].endswith('\n\n'+baseline['prompt']))
            for c in (baseline,hint):
                self.assertEqual(c['images'],paths);self.assertEqual(len(c['images']),32)
                self.assertEqual(c['generation'],i.MODELS[model]);self.assertFalse(c['generation']['enable_thinking'])
                self.assertNotIn('ground_truth',c)
        with self.assertRaises(ValueError):i.make_cell(dict(q,ground_truth='forbidden'),'baseline','q3','R',manifest,tool())

    def test_reference_recursive_rejection(self):
        with self.assertRaises(ValueError):i.reject_references({'x':[{'ground_truth':'hidden'}]})

    def test_method_identity(self):
        self.assertIs(i.metric.tool_answer,__import__('metric_tool_check_v2').tool_answer)
        self.assertEqual(i.metric.hybrid_answer(estimate(0),'5'),'0')
        self.assertEqual(i.metric.hybrid_answer(estimate(covered=False),'5'),'5')


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.private=self.root/'local/runtime'
        self.ps=[patch.object(r.engine,'OUT',self.private),patch.object(r,'PRIVATE',self.private),
             patch.object(r.base,'PRIVATE',self.private),patch.object(r.base,'OUT',self.root),patch.object(r,'OUT',self.root)]
        for p in self.ps:p.start()
        img=self.root/'test.jpg';img.write_bytes(b'fake-image')
        self.manifest=dict(scenes={'fake':dict(R_U32=[str(img)]*32)},images={str(img):i.sha(img)})

    def tearDown(self):
        for p in reversed(self.ps):p.stop()
        self.tmp.cleanup()

    def client(self):return r.Client('https://example.invalid/chat/completions','dummy-key',r.base.FrozenGuard({}))

    def cell(self,qid=1,model='q3'):return i.make_cell(question(qid),'pilot',model,'H',self.manifest,tool(qid))

    def test_fake10_pilot_no_duplicates_and_usage_gate(self):
        sent=[]
        class Response:
            status_code=200
            def __init__(self,payload):
                self.body=dict(model=payload['model'],usage=dict(prompt_tokens=7000,completion_tokens=3),
                  choices=[dict(message=dict(content='1.2',reasoning_content=''),finish_reason='stop')]);self.text=json.dumps(self.body)
            def json(self):return self.body
        class Session:
            def post(self,url,**kw):
                payload=json.loads(kw['data']);sent.append(payload);return Response(payload)
            def close(self):pass
        cells=[];rows=[]
        with patch.object(r.engine.requests,'Session',Session):
            client=self.client()
            for qid in range(5):
                for model in i.MODELS:
                    c=self.cell(qid,model);cells.append(c)
                    self.assertEqual(client.request(c),'ok');self.assertEqual(client.request(c),'ok')
                    self.assertEqual(len(sent[-1]['messages'][0]['content']),33)
                    self.assertEqual(sent[-1]['messages'][0]['content'][-1]['text'],c['prompt'])
                    rows.append(i.read(self.private/'responses'/f'{c["cell_id"]}.json'))
        self.assertEqual(len(sent),10)
        snapshot=client.budget_snapshot();self.assertAlmostEqual(snapshot['known_settled_cny'],(5*7030+5*14036)/1e6)
        gate=r.assess_gate(cells,rows,{q:question(q) for q in range(5)},cells*30,snapshot['budget_exposure_cny'])
        self.assertTrue(gate['passed']);self.assertEqual(gate['invalid'],0)
        rows[0]=dict(rows[0],answer='not-a-number');rows[1]=dict(rows[1],answer='UNKNOWN')
        self.assertFalse(r.assess_gate(cells,rows,{q:question(q) for q in range(5)},cells*30,0)['passed'])

    def test_unknown_completion_is_never_resubmitted(self):
        c=self.cell();client=self.client();client.admit(c,1,self.root/'request.json')
        self.assertEqual(r.engine.state(c),'unknown_dispatch')
        with patch.object(r.engine.requests,'Session') as net:
            self.assertEqual(client.request(c),'unknown_dispatch');net.assert_not_called()
        self.assertEqual(len(list((self.private/'attempt_starts').glob('*.json'))),1)

    def test_budget_stop_before_dispatch(self):
        c=self.cell()
        with patch.object(r.engine,'BUDGET_MICROCNY',1):
            client=self.client();self.assertIsNone(client.admit(c,1,self.root/'request.json'))
            self.assertEqual(client.reason,'budget_stopped');self.assertFalse((self.private/'attempt_starts').exists())

    def test_unknown_cost_is_reserved_and_429_reduces_slots(self):
        c=self.cell();client=self.client();record=client.admit(c,1,self.root/'request.json')
        record.update(status='transport_failure',http_status=429,usage=None)
        client.settle(c,1,record)
        self.assertEqual(client.limit,2);self.assertEqual(client.budget_snapshot()['known_settled_cny'],0)
        self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'],c['reserved_cost_microcny']/1e6)

    def test_model_prices_and_missing_usage(self):
        self.assertEqual(r.known_cost('q3_R',dict(prompt_tokens=100,completion_tokens=2)),120)
        self.assertEqual(r.known_cost('q36_H',dict(prompt_tokens=100,completion_tokens=2)),224)
        self.assertIsNone(r.known_cost('q3',None))
        self.assertEqual(r.settlement(dict(config='q3',status='transport_failure',usage=None),500),(0,500))


class AnalysisTests(unittest.TestCase):
    def test_references_remain_closed(self):
        with tempfile.TemporaryDirectory() as d,patch.object(a,'OUT',Path(d)),patch.object(a,'references') as refs:
            with self.assertRaises(FileNotFoundError):a.analyze()
            refs.assert_not_called()

    def test_hybrid_fallback_coverage_and_transport_exclusions(self):
        qs={n:question(n) for n in (1,2,3)}
        tools={1:tool(1)[1],2:tool(2,False)[2],3:tool(3)[3]}
        record=dict(status='ok',answer='2',usage=None,latency_seconds=1)
        records={(m,'R',qid):dict(record) for m in i.MODELS for qid in qs}
        records.update({(m,'H',qid):dict(record,answer='1') for m in i.MODELS for qid in (1,3)})
        records['q3','H',1]=dict(record,status='transport_failure')
        records['q36','R',3]=dict(record,status='transport_failure')
        scored,excluded=a.assemble(qs,tools,records,{n:dict(ground_truth='1') for n in qs})
        self.assertEqual(scored['q36_H'][2]['source'],'reused_R_U32_uncovered')
        self.assertEqual(scored['q36_HYB'][2]['answer'],'2')
        self.assertEqual(scored['q36_HYB'][1]['answer'],'1.23456')
        self.assertNotIn(1,scored['q3_H']);self.assertNotIn(3,scored['q36_HYB']);self.assertEqual(len(excluded),2)

    def test_paired_sign_and_holm(self):
        result=a.inference([.5,.5,.5],['a','b','b'])
        self.assertEqual(result['difference'],.5);self.assertEqual(result['ci95'],[.5,.5])
        self.assertEqual(a.holm([.01,.02,.9]),[.03,.04,.9])


class MetaAnalysisTests(unittest.TestCase):
    def test_inverse_variance_weighting_and_fixed_effect_ci(self):
        x=a.fixed_effect([('first',[0.,1.]),('second',[0.,.5])])
        self.assertTrue(x['estimable'])
        self.assertAlmostEqual(x['estimate'],.3)
        self.assertAlmostEqual(x['studies'][0]['normalized_weight'],.2)
        self.assertAlmostEqual(x['se'],(1/20)**.5)
        self.assertFalse(x['confirmatory'])

    def test_zero_variance_is_not_regularized(self):
        self.assertFalse(a.fixed_effect([('first',[0.,0.]),('second',[0.,1.])])['estimable'])

    def test_uniform_half_even_rounding_and_endpoints(self):
        import numpy as np
        frames=np.rint(np.linspace(0,62,32)).astype(int).tolist()
        self.assertEqual(frames,list(range(0,63,2)))
        self.assertEqual(np.rint([.5,1.5,2.5]).astype(int).tolist(),[0,2,2])

if __name__=='__main__':unittest.main()
