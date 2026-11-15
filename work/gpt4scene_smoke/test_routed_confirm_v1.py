import tempfile
import unittest
from pathlib import Path

import routed_confirm_v1 as r
import routed_confirm_v1_inputs as inputs
from routed_confirm_v1_analysis import compare, summarize
import vsi_objlist_v1_inputs as lists


class RouterTest(unittest.TestCase):
    def test_template_without_metadata(self):
        self.assertEqual(r.template('Measuring from the closest point of each object, what is the distance between the bin and the lamp (in meters)?'), r.DIST)
        self.assertEqual(r.template('What is the size of this room (in square meters)? \nIf multiple rooms are shown, estimate the size of the combined space.'),r.ROOM)
        self.assertEqual(r.template('What is the length of the longest dimension (length, width, or height) of the bed, measured in centimeters?'),r.SIZE)
        self.assertEqual(r.template('How many lamps are in the room?'),'other')
        self.assertEqual(r.route('other','3')['answer'],'3')

    def test_c1_multiple_unique_missing(self):
        items = [dict(index=n,distance=d,component_ids=[n,2]) for n,d in enumerate([0,1,4])]
        self.assertEqual(float(r.route(r.DIST,'3',dict(mode='multiple',candidates=items))['answer']),4)
        self.assertEqual(float(r.route(r.DIST,'3',dict(mode='unique',unique={'answer':0}))['answer']),0)
        self.assertEqual(r.route(r.DIST,'3',dict(mode='unmatched_or_rejected'))['answer'],'3')
        self.assertEqual(r.route(r.DIST,'unknown',dict(mode='multiple',candidates=items))['answer'],'unknown')

    def test_room_geometric_and_fallback(self):
        pool = dict(unique=dict(answer=16,covered=True))
        self.assertAlmostEqual(float(r.route(r.ROOM,'4',pool)['answer']),(16*4*.79724101)**.5)
        self.assertEqual(r.route(r.ROOM,'unclear',pool)['answer'],'unclear')
        self.assertEqual(r.route(r.ROOM,'4',dict(unique={'covered':False}))['answer'],'4')

    def test_identical_images_and_prompt(self):
        q=dict(id=7,scene_name='scene',question_type=r.SIZE,options=None,
               question='What is the length of the longest dimension (length, width, or height) of the chair, measured in centimeters?')
        images=[f'frame-{j}' for j in range(32)]
        man=dict(scenes={'scene':{'R_U32':images}},images={p:'a'*64 for p in images})
        raw=inputs.make_cell(q,2,'R',man,[])
        listed=inputs.make_cell(q,2,'RL',man,[])
        self.assertEqual(listed['prompt'],lists.block([],'RL')+'\n\n'+raw['prompt'])
        self.assertEqual((listed['images'],listed['image_sha256'],listed['generation']),
                         (raw['images'],raw['image_sha256'],raw['generation']))
        self.assertEqual(raw['generation'],dict(model='qwen3.6-plus-2026-04-02',temperature=0,top_p=1,max_tokens=256,enable_thinking=False))
        self.assertEqual(r.route(r.SIZE,'2',size_with_list='4')['answer'],'4')
        with self.assertRaises(ValueError):
            inputs.make_cell(dict(q,ground_truth='never sent'),2,'RL',man,[])

    def test_pairing_and_fixed_effect(self):
        rows=[]
        for g in (1,2):
            for j,task in enumerate(r.TASKS):
                for k in range(3):
                    rows.append(dict(group=g,qid=g*100+j*3+k,scene=str(k),task=task,mode='unique',
                                scores=dict(R=0.1,route=k/4,HYB=.2,A=.3,oracle=.4)))
        stats=summarize(rows)
        for g in (1,2):
            self.assertEqual(stats['primary'][g]['H1']['n'],9)
            self.assertAlmostEqual(stats['primary'][g]['H1']['difference'],.15)
            self.assertGreaterEqual(stats['primary'][g]['H1']['p_holm'],stats['primary'][g]['H1']['p'])
        self.assertAlmostEqual(stats['meta']['H3']['estimate'],.15)
        rows.append(dict(group=1,qid=999,scene='x',scores={'R':0}))
        self.assertEqual(compare(rows)['n'],18)

    def test_frozen_sources_and_attempt_budget(self):
        import routed_confirm_v1_runtime as runtime
        self.assertEqual(runtime.engine.OUT,inputs.LOCAL/'runtime')
        self.assertEqual(runtime.engine.BUDGET_MICROCNY,10_000_000)
        self.assertEqual(runtime.transport.settlement(dict(config='q36_RL',status='ok',usage=dict(prompt_tokens=1000,completion_tokens=5)),10000),(2060,0))
        self.assertEqual(runtime.transport.settlement(dict(config='q36_R',status='transport_failure',usage=None),10000),(0,10000))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'projection.json'
            p.write_text('old')
            mapping={str(p):inputs.sha(p)}
            p.write_text('changed')
            with self.assertRaises(ValueError):
                inputs.verify(mapping)


if __name__ == '__main__':
    unittest.main()
