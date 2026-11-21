"""Offline phase-two continuation tests with invented receipts and no data access."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_numeric_run as run

def cell(label):
    return dict(cell_id=label,body_sha256={'numeric':label+'Hash'})

class NumericRun(unittest.TestCase):
    def test_missing_or_wrong_probe_never_reaches_dispatch(self):
        probe,price=cell('probe'),cell('price')
        def receipt(cid,protocol,namespace):
            return dict(status='ok',request_body_sha256=cid+'Hash',part='A')
        with patch.object(run.phase2,'verify_published'),patch.object(run.flow,'read',return_value={'passed':True}),\
             patch.object(run.flow.transport,'get_response',side_effect=receipt) as fetch:
            run.verified_gates(probe,[price])
            self.assertEqual([c.args for c in fetch.call_args_list],[('probe','numeric','probe'),('price','numeric','main')])
        with patch.object(run.phase2,'verify_published'),patch.object(run.flow,'read',return_value={'passed':False}),\
             patch.object(run.flow.transport,'get_response') as fetch:
            with self.assertRaises(ValueError):run.verified_gates(probe,[price])
            fetch.assert_not_called()

    def test_sealed_calibration_reuses_every_cell_after_publication_failure(self):
        with TemporaryDirectory() as folder,patch.object(run.flow,'OUT',Path(folder)):
            def seal(*_):
                (Path(folder)/'predictions_calibration.sha256').write_text('digest')
            with patch.object(run.flow.transport,'run_cells',return_value=[{'cell_id':'x'}]) as dispatch,\
             patch.object(run.flow.science,'seal',side_effect=seal),patch.object(run.flow.science,'published') as verify,\
             patch.object(run,'publish',side_effect=[RuntimeError('git offline'),'head']):
                with self.assertRaises(RuntimeError):run.collect_then_seal('calibration',[cell('x')])
                run.collect_then_seal('calibration',[cell('x')])
                self.assertEqual(dispatch.call_count,1)
                verify.assert_called_once()

    def test_failed_push_retries_git_only(self):
        failed=subprocess.CalledProcessError(128,['git','push','origin','main'])
        with patch.object(run.flow,'publish',side_effect=[failed,'newhead']) as pub,patch.object(run.time,'sleep'):
            self.assertEqual(run.publish('seal'),'newhead')
            self.assertEqual(pub.call_count,2)
        failed=subprocess.CalledProcessError(1,['git','commit'])
        with patch.object(run.flow,'publish',side_effect=failed) as pub:
            with self.assertRaises(subprocess.CalledProcessError):run.publish('seal')
            pub.assert_called_once()

    def test_a_registers_before_holdout_and_keeps_probes_separate(self):
        events=[]
        with TemporaryDirectory() as folder,ExitStack() as s:
            s.enter_context(patch.object(run.flow,'OUT',Path(folder)))
            s.enter_context(patch.object(run,'collect_then_seal',side_effect=lambda label,cs,*_:events.append((label,len(cs)))))
            cfg={'enable_size_list':False,'coefficient':1.234}
            for obj,attr,result in [(run.flow.science,'score_calibration',cfg),(run,'publish','sha'),
                        (run.flow.science,'published',{}),(run.phase2,'verify_published',None),
                        (run.flow.science,'score_a',{}),(run.flow.science,'render_report',None),(run,'final_report',None)]:
                s.enter_context(patch.object(obj,attr,return_value=result))
            s.enter_context(patch.object(run,'preregister',side_effect=lambda _:events.append('preregister')))
            s.enter_context(patch.object(run.flow,'summary',return_value={}))
            get=s.enter_context(patch.object(run.flow.transport,'get_response',return_value={'status':'ok'}))
            s.enter_context(patch.object(run.flow,'diagnostics',return_value={}))
            run.stage_a(cell('probe'),[cell('cal')],[dict(arm='R'),dict(arm='RL')])
            self.assertEqual(events,[('calibration',1),'preregister',('A',1)])
            self.assertEqual([c.args for c in get.call_args_list],[('probe','original','probe'),('probe','numeric','probe')])

    def test_b_under_budget_gate_keeps_a_report_intact(self):
        with TemporaryDirectory() as folder,ExitStack() as s:
            out=Path(folder);s.enter_context(patch.object(run.flow,'OUT',out))
            (out/'REPORT_A.md').write_text('A report')
            s.enter_context(patch.object(run.phase2,'verify_published'))
            s.enter_context(patch.object(run.flow.science,'published',return_value={'protocol':'numeric'}))
            s.enter_context(patch.object(run.flow.transport,'ledger_snapshot',return_value=dict(
                    parts={'B':{'exposure_usd':0}},total={'exposure_usd':37})))
            s.enter_context(patch.object(run,'publish',return_value='sha'))
            send=s.enter_context(patch.object(run,'collect_then_seal'))
            run.stage_b(cell('p'),[])
            self.assertEqual((out/'REPORT_A.md').read_text(),'A report')
            self.assertIn('21.0000',(out/'B_SKIPPED.md').read_text())
            self.assertFalse((out/'PREREGISTRATION_B.md').exists())
            send.assert_not_called()
