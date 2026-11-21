"""Exercise additional dispatch gates without making any network request."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import hashlib

import gpt4o_vsi_v1_live_guard as guard
from gpt4o_vsi_v1_live_guard import transport as t, workflow as w


def cell(i):
    return dict(cell_id=str(i), qid=i, arm='R', question_type='object_size_estimation',
                prompt='Small?', images=[], image_sha256=[],
                body_sha256={'original':hashlib.sha256(b'{}').hexdigest()})


def receipt(q=0, input_tokens=8170):
    return dict(t.empty_result(None), part='A', cell_id=str(q), status='ok', protocol='original',
                namespace='main',reserve_nanos=120000000, http_status=200, model=t.MODEL,
                finish_reason='stop', answer='5', usage={'prompt_tokens':input_tokens,'completion_tokens':2})


class GuardTests(unittest.TestCase):
    def test_threshold_and_unknown_cost(self):
        c=cell(0); key=('main',c['cell_id'])
        m=guard.Monitor('A',[c],{key},{key})
        self.assertIsNone(m.evaluate())
        r=receipt(); r.update(usage=None,reserve_nanos=m.expected['0']*6//5)
        m.observe(r)
        self.assertIsNone(m.evaluate())
        r.update(reserve_nanos=1,status='transport_failure')
        m.observe(r)
        self.assertIn('settled_exposure_over_120pct_of_matched_estimate',m.evaluate()['reasons'])
        self.assertEqual(len(m.seen),1)

    def test_projection_when_observed_mix_differs(self):
        cs=[dict(cell(i),arm=('R' if i<9 else 'RL')) for i in range(100)]
        keys={('main',r['cell_id']) for r in cs}
        m=guard.Monitor('A',cs,keys,keys)
        for i in range(10):m.observe(receipt(i,11000 if i==9 else 8070))
        hit=m.evaluate()
        self.assertEqual(hit['reasons'],['projected_part_cost_over_120pct_of_offline_estimate'])
        self.assertGreater(hit['projected_part_usd'],1.2*hit['estimated_part_usd'])

    def test_pilot_failure_cannot_change_protocol(self):
        pairs=[cell(i) for i in range(10)]
        for i in range(4):pairs[i]['arm']='RL'
        replies=[receipt(i) for i in range(10)]
        for r in replies[:2]:r.update(answer='unknown')
        with tempfile.TemporaryDirectory() as folder, patch.object(w,'OUT',Path(folder)), \
             patch.object(w.inputs,'load_cells',return_value=pairs), guard.enforce():
            result=w.pilot_gate(pairs,replies,'original',0.5,{'R':801,'RL':249})
            self.assertFalse(result['passed']); self.assertFalse(result['use_fallback'])
            self.assertEqual(result['invalid_or_truncated'],2)

    def test_abnormal_responses_stop_new_dispatch_and_block_resume(self):
        cs=[cell(i) for i in range(12)];keys={('main',r['cell_id']) for r in cs}
        def response(body,key):
            # Do not override ledger identity fields in fake HTTP response
            r=receipt(); r['answer']='unknown' if send.call_count<3 else '5'
            for k in ('cell_id','part','namespace','protocol','reserve_nanos'):r.pop(k)
            return r
        with tempfile.TemporaryDirectory() as folder, patch.object(w,'OUT',Path(folder)),patch.object(t,'OUT',Path(folder)), \
             patch.object(w.inputs,'load_cells',return_value=cs),patch.object(guard,'plans',return_value=(keys,set())), \
             patch.object(w.inputs,'body_bytes',return_value=b'{}'),patch.object(t.scanqa,'api_key',return_value='fake'), \
             patch.object(t,'transmit',side_effect=response) as send:
            with self.assertRaises(guard.GuardStop), guard.enforce():
                t.run_cells(cs,'A','original')
            self.assertEqual(send.call_count,10)
            self.assertEqual(len(list((Path(folder)/'runtime/responses').glob('*.json'))),10)
            self.assertTrue((Path(folder)/'PAUSE_NOTE.md').is_file())
            with self.assertRaises(guard.GuardStop),guard.enforce():
                self.fail('Guard should require user review')
