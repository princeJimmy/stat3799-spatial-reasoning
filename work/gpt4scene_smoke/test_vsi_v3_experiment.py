import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_v3_inputs as i
import vsi_v3_runtime as r
import vsi_v3_analysis as a
import vsi_v2_inputs as old
import vsi_v2_analysis as old_a


class ExperimentTests(unittest.TestCase):
    def original(self,images):
        return dict(cell_id='pilot_M_N_32_scene0144_00_4890',stage='pilot',phase='pilot',config='M_N_32',
                    qid=4890,scene_id='scene0144_00',question_type='object_abs_distance',task='object_abs_distance',
                    prompt='Frozen original prompt',prompt_sha256='frozen',images=images,
                    image_sha256=[i.sha(p) for p in images],generation=dict(old.GEN),
                    reserved_cost_microcny=1,cell_sha256='old')

    def test_only_model_and_accounting_change(self):
        c=self.original([]);out=i.convert(c)
        for key in c:
            if key not in ('generation','reserved_cost_microcny','cell_sha256'):self.assertEqual(out[key],c[key])
        self.assertEqual({k:v for k,v in out['generation'].items() if k!='model'},
                         {k:v for k,v in c['generation'].items() if k!='model'})
        self.assertIs(i.prompt,old.prompt);self.assertIs(i.images_for,old.images_for)
        self.assertIs(a.inference,old_a.inference);self.assertIs(a.compare,old_a.compare)
        with self.assertRaises(ValueError):i.convert(dict(c,config='R_U32'))
        with self.assertRaises(ValueError):i.convert(dict(c,ground_truth='forbidden'))

    def test_no_reference_access_until_terminal(self):
        with patch.object(a.base,'terminal_records',side_effect=ValueError('not terminal')):
            with patch.object(a.base,'reference_rows',side_effect=AssertionError('Must not read')) as reference:
                with self.assertRaisesRegex(ValueError,'not terminal'):a.base.load_scored()
                reference.assert_not_called()

    def test_cross_model_is_paired_difference_of_effects(self):
        def build(m,rg):
            return {c:{q:dict(qid=q,scene_id='scene'+str(q),score=(m if c=='M_N_32' else rg if c=='R_G32' else 0))
                       for q in (1,2)} for c in i.CONDITIONS}
        current,previous=build(1,.25),build(.5,.25)
        previous['M_N_32'].pop(2)
        row=a.cross_model(current,previous)['effect_difference']
        self.assertEqual(row['paired_ids'],[1]);self.assertEqual(row['difference'],.5)
        self.assertEqual(row['ci95'],[.5,.5]);self.assertIsNone(row['p'])

    def test_client_uses_correct_cost_carry_and_no_resend(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);image=root/'image.jpg';image.write_bytes(b'fake-image')
            cell=i.convert(self.original([str(image)]*32));sent=[]
            body=dict(model=i.GEN['model'],usage=dict(prompt_tokens=6265,completion_tokens=4),
                      choices=[dict(message=dict(content='3.6',reasoning_content=''),finish_reason='stop')])
            class Response:
                status_code=200;text=json.dumps(body)
                def json(self):return body
            class Session:
                def post(self,url,**kw):sent.append(json.loads(kw['data']));return Response()
                def close(self):pass
            carry=dict(prior_attempts=7,prior_exposure_microcny=6_012_578,prior_known_cost_microcny=12_578,prior_unknown_microcny=6_000_000)
            with patch.object(r.engine,'OUT',root/'runtime'),patch.object(r.base,'PRIVATE',root/'runtime'),\
                 patch.object(r.engine,'BUDGET_MICROCNY',23_987_422),patch.object(r.Client,'carry',carry),\
                 patch.object(r.engine.requests,'Session',Session):
                client=r.Client('https://example.invalid','fake-key',r.FrozenGuard({}))
                self.assertEqual(client.request(cell),'ok');self.assertEqual(client.request(cell),'ok')
                self.assertEqual(len(sent),1)
                self.assertEqual(sent[0]['temperature'],0);self.assertEqual(sent[0]['top_p'],1)
                self.assertFalse(sent[0]['enable_thinking']);self.assertEqual(len(sent[0]['messages'][0]['content']),33)
                b=client.budget_snapshot();self.assertAlmostEqual(b['known_settled_cny'],.012578)
                self.assertAlmostEqual(b['total_known_usage_cny'],.025156)
                self.assertAlmostEqual(b['total_exposure_cny'],6.025156)
                ap=r.engine.attempt_paths(cell['cell_id'],1)[1]
                self.assertEqual(i.read(ap)['response_json']['model'],i.GEN['model'])

    def test_pilot_gate_counts_prior_reserve(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);local=root/'local';private=local/'runtime';out=root/'out'
            (private/'responses').mkdir(parents=True);out.mkdir()
            questions=[dict(id=q,options=[]) for q in range(10)]
            (local/'questions.json').write_text(json.dumps(dict(pilot=questions)))
            cells=[]
            for q in range(10):
                for c in i.CONDITIONS:
                    cell=dict(cell_id=f'pilot_{c}_{q}',config=c,qid=q,question_type='object_counting',reserved_cost_microcny=30_000)
                    cells.append(cell)
                    row=dict(status='ok',answer='2',finish_reason='stop',usage=dict(prompt_tokens=6281 if c!='T_0' else 73,completion_tokens=2))
                    (private/'responses'/f'{cell["cell_id"]}.json').write_text(json.dumps(row))
            (private/'budget_ledger.json').write_text(json.dumps(dict(total_exposure_cny=6.4)))
            with patch.object(r,'OUT',out),patch.object(r,'LOCAL',local),patch.object(r,'PRIVATE',private),\
                 patch.object(i,'load_plan',return_value=dict(cells=cells)),patch.object(r.engine,'state',return_value='ok'):
                gate=r.pilot_gate()
                self.assertEqual(gate['invalid'],0);self.assertGreater(gate['projected_total_cny'],27)
                self.assertFalse(gate['passed']);self.assertTrue((out/'PAUSE_NOTE_PILOT.md').exists())

    def test_formal_run_requires_pilot_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'pilot_gate.json').write_text('{"passed": false}')
            with patch.object(r.engine,'OUT',root/'runtime'),patch.object(r.base,'OUT',root),\
                 patch.object(r.base,'require_preregistered'),patch.object(i,'load_plan',return_value={}),\
                 patch.object(r.engine.requests,'Session',side_effect=AssertionError('No formal request')):
                with self.assertRaisesRegex(ValueError,'Pilot gate'):r.base.run('test')


if __name__=='__main__':unittest.main()
