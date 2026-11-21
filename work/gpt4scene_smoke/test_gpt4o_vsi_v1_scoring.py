"""Offline tests with synthetic answers, labels, model results, and object candidates."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_scoring as s


def case(q,task,split,arm):
    return dict(cell_id=f'{split}_{arm}_{q}',qid=q,split=split,scene_id=f'scene{q%3}',question_type=task,arm=arm,
                prompt="Which?\nOptions:\nA. chair\nB. sofa\nAnswer with the option's letter from the given choices directly.")


def reply(cell,answer,**extra):
    return dict(cell_id=cell['cell_id'],status='ok',model=s.MODEL,system_fingerprint='fp_test',
                answer=answer,finish_reason='stop',refusal=None)|extra


class OfflineScoring(unittest.TestCase):
    def test_numeric_protocol_mc_and_refusal(self):
        self.assertIsNone(s.parsed('12\nmeters',s.router.DIST,'original'))
        self.assertEqual(s.parsed('12\nmeters',s.router.DIST,'numeric'),12)
        self.assertIsNone(s.parsed('12 - 14',s.router.SIZE,'numeric'))
        self.assertIsNone(s.parsed('About 12',s.router.SIZE,'numeric'))
        c=case(0,'object_rel_distance','h1','R'); opts=s.options_for(c)
        self.assertEqual(s.parsed('B. chair',c['question_type'],'numeric',opts),'B')
        self.assertIsNone(s.parsed('C',c['question_type'],'numeric',opts))
        self.assertTrue(s.refusal(reply(c,"I can't determine this.")))
        self.assertTrue(s.refusal(reply(c,"I don’t know.")))
        self.assertTrue(s.refusal(reply(c,'123',refusal='not answered')))
        self.assertFalse(s.refusal(reply(c,'12')))

    def test_prediction_seal_must_be_published_before_label_access(self):
        with TemporaryDirectory() as tmp, patch.object(s,'OUT',Path(tmp)), patch.object(s,'targets') as targets:
            p=s.freeze(Path(tmp)/'predictions_A.json',{'fake':True})
            p.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'SHA256'):
                s.score_a()
            targets.assert_not_called()
        with patch.object(s,'published',side_effect=ValueError('unpublished')),patch.object(s,'targets') as targets:
            with self.assertRaisesRegex(ValueError,'unpublished'):
                s.score_b()
            targets.assert_not_called()

    def test_full_calibration_round_trip(self):
        cells=[]; responses={}; refs={}
        for n in range(122):
            task=s.router.ROOM if n<14 else s.router.SIZE
            refs[n]='10'
            for arm in (['R'] if n<14 else ['R','RL']):
                c=case(n,task,'dev',arm);cells.append(c)
                responses[c['cell_id']]=reply(c,'20' if arm=='R' else '10\ncm')
        with TemporaryDirectory() as tmp, patch.object(s,'OUT',Path(tmp)), patch.object(s,'targets',return_value=refs) as targets:
            p=s.seal('calibration',cells,responses,'numeric')
            targets.assert_not_called()
            with patch.object(s.parsers,'committed'):
                fit=s.score_calibration()
            self.assertEqual(targets.call_count,1)
            self.assertAlmostEqual(fit['coefficient'],.5)
            self.assertTrue(fit['enable_size_list'])
            self.assertFalse(fit['by_parser']['original']['meets_size_rule'])
            self.assertTrue(p.with_suffix('.sha256').is_file())
            with self.assertRaisesRegex(ValueError,'Incomplete'):
                s.seal('calibration',cells[:-1],responses,'numeric')

    def test_a_routes_and_inference(self):
        tasks=[s.router.DIST,s.router.ROOM,s.router.SIZE]
        cells=[];responses={};refs={};pools={}
        for g in (1,2):
            for i,task in enumerate(tasks):
                for dup in (0,1):
                    n=g*100+i*2+dup
                    refs[n]='10'
                    pools[str(n)]={'mode':'unique','unique':{'covered':True,'answer':10}}
                    for arm in (['R','RL'] if task==s.router.SIZE else ['R']):
                        c=case(n,task,f'h{g}',arm);cells.append(c)
                        responses[c['cell_id']]=reply(c,'10' if dup or arm=='RL' else '30')
        missing=next(c for c in cells if c['split']=='h2' and c['arm']=='RL')
        responses[missing['cell_id']]=reply(missing,'',status='transport_failure')
        baseline=case(400,'object_rel_distance','h1','R');cells.append(baseline)
        responses[baseline['cell_id']]=reply(baseline,'A');refs[400]='A'
        sealed=s.prepare_a(s.observations(cells,responses,'original'),dict(coefficient=.5,enable_size_list=True),pools)
        scored=s.score_a_rows(sealed,refs,'original',True)
        self.assertEqual(scored['baseline483']['mc_accuracy'],1)
        self.assertEqual(scored['baseline483']['n'],7)
        self.assertEqual(scored['router']['primary'][1]['H1']['n'],6)
        self.assertEqual(scored['router']['primary'][2]['H1']['n'],5)
        self.assertEqual(scored['router']['primary'][2]['H4']['n'],1)
        self.assertGreater(scored['router']['primary'][1]['H2']['difference'],0)
        self.assertIn('H1',scored['router']['pooled'])

    def test_b_invalid_in_denominator_and_pair_exclusion(self):
        task='object_rel_distance';cells=[];responses={}
        for n in range(4):
            for arm in ('R','M'):
                c=case(n,task,'dev',arm); cells.append(c)
                responses[c['cell_id']]=reply(c, 'A' if arm=='M' else 'B')
        cs=cells[0];responses[cs['cell_id']]=reply(cs,"I can't determine which.")
        cs=cells[-1];responses[cs['cell_id']]=reply(cs,'',status='transport_failure')
        obs=s.observations(cells,responses,'numeric')
        result=s.score_b_rows(obs,{i:'A' for i in range(4)},'numeric')
        self.assertEqual(result['effect']['paired_ids'],[0,1,2])
        self.assertEqual(result['effect']['difference'],1.0)
        self.assertEqual(result['effect']['scene_ci95'],[1.,1.])
        self.assertEqual(s.diagnostics(obs,'numeric')['all']['refused'],1)
        self.assertEqual(s.diagnostics(obs,'numeric')['all']['invalid'],1)
        self.assertEqual(len(s.diagnostics(obs,'numeric')['all']['terminal_failures']),1)


    def test_render_includes_all_prespecified_tables_and_shared_pair_scores(self):
        with TemporaryDirectory() as tmp, patch.object(s,'OUT',Path(tmp)/'experiment'), patch.object(s,'RESULTS',Path(tmp)):
            raw=[];b_raw=[];refs={};pools={};observed=[]
            for g in (1,2):
                for i,t in enumerate(s.TASKS):
                    for dup in (0,1):
                        n=g*10+i*2+dup; refs[n]='10'
                        pools[str(n)]={'mode':'unique','unique':{'covered':True,'answer':10}}
                        for arm in (['R','RL'] if t==s.router.SIZE else ['R']):
                            c=case(n,t,f'h{g}',arm)
                            ans='10' if arm=='RL' or dup else '20'
                            obs=s.observations([c],{c['cell_id']:reply(c,ans)},'numeric')
                            observed.extend(obs)
                        for arm in ('R','M'):
                            c=case(n,t,'dev',arm)
                            b_raw+=s.observations([c],{c['cell_id']:reply(c,'12' if arm=='M' else '20')},'numeric')
            fit={'area':{'n_valid':14},'size':{'n':108,'difference':.1,'ci95':[.01,.2]}}
            cal={'by_parser':{'numeric':fit,'original':fit},'protocol':'numeric','coefficient':.5,'enable_size_list':True}
            s.freeze(s.OUT/'calibration_values.json',cal)
            s.freeze(s.OUT/'predictions_calibration.json',dict(rows=b_raw[:4]))
            rows=s.prepare_a(observed,cal,pools)
            s.freeze(s.OUT/'predictions_A.json',dict(stage='A',rows=observed,predictions=rows,protocol='numeric',
                                                  calibration_sha256=s.digest(s.OUT/'calibration_values.json')))
            archived=s.score_a_rows(rows,refs,'numeric',True)
            s.freeze(s.RESULTS/'routed_confirm_kimi_v1/amended/per_question.json',{'primary':archived['per_question']})
            for suite in ('routed_confirm_v1','routed_confirm_q3_v1'):
                s.freeze(s.RESULTS/suite/'per_question.json',[
                    dict(v,task=v['question_type'],scene=v['scene_id']) for v in archived['per_question']])
            s.freeze(s.RESULTS/'vsi_metric_confirm_v1/scores.json',dict(
                baseline_all483={m:archived['baseline483'] for m in ('q3','q36')},
                baseline_by_subtype={m:archived['baseline483_by_task'] for m in ('q3','q36')}))
            s.freeze(s.OUT/'predictions_B.json',dict(rows=b_raw,protocol='numeric',stage='B'))
            for suite in ('vsi_v2','vsi_v3'):
                s.freeze(s.RESULTS/suite/'paired_scores.json',{name:[dict(v,score=.2) for v in b_raw if v['arm']==arm]
                         for name,arm in [('R_G32','R'),('M_N_32','M')]})
            run_summary={'models':{s.MODEL:12},'fingerprints':{'fp_test':12},'parts':{'A':{'known_usd':.1,'unknown_usd':0},
                         'B':{'known_usd':.4,'unknown_usd':0}},'attempts':12,'retries':0}
            with patch.object(s.parsers,'committed'),patch.object(s,'targets',return_value=refs):
                a=s.score_a()
                self.assertEqual(len(a['four_models']),8)
                first=s.render_report(('A',),run_summary).read_text()
                b=s.score_b()
                self.assertEqual(b['three_models']['GPT-4o']['n'],12)
                final=s.render_report(('A','B'),run_summary).read_text()
                self.assertIn('H4',first)
                self.assertIn('原空格解析器敏感性分析',final)
                self.assertIn('方向预期',final)
                self.assertIn('场景 95% CI',final)
                self.assertNotEqual(first,final)
                self.assertEqual((s.OUT/'REPORT_A.md').read_text(),first)

if __name__=='__main__':
    unittest.main()
