import unittest
from gpt4o_vsi_v1_numeric_gate import probe_gate, flow


class Probe(unittest.TestCase):
    def test_uses_frozen_numeric_parser(self):
        text='How many chairs?'
        cell=dict(prompt=text,prompt_sha256=flow.inputs.digest(text.encode()),qid=4386,
                  cell_id='dev_R_4386',question_type='object_counting',images=['jpeg']*32,body_sha256={'numeric':'hash'})
        response=dict(usage=dict(prompt_tokens=8220),finish_reason='stop',refusal=None,
                      http_status=200,model=flow.MODEL,answer='  2\nchairs')
        self.assertTrue(probe_gate(cell,response)['passed'])
        for answer in ['Two chairs.','2-4']:
            self.assertFalse(probe_gate(cell,dict(response,answer=answer))['passed'])
