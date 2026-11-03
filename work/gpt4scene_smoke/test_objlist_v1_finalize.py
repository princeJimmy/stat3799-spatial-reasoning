import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import objlist_v1_finalize as f


class FinalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.root = self.repo / 'work/gpt4scene_smoke'
        self.out = self.root / 'results/objlist_v1'
        self.out.mkdir(parents=True)
        for name, value in [('REPO', self.repo), ('ROOT', self.root), ('OUT', self.out),
                            ('DIR', self.out / 'finalization_20261103')]:
            patch = mock.patch.object(f, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for name in f.CODE:
            (self.root / name).write_text('new code ' + name)

    def put(self, name, value='result'):
        path = self.out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def test_incomplete_refuses_before_git_or_reference_access(self):
        f.freeze()
        with mock.patch.object(f, 'git') as git, mock.patch.object(f.ex, 'validate') as validate:
            with self.assertRaisesRegex(RuntimeError, 'not ready'):
                f.check()
            git.assert_not_called()
            validate.assert_not_called()

    def test_candidates_allow_only_new_code_and_results_excluding_sensitive_caches(self):
        self.put('keep.json')
        for name in ('.env.mainland', '.env.example', '.runner.lock', '.experiment.lock',
                     'deps/large.jar', '__pycache__/mod.pyc', 'a.tmp', 'a.tmp.123',
                     'nested/.env/secret', 'finalization_20261103/PUSH_STATUS.json'):
            self.put(name)
        (self.root / 'old.py').write_text('old')
        (self.root / '.env.example').write_text('untouched')
        candidates = f.candidates()
        self.assertEqual(len(candidates), len(f.CODE) + 1)
        self.assertIn('work/gpt4scene_smoke/results/objlist_v1/keep.json', candidates)

    def test_secret_detection_does_not_echo_secret(self):
        secret = 'test-exact-runtime-key-DO-NOT-ECHO'
        self.put('unsafe.txt', secret)
        with self.assertRaisesRegex(RuntimeError, 'Secret detected') as error:
            f.scan_secrets(f.candidates(), [secret])
        self.assertNotIn(secret, str(error.exception))

    def test_candidate_hash_drift_refuses(self):
        p = self.put('safe.json')
        files = f.candidates()
        p.write_text('changed')
        with self.assertRaisesRegex(RuntimeError, 'changed after review'):
            f.verify_candidates(files)

    def test_non_main_refuses(self):
        with mock.patch.object(f, 'git', return_value='analysis-v2') as git:
            with self.assertRaisesRegex(RuntimeError, 'requires main'):
                f.check_branch_and_index()
            self.assertEqual(git.call_count, 1)

    def test_existing_staged_file_refuses(self):
        with mock.patch.object(f, 'git', side_effect=['main', f.REMOTE, 'unrelated.txt\0']):
            with self.assertRaisesRegex(RuntimeError, 'Preexisting staged'):
                f.check_branch_and_index()

    def test_new_helper_hash_drift_refuses(self):
        f.freeze()
        f.verify_self()
        (self.root / f.SELF_CODE[0]).write_text('modified')
        with self.assertRaisesRegex(RuntimeError, 'source changed'):
            f.verify_self()

    def test_symlink_refuses(self):
        target = self.repo / 'external.txt'
        target.write_text('external')
        (self.out / 'link.txt').symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, 'symlink'):
            f.candidates()

    def test_publish_incomplete_never_reads_key_or_writes_git(self):
        f.freeze()
        with mock.patch.object(f.ex.engine, 'runner_lock') as lock, \
                mock.patch.object(f.ex.engine, 'read_runtime_config') as credentials, \
                mock.patch.object(f, 'git', side_effect=['main', f.REMOTE]) as git:
            with self.assertRaisesRegex(RuntimeError, 'not ready'):
                f.publish(self.root / '.env.mainland')
            credentials.assert_not_called()
            self.assertTrue(all(c.args[0] in ('branch', 'remote') for c in git.call_args_list))

    def test_completed_marker_does_not_bypass_remote_identity(self):
        f.freeze()
        self.put('finalization_20261103/PUSH_STATUS.json', json.dumps(dict(commit='saved')))
        with mock.patch.object(f, 'git', side_effect=['main', 'https://example.invalid/wrong.git']) as git:
            with self.assertRaisesRegex(RuntimeError, 'Unexpected origin'):
                f.publish(self.root / '.env.mainland')
            self.assertEqual(git.call_count, 2)

    def test_interruption_hash_and_no_replay(self):
        attempt = self.put('attempts/target_2.json', 'local interrupted')
        response = self.put('responses/target.json', 'unknown remote')
        self.put('recovery_20261103/applied.json', json.dumps(dict(
            target='target', attempt=2, appended_attempt_sha256=f.sha(attempt),
            appended_response_sha256=f.sha(response))))
        f.verify_interruption()
        response.write_text('changed')
        with self.assertRaisesRegex(RuntimeError, 'changed or was replayed'):
            f.verify_interruption()
        response.write_text('unknown remote')
        self.put('attempt_starts/target_3.json')
        with self.assertRaisesRegex(RuntimeError, 'changed or was replayed'):
            f.verify_interruption()

    def test_fake_publication_only_allowlist_and_idempotent(self):
        f.freeze()
        self.put('README.md', 'first\nsecond\nthird\nfourth\n')
        head = ['old']
        staged = []
        calls = []
        def fake_git(*args, binary=False):
            calls.append(args)
            if args[0] == 'branch': return 'main'
            if args[:2] == ('remote', 'get-url'): return f.REMOTE
            if args[:3] == ('diff', '--cached', '--name-only'): return '\0'.join(staged)
            if args[0] == 'rev-parse': return head[0] if args[1] == 'HEAD' else 'old'
            if args[0] == 'add': staged.extend(args[2:]); return ''
            if args[0] == 'show': return (self.repo / args[1][1:]).read_bytes()
            if args[0] == 'commit': head[0] = 'new'; staged.clear(); return ''
            if args[0] == 'ls-remote': return 'new\trefs/heads/main'
            if args[0] in ('fetch', 'push'): return ''
            raise AssertionError(args)
        with mock.patch.object(f, 'completion', return_value=dict(selected='L3')), \
                mock.patch.object(f.ex.engine, 'runner_lock'), \
                mock.patch.object(f.ex.engine, 'read_runtime_config', return_value={'DASHSCOPE_API_KEY': 'unprinted'}), \
                mock.patch.object(f.ex, 'validate'), mock.patch.object(f.recovery, 'verify'), \
                mock.patch.object(f, 'git', side_effect=fake_git):
            result = f.publish(self.root / '.env.mainland')
            self.assertTrue(result['pushed'])
            self.assertEqual(result['commit'], 'new')
            self.assertEqual(result['readme_first_half'], 'first\nsecond')
            self.assertEqual(f.publish(self.root / '.env.mainland'), result)
        self.assertEqual(sum(c[0] == 'commit' for c in calls), 1)
        self.assertEqual(sum(c[0] == 'push' for c in calls), 1)
        self.assertFalse(any('--force' in c for c in calls))
        allowed = set(f.candidates())
        self.assertTrue(all(path in allowed for c in calls if c[0] == 'add' for path in c[2:]))


if __name__ == '__main__':
    unittest.main()
