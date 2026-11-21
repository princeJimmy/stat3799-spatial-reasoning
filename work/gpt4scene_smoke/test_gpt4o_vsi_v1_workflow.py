"""Stage gates use saved usage, including discarded attempts, and original pilot identities."""
import unittest
import gpt4o_vsi_v1_workflow as study


def response(text='2'):
    return dict(status='ok',answer=text,finish_reason='stop',model=study.MODEL,http_status=200,
                usage={'prompt_tokens':8200,'completion_tokens':2},refusal=None)


class Gates(unittest.TestCase):
    def setUp(self):
        self.cells=[dict(arm='R' if n<6 else 'RL',question_type=study.SIZE) for n in range(10)]
        self.remaining={'R':801,'RL':249}

    def gate(self, rows, protocol='original',spent=.24):
        return study.pilot_gate(self.cells,rows,protocol,spent,self.remaining)

    def test_fallback_is_only_for_format(self):
        rows=[response('10-12')]*2+[response() for _ in range(8)]
        self.assertTrue(self.gate(rows)['use_fallback'])
        self.assertFalse(self.gate(rows,'numeric')['use_fallback'])
        self.assertFalse(self.gate(rows,spent=20)['use_fallback'])
        for row in rows[-3:]:row.update(status='transport_failure',usage=None)
        self.assertFalse(self.gate(rows)['use_fallback'])

    def test_price_reuse_in_enabled_and_disabled_estimates(self):
        p=self.gate([response() for _ in range(10)])
        self.assertTrue(p['passed'])
        self.assertAlmostEqual(.24+1050*(8200*2.5+2*10)/1e6,p['estimate_enabled_usd'])
        self.assertAlmostEqual(.24+905*(8200*2.5+2*10)/1e6,p['estimate_disabled_usd'])

    def test_probe_requires_32_images_and_matching_usage(self):
        c=dict(images=['a']*32,cell_id='probe',prompt='Count chairs.',question_type='object_counting')
        r=response()
        self.assertTrue(study.compatibility(c,r)['passed'])
        r['usage']['prompt_tokens_details']={'image_tokens':7800}
        self.assertFalse(study.compatibility(c,r)['passed'])
        r['usage']={'prompt_tokens':3100}
        self.assertFalse(study.compatibility(c,r)['passed'])
        r=response();r['model']='gpt-4o'
        self.assertFalse(study.compatibility(c,r)['passed'])
