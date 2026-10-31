import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import requests

import run
import keyframe_experiment as k
import evidence_integration_experiment as exp
import evidence_integration_analysis as analysis


class IntegrationExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        frames=[]
        for i in range(8):
            path=self.root/f'{i}.jpg'; Image.new('RGB',(96,64),(i*20,0,1)).save(path)
            frames.append(dict(run.file_info(path),frame_id=str(i)))
        self.scene={'frames':frames,'montage':frames[0]}
        self.case={'case_id':'Q01','sample_id':'scanqa:val:fixture_new:1','dataset':'scanqa','scene_id':'fixture_new','qid':1,'annotation_index':0,'prompt':'How many chairs?'}
        self.plan={'model':'qwen3-vl-plus','endpoint':'https://example.invalid/chat/completions',
                   'generation':copy.deepcopy(k.GENERATION),'max_new_attempts':60,'question_count':20,
                   'scoring_version':exp.scoring.SCORING_VERSION,'pricing':dict(k.PRICING),
                   'reference_policy':'synthetic','metadata_policy':'synthetic','limitations':[]}
        self.manifest={'cases':[dict(self.case,case_id=f'Q{i:02}',sample_id=f'fixture:{i}',annotation_index=i-1,qid=i) for i in range(1,21)],'scenes':{'fixture_new':self.scene}}
        self.ledger=exp.new_ledger(self.plan,self.manifest)
        self.path=self.root/'ledger.json'; self.save=lambda x:k.atomic_json(self.path,x); self.save(self.ledger)
        self.initial={'status':'ok','parsed':k.parse_output('{"answer":"4","selected_frame_ids":["0","1"],"check":"Inspect partial chair."}','A',[str(i) for i in range(8)])}
        self.net=patch.object(requests.sessions.Session,'request',side_effect=AssertionError('Offline tests forbid network'))
        self.net.start(); self.addCleanup(self.net.stop)

    def request(self,arm):
        return exp.request_for(self.case,self.scene,arm,self.plan,None if arm=='A' else self.initial)

    def post_response(self,text,status=200,finish='stop'):
        return Mock(status_code=status,headers={'x-request-id':'fixture'},json=Mock(return_value={
            'choices':[{'message':{'content':text},'finish_reason':finish}],
            'usage':{'prompt_tokens':100,'completion_tokens':20,'total_tokens':120}}))

    def call(self,post,arm='D',ledger=None,save=None):
        raw,info=self.request(arm)
        return exp.execute_cell(self.ledger if ledger is None else ledger,'Q01_'+arm,raw,info,'TEST_SECRET',self.plan,
                                [str(i) for i in range(8)],None if arm=='A' else self.initial,self.save if save is None else save,post)

    def test_only_review_instruction_changes_between_C_D(self):
        rawc,ic=self.request('C'); rawd,id_=self.request('D')
        c,d=json.loads(rawc),json.loads(rawd)
        self.assertEqual(c['messages'][0]['content'][1:],d['messages'][0]['content'][1:])
        self.assertEqual(ic['initial_context_sha256'],id_['initial_context_sha256'])
        self.assertEqual(ic['images'],id_['images'])
        suffix='\nAllowed frame IDs:'
        self.assertEqual(ic['prompt'].split(suffix,1)[1],id_['prompt'].split(suffix,1)[1])
        for key in k.GENERATION:self.assertEqual(c[key],d[key])

    def test_reference_fields_are_not_serialized(self):
        self.case.update(ref_captions=['SECRET_REFERENCE_X'],obj_id=986432)
        for arm in exp.ARMS:
            raw,info=self.request(arm)
            self.assertNotIn(b'SECRET_REFERENCE_X',raw)
            self.assertNotIn(b'986432',raw)

    def test_valid_D_count_with_bad_metadata_is_not_replaced_with_A(self):
        record=self.call(Mock(return_value=self.post_response('{"answer":"3"}')))
        self.assertEqual(record['status'],'ok'); self.assertEqual(record['answer'],'3')
        self.assertFalse(record['parsed']['metadata_valid'])
        self.assertFalse(record['parsed']['fallback_applied'])
        self.assertEqual(record['parsed']['policy_valid'],False)

    def test_reservation_precedes_post_and_cached_resume_no_repeat(self):
        def post(*args,**kwargs):
            self.assertEqual(run.read_json(self.path)['records']['Q01_D']['status'],'attempt_started')
            self.assertFalse(kwargs['allow_redirects'])
            return self.post_response('{"answer":"3"}')
        fake=Mock(side_effect=post); self.call(fake); self.call(fake,ledger=run.read_json(self.path))
        fake.assert_called_once()
        self.assertNotIn('TEST_SECRET',self.path.read_text())

    def test_interrupted_and_transport_failure_consume_call(self):
        post=Mock(side_effect=requests.Timeout('TEST_SECRET'))
        self.assertEqual(self.call(post)['status'],'transport_error')
        self.call(post,ledger=run.read_json(self.path)); post.assert_called_once()
        self.ledger['records']['Q01_C'].update(status='attempt_started',api_called=True)
        unused=Mock(); r=self.call(unused,arm='C'); unused.assert_not_called()
        self.assertEqual(r['exception_class'],'InterruptedBeforeResponsePersisted')

    def test_budget_and_failed_reservation_prevent_post(self):
        self.plan['max_new_attempts']=1
        self.ledger['records']['Q01_A'].update(status='ok',api_called=True)
        post=Mock()
        with self.assertRaisesRegex(ValueError,'budget_exhausted'):self.call(post)
        post.assert_not_called(); self.plan['max_new_attempts']=60
        with self.assertRaises(OSError):self.call(post,save=Mock(side_effect=OSError('disk unavailable')))
        post.assert_not_called()

    def test_truncated_output_is_not_salvaged_or_retried(self):
        post=Mock(return_value=self.post_response('{"answer":"4"}',finish='length'))
        r=self.call(post); self.assertEqual(r['status'],'invalid_or_truncated_response'); self.assertIsNone(r['answer'])
        self.call(post); post.assert_called_once()

    def test_incomparable_missing_exclusion_is_rejected(self):
        m={'selection':{'excluded_prior_scenes':['old_one','extra']},'scenes':{'fresh':{}}}
        with patch.object(exp.k,'validate_manifest'),patch.object(exp,'known_scenes',return_value={'old_one','old_two'}):
            with self.assertRaisesRegex(ValueError,'explicitly_excluded'):exp.validate_inputs(m)

    def test_terminal_gate_keeps_reference_unopened(self):
        with self.assertRaisesRegex(ValueError,'reference_unopened'):
            analysis.terminal_gate(self.manifest,self.plan,self.ledger)

    def complete_fixture(self):
        annotations=[]
        for i,case in enumerate(self.manifest['cases']):
            refs=['2 boxes'] if i!=1 else ['1','2']
            annotations.append(dict(case,ref_captions=refs))
            for arm in exp.ARMS:
                record=self.ledger['records'][case['case_id']+'_'+arm]
                record.update(status='ok',api_called=True,answer='2',elapsed_seconds=1,usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110})
                record['parsed']= {'metadata_valid':False,'policy_valid':False,'metadata_issues':['synthetic'],'policy_violations':['synthetic']} if arm=='D' else {}
        return annotations

    def test_numeric_scoring_strata_and_metadata_independence(self):
        annotations=self.complete_fixture()
        self.ledger['records']['Q03_A']['answer']='UNKNOWN'
        self.ledger['records']['Q04_C'].update(status='transport_error',answer=None,usage=None)
        result=analysis.analyse(self.manifest,self.plan,self.ledger,annotations)
        self.assertEqual(result['arms']['D']['correct'],20)
        self.assertEqual(result['arms']['A']['correct'],19)
        self.assertEqual(result['arms']['C']['denominator'],20)
        self.assertEqual(result['reference_strata']['conflicting']['denominator'],1)
        self.assertEqual(result['D_declaration_audit']['metadata_invalid'],20)
        self.assertEqual(result['D_declaration_audit']['fallback_applied'],False)
        self.assertIsNone(result['actual_experiment_resources']['estimated_cost'])

    def test_actual_cost_does_not_double_count_shared_A(self):
        result=analysis.analyse(self.manifest,self.plan,self.ledger,self.complete_fixture())
        self.assertEqual(result['actual_experiment_resources']['api_calls'],60)
        self.assertEqual(result['full_pipelines']['A+C']['api_calls'],40)
        self.assertEqual(result['actual_experiment_resources']['total_tokens'],6600)

    def test_scoring_rejects_success_without_call_provenance(self):
        self.complete_fixture()
        self.ledger['records']['Q01_D']['api_called']=False
        with self.assertRaisesRegex(ValueError,'requires_api_attempt'):
            analysis.terminal_gate(self.manifest,self.plan,self.ledger)


if __name__=='__main__':unittest.main()
