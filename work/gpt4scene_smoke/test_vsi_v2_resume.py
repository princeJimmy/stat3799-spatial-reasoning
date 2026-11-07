"""Offline-only pause/budget-amendment checks; all HTTP and launches are mocked."""
from contextlib import ExitStack
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import vsi_v2_analysis as analysis
import vsi_v2_inputs as i
import vsi_v2_runtime as r
import vsi_v2_resume as s
from test_vsi_v2_runtime import FakeResponse


class ResumeChecks(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.directory=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.root=Path(self.directory);self.local=self.root/'local_data';self.private=self.local/'runtime'
        attrs=[(s,'OUT',self.root),(s,'CONFIG',self.root/'run_config.json'),(s,'FROZEN',self.root/'amendment_frozen.json'),
            (s,'_configured',False),(r,'OUT',self.root),(r,'LOCAL',self.local),(r,'PRIVATE',self.private),
            (r.base,'OUT',self.root),(r.base,'LOCAL',self.local),(r.base,'PRIVATE',self.private),
            (r.engine,'OUT',self.private),(i,'OUT',self.root),(i,'LOCAL',self.local),
            # configure modifies these bindings; restore them after every test.
            (r,'Client',r.Client),(r.base,'Client',r.base.Client),(r,'write',r.write),(r.base,'write',r.base.write),
            (r.engine,'write',r.engine.write),(r.engine,'BUDGET_MICROCNY',r.engine.BUDGET_MICROCNY),
            (i,'load_plan',i.load_plan),(analysis,'write_readme',analysis.write_readme)]
        for module,name,value in attrs:self.stack.enter_context(patch.object(module,name,value))
        self.http=self.stack.enter_context(patch.object(r.engine.requests,'Session'))
        self.http.return_value.post.side_effect=AssertionError('No real HTTP is allowed in offline tests')
        self.launch=self.stack.enter_context(patch.object(s.subprocess,'Popen'))
        self.launch.return_value.pid=123456789
        i.save(s.CONFIG,dict(budget_cny=30))
        self.cell=dict(cell_id='test_T_0_fake_1',cell_sha256='abc',stage='test',phase='test',config='T_0',qid=1,
            scene_id='fake',images=[],image_sha256=[],prompt='private synthetic question',generation=i.GEN,
            reserved_cost_microcny=1000)

    def configure(self):
        manifest=dict(sources={},existing_immutable_records={})
        with patch.object(s,'verify',return_value=manifest):s.configure()

    def client(self):return r.Client('https://example.invalid/chat/completions','fake-secret',r.FrozenGuard({}))

    def interrupted(self,number=1):
        client=self.client();client.admit(self.cell,number,self.private/'requests/fake.json')
        start,_=r.engine.attempt_paths(self.cell['cell_id'],number)
        row=dict(cell_id=self.cell['cell_id'],cell_sha256='abc',attempt=number,
            attempt_start_file=str(start),attempt_start_sha256=i.sha(start))
        i.save(self.root/'interrupted_cells.json',dict(at='synthetic-pause',cells=[row]))
        return row,start.read_bytes()

    def test_verification_detects_modified_record_or_config(self):
        record=self.root/'old.json';record.write_text('original')
        i.save(s.FROZEN,dict(sources={str(s.CONFIG):i.sha(s.CONFIG)},existing_immutable_records={str(record):i.sha(record)}))
        s.verify();record.write_text('changed')
        with self.assertRaisesRegex(ValueError,'Existing attempt'):s.verify()
        record.write_text('original');s.CONFIG.write_text('{"budget_cny":31}')
        with self.assertRaisesRegex(ValueError,'Amendment source'):s.verify()
        self.http.assert_not_called();self.launch.assert_not_called()

    def test_amended_budget_only_and_no_request_during_configuration(self):
        generation=dict(i.GEN);prompt=i.prompt
        self.configure()
        self.assertEqual(r.engine.BUDGET_MICROCNY,30_000_000)
        self.assertEqual(self.client().budget_snapshot()['budget_cny'],30)
        self.assertEqual(i.GEN,generation);self.assertIs(i.prompt,prompt)
        self.http.assert_not_called();self.launch.assert_not_called()

    def test_amended_admission_allows_over_25_but_refuses_over_30(self):
        self.configure();client=self.client()
        cell=dict(self.cell,reserved_cost_microcny=26_000_000)
        self.assertIsNotNone(client.admit(cell,1,self.private/'requests/fake.json'))
        saved=i.read(r.engine.attempt_paths(cell['cell_id'],1)[0])
        failure=dict(saved,status='transport_failure',usage=None,http_status=None,retry_allowed=False)
        client.settle(cell,1,failure)
        too_large=dict(self.cell,cell_id='test_T_0_fake_2',reserved_cost_microcny=4_000_001)
        self.assertIsNone(client.admit(too_large,1,self.private/'requests/fake2.json'))
        self.assertEqual(client.reason,'budget_stopped')
        self.assertEqual(i.read(self.private/'budget_stop.json')['budget_cny'],30)
        self.http.assert_not_called()

    def test_recovery_requires_explicit_flag_and_preserves_unknown_bill(self):
        row,original=self.interrupted()
        with self.assertRaisesRegex(ValueError,'explicit'):s.recover_interrupted()
        self.assertEqual(r.engine.state(self.cell),'unknown_dispatch')
        added=s.recover_interrupted(True);self.assertEqual(len(added),1)
        self.assertEqual(s.recover_interrupted(True),[])
        self.assertEqual(Path(row['attempt_start_file']).read_bytes(),original)
        result=i.read(Path(added[0]['path']))
        self.assertIsNone(result['usage']);self.assertIsNone(result['raw_response'])
        self.assertEqual(result['remote_completion'],'unknown_completion')
        self.assertEqual(result['uncertain_reserve_microcny'],1000)
        ledger=self.client().budget_snapshot()
        self.assertEqual(ledger['completed_uncertain_reserve_cny'],.001)
        self.assertEqual(ledger['inflight_attempts'],0)
        self.http.assert_not_called()

    def test_recovery_retries_next_number_only_and_completed_cell_never_resends(self):
        row,original=self.interrupted();s.recover_interrupted(True)
        client=self.client()
        self.http.return_value.post.side_effect=None;self.http.return_value.post.return_value=FakeResponse()
        self.assertEqual(client.request(self.cell),'ok')
        self.assertEqual(client.request(self.cell),'ok')
        self.assertEqual(self.http.return_value.post.call_count,1)
        self.assertEqual(i.read(self.private/'responses'/f'{self.cell["cell_id"]}.json')['attempts'],2)
        self.assertEqual(Path(row['attempt_start_file']).read_bytes(),original)
        self.assertEqual(client.budget_snapshot()['budget_exposure_cny'],.00111)

    def test_interruption_cannot_reset_four_attempt_limit(self):
        self.interrupted(number=4);s.recover_interrupted(True)
        self.assertEqual(self.client().request(self.cell),'transport_failure')
        self.http.assert_not_called()
        self.assertFalse(r.engine.attempt_paths(self.cell['cell_id'],5)[0].exists())

    def test_mismatched_interruption_start_rejected(self):
        row,_=self.interrupted();Path(row['attempt_start_file']).write_text('{}')
        with self.assertRaisesRegex(ValueError,'start changed'):s.recover_interrupted(True)
        self.assertFalse(r.engine.attempt_paths(self.cell['cell_id'],1)[1].exists())

    def test_report_changes_only_budget_caption_and_adds_amendment_note(self):
        module=SimpleNamespace(OUT=self.root)
        original='scientific table: H1=synthetic\n占用¥1.00 / ¥25；unknown costs retained\n'
        def writer(result,excluded):
            with (module.OUT/'README.md').open('x') as stream:stream.write(original)
        s.amended_readme(writer,module,{},0)
        report=(self.root/'README.md').read_text()
        self.assertTrue(report.startswith(original.replace(' / ¥25；',' / ¥30；')))
        self.assertIn('AMENDMENT.md',report)
        with self.assertRaises(FileExistsError):s.amended_readme(writer,module,{},0)

    def test_launch_is_explicit_detached_and_rejects_existing_pid(self):
        with patch.object(s,'verify'),patch.object(s.os,'kill',side_effect=ProcessLookupError):
            self.assertEqual(s.start(True),0)
        command=self.launch.call_args.args[0]
        self.assertEqual(command[:3],['/usr/bin/nohup','/usr/bin/caffeinate','-dimsu'])
        self.assertIn('--resume-interrupted',command)
        self.assertTrue(self.launch.call_args.kwargs['start_new_session'])
        self.assertEqual((self.root/'run.pid').read_text().strip(),'123456789')
        with patch.object(s,'verify'),patch.object(s.os,'kill',return_value=None):
            with self.assertRaisesRegex(ValueError,'Recorded PID'):s.start(True)
        self.assertEqual(self.launch.call_count,1)
        self.http.assert_not_called()


if __name__=='__main__':unittest.main()
