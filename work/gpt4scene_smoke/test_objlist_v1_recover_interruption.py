import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import objlist_v1_recover_interruption as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.ex = recovery.ex
        self.patch(self.ex, 'OUT', self.out)
        self.patch(self.ex.engine, 'OUT', self.out)
        self.patch(recovery, 'assert_original_processes_absent', mock.Mock())
        self.patch(self.ex, 'validate', mock.Mock(return_value=dict(valid=True, api_called=False)))
        self.patch(recovery, 'EXPECTED_COUNTS', dict(ok=1, transport_failure=1,
                                                   unknown_dispatch=1, pending=1))
        self.patch(recovery, 'EXPECTED_STARTS', 1)
        self.patch(self.ex.engine.requests.Session, 'post', mock.Mock(side_effect=AssertionError('API forbidden')))
        self.cell = dict(cell_id=recovery.TARGET, cell_sha256=recovery.CELL_SHA256,
                         config='L1', stage='dev', phase='dev', scene_id='scene0050_00',
                         qid=579, input_tokens_upper=13461, reserved_cost_microcny=16021)
        self.cells = [self.cell] + [dict(self.cell, cell_id=f'fake_{kind}', cell_sha256=kind)
                                   for kind in ('ok', 'transport_failure', 'pending')]
        self.plan = dict(phase='dev', seed=0, variants=['L1'], cells=self.cells, source_sha256={})
        self.patch(self.ex, 'load_plans', mock.Mock(return_value=[self.plan]))
        self.put('dev_request_plan.json', self.plan)
        self.put('dev_request_plan.sha256.json', dict(sha256=self.ex.sha(self.out / 'dev_request_plan.json')))
        self.put('PAUSED.json', dict(paused=True))
        (self.out / 'RESUME_BLOCKED.md').write_text('paused test only')
        for cell in self.cells[1:3]:
            self.put(f"responses/{cell['cell_id']}.json",
                     dict(cell_sha256=cell['cell_sha256'], status=cell['cell_sha256']))
        self.start = dict(self.cell, attempt=2, started_at='original-start-time',
                          request_file=str(self.out / 'requests' / 'target.json'),
                          reserved_cost_cny=.016021, original_reserve_microcny=16021,
                          settled_known_microcny=0, uncertain_reserve_microcny=16021,
                          status='started', usage=None, raw_response=None)
        self.sp = self.out / 'attempt_starts' / f'{recovery.TARGET}_2.json'
        self.ap = self.out / 'attempts' / self.sp.name
        self.put(str(self.sp.relative_to(self.out)), self.start)
        self.patch(recovery, 'START_SHA256', self.ex.sha(self.sp))

    def patch(self, obj, attr, value):
        p = mock.patch.object(obj, attr, value)
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, obj):
        p = self.out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, sort_keys=True))

    def test_check_is_read_only_and_defaults_no_dispatch(self):
        old = {str(p): p.read_bytes() for p in self.out.rglob('*') if p.is_file()}
        checked = recovery.check_unresolved()
        self.assertFalse(checked['api_called'])
        self.assertEqual(old, {str(p): p.read_bytes() for p in self.out.rglob('*') if p.is_file()})
        self.ex.engine.requests.Session.post.assert_not_called()

    def test_recovery_preserves_budget_logs_and_never_retries(self):
        original = self.sp.read_bytes()
        recovery.freeze()
        audit = recovery.apply()
        self.assertEqual(audit['before']['starts'], audit['after']['starts'])
        self.assertEqual(audit['before']['uncertain_microcny'], audit['after']['uncertain_microcny'])
        self.assertEqual(audit['before']['known_microcny'], audit['after']['known_microcny'])
        self.assertEqual(audit['before']['exposure_microcny'], audit['after']['exposure_microcny'])
        self.assertEqual(audit['after']['counts'], dict(ok=1, transport_failure=2, pending=1))
        self.assertEqual(self.sp.read_bytes(), original)
        record = self.ex.read(self.ap)
        self.assertEqual(record['error_type'], 'LocalProcessInterrupted')
        self.assertEqual(record['remote_outcome'], 'unknown')
        self.assertIsNone(record['usage'])
        self.assertIsNone(record['http_status'])
        self.assertIsNone(record['raw_response'])
        self.assertNotIn('latency_seconds', record)
        self.assertFalse(record['retry_allowed'])
        self.assertEqual(record['uncertain_reserve_microcny'], 16021)
        self.assertEqual(self.ex.Client('', '').request(self.cell), 'transport_failure')
        self.ex.engine.requests.Session.post.assert_not_called()
        self.assertEqual(recovery.apply(), audit)

    def test_manifest_tamper_refused(self):
        recovery.freeze()
        path = recovery.manifest_path()
        path.write_text(path.read_text() + ' ')
        with self.assertRaisesRegex(RuntimeError, 'manifest missing or changed'):
            recovery.apply()
        self.assertFalse(self.ap.exists())

    def test_partial_freeze_recovers_only_matching_manifest(self):
        recovery.freeze()
        recovery.manifest_path().with_suffix('.sha256.json').unlink()
        self.assertTrue(recovery.freeze()['frozen'])
        self.assertEqual(recovery.verify()['target'], recovery.TARGET)

    def test_protected_start_tamper_refused(self):
        recovery.freeze()
        self.sp.write_text(self.sp.read_text() + ' ')
        with self.assertRaisesRegex(RuntimeError, 'Frozen recovery source changed'):
            recovery.apply()
        self.assertFalse(self.ap.exists())

    def test_new_code_hash_change_refused(self):
        recovery.freeze()
        original_sha = self.ex.sha
        source = self.ex.ROOT / recovery.CODE_NAMES[0]
        def changed(path):
            return 'changed' if Path(path) == source else original_sha(path)
        with mock.patch.object(self.ex, 'sha', side_effect=changed):
            with self.assertRaisesRegex(RuntimeError, 'Frozen recovery source changed'):
                recovery.apply()
        self.assertFalse(self.ap.exists())

    def test_existing_inconsistent_attempt_never_overwritten(self):
        recovery.freeze()
        self.put(str(self.ap.relative_to(self.out)), dict(self.start, status='transport_failure',
                                                        error_type='different', retry_allowed=False))
        old = self.ap.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'target attempt differs'):
            recovery.apply()
        self.assertEqual(self.ap.read_bytes(), old)

    def test_partial_attempt_write_can_finish_without_new_call(self):
        recovery.freeze()
        manifest = recovery.verify()
        record = recovery.local_record(manifest)
        self.ex.write(self.ap, record)
        self.assertEqual(self.ex.engine.state(self.cell), 'pending')
        audit = recovery.apply()
        self.assertEqual(audit['after']['counts']['transport_failure'], 2)
        self.assertEqual(self.ex.engine.state(self.cell), 'transport_failure')
        self.ex.engine.requests.Session.post.assert_not_called()

    def test_existing_inconsistent_response_never_overwritten(self):
        recovery.freeze()
        path = self.out / 'responses' / f'{recovery.TARGET}.json'
        self.put(str(path.relative_to(self.out)), dict(self.cell, status='transport_failure', answer='invented'))
        old = path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'target response differs'):
            recovery.apply()
        self.assertEqual(path.read_bytes(), old)

    def test_original_process_presence_or_unknown_permission_refused(self):
        # Exercise the real function despite the fixture's process check patch.
        with mock.patch.object(recovery.os, 'kill', side_effect=ProcessLookupError):
            self.original_process_check()
        with mock.patch.object(recovery.os, 'kill', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'still present'):
                self.original_process_check()
        with mock.patch.object(recovery.os, 'kill', side_effect=PermissionError):
            with self.assertRaisesRegex(RuntimeError, 'Cannot prove'):
                self.original_process_check()

    original_process_check = staticmethod(recovery.assert_original_processes_absent)


if __name__ == '__main__':
    unittest.main()
