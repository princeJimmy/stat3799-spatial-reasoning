import hashlib
import unittest

import routed_confirm_v1 as original
import routed_confirm_q3_v1_inputs as inputs
import routed_confirm_q3_v1_runtime as runtime
from routed_confirm_q3_v1_analysis import cross_model


def example_cell(arm):
    question = dict(id=11,scene_name='sceneA',question_type=original.SIZE,options=None,
                    question='What is the length of the longest dimension (length, width, or height) of the chair, measured in centimeters?')
    paths = [f'photo{n}' for n in range(32)]
    manifest = dict(scenes={'sceneA':{'R_U32':paths}},images={p:hashlib.sha256(p.encode()).hexdigest() for p in paths})
    return inputs.prior.make_cell(question,2,arm,manifest,[])


def pilot_samples():
    return [(dict(cell_id=str(n),question_type=original.SIZE,config='q3_RL',reserved_cost_microcny=18000),
             dict(status='ok',answer='75',finish_reason='stop',usage={'prompt_tokens':7800,'completion_tokens':3}))
            for n in range(5)]


class ReplicationTest(unittest.TestCase):
    def test_only_model_changes_in_messages(self):
        for arm in ('R','RL'):
            frozen=example_cell(arm)
            cell=inputs.convert(frozen)
            for key in ('images','image_sha256','prompt','prompt_sha256','group','qid','task','arm'):
                self.assertEqual(cell[key],frozen[key])
            self.assertEqual(cell['generation'],dict(model='qwen3-vl-plus',temperature=0,top_p=1,
                                                    max_tokens=256,enable_thinking=False))
            self.assertEqual(len(cell['images']),32)
            self.assertEqual(cell['config'],'q3_'+arm)
            self.assertEqual(frozen['model_key'],'q36')
            self.assertNotEqual(cell['cell_sha256'],frozen['cell_sha256'])
            self.assertEqual(cell['cell_sha256'],inputs.canonical_sha({k:v for k,v in cell.items() if k!='cell_sha256'}))
        self.assertEqual(inputs.convert(example_cell('RL'))['prompt'],
                         original.objlist.block([],'RL')+'\n\n'+inputs.convert(example_cell('R'))['prompt'])

    def test_shared_router_source_uses_q3_coefficient(self):
        self.assertEqual(original.ROOM_FACTOR,0.79724101)
        self.assertEqual(inputs.router.ROOM_FACTOR,0.75)
        pool=dict(unique=dict(covered=True,answer=100))
        expected=(0.75*64*100)**.5
        self.assertAlmostEqual(float(inputs.router.route(original.ROOM,'64',pool)['answer']),expected)
        self.assertEqual(inputs.router.route(original.SIZE,'2',size_with_list='3')['answer'],'3')
        self.assertEqual(inputs.router.route('other','4')['answer'],'4')
        self.assertEqual(inputs.router.route.__code__.co_code,original.route.__code__.co_code)

    def test_distance_uses_this_models_estimate(self):
        pool=dict(mode='multiple',candidates=[dict(index=n,distance=x,component_ids=[n,3])
                                              for n,x in enumerate([1.,4.])])
        self.assertEqual(float(inputs.router.route(original.DIST,'1.1',pool)['answer']),1)
        self.assertEqual(float(inputs.router.route(original.DIST,'3.5',pool)['answer']),4)

    def test_input_change_detected(self):
        c=example_cell('RL')
        c['prompt']+='X'
        with self.assertRaises(ValueError):
            inputs.convert(c)

    def test_parse_gate_counts_one_out_of_five(self):
        samples=pilot_samples()
        self.assertTrue(runtime.assess(samples,39150,0,221)['passed'])
        samples[0][1]['answer']='unknown'
        failure=runtime.assess(samples,39150,0,221)
        self.assertEqual(failure['failed_fraction'],0.2)
        self.assertFalse(failure['passed'])

    def test_budget_gate_includes_unknown_exposure(self):
        self.assertFalse(runtime.assess(pilot_samples(),39150,5_900_000,221)['passed'])
        self.assertEqual(runtime.engine.BUDGET_MICROCNY,8_000_000)
        self.assertEqual(runtime.engine.OUT,inputs.OUT/'local_data/runtime')
        self.assertEqual(runtime.transport.settlement(dict(config='q3_RL',status='ok',
                             usage=dict(prompt_tokens=5000,completion_tokens=3)),18000),(5030,0))
        self.assertEqual(runtime.transport.settlement(dict(config='q3_R',status='transport_failure',usage=None),
                                                    18000),(0,18000))

    def test_cross_model_pairs_before_resampling(self):
        def row(n,raw,routed):
            return dict(group=1,qid=n,scene='s',task=original.DIST,scores=dict(R=raw,route=routed))
        q3=[row(2,.2,.5),row(1,.1,.6),row(3,.0,1.)]
        q36=[row(1,.1,.4),row(2,.2,.3),row(3,.1,.2)]
        del q36[-1]['scores']['route']
        a=cross_model(q3,q36)[1]['H1']
        self.assertEqual(a['paired_ids'],[1,2])
        self.assertAlmostEqual(a['q3_minus_q36'],.2)
        self.assertAlmostEqual(a['ci95'][0],.2)
        self.assertAlmostEqual(a['ci95'][1],.2)
        self.assertNotIn('p',a)
        q36[0]['scene']='another'
        with self.assertRaises(ValueError):
            cross_model(q3,q36)
