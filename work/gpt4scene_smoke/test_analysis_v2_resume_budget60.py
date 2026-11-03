"""Synthetic continuation tests; every HTTP session is mocked, no credentials read."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import analysis_v2_resume_budget60 as resume

engine = resume.engine


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.text = json.dumps(body)

    def json(self):
        return self.body


class ResumeBudget60Tests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.patch_out = mock.patch.object(engine, 'OUT', self.root / 'results/analysis_v2')
        self.patch_out.start()
        self.addCleanup(self.patch_out.stop)
        self.addCleanup(self.temporary.cleanup)

    def save(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def cell(self, qid=1):
        image = self.root / 'cached.jpg'
        image.write_bytes(b'frozen cached image')
        cell = dict(cell_id=f'dev_thinking_scene0001_00_{qid}', config='thinking', phase='thinking',
                    stage='dev', scene_id='scene0001_00', qid=qid, prompt='What color?',
                    question_type='颜色', images=[str(image)], image_sha256=[engine.sha(image)],
                    generation=dict(engine.GEN, enable_thinking=True), reserved_cost_microcny=829760)
        cell['cell_sha256'] = engine.canonical_sha(cell)
        return cell

    def seed_attempts(self, cell, count):
        for number in range(1, count + 1):
            start, completed = engine.attempt_paths(cell['cell_id'], number)
            record = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], attempt=number,
                          reserved_cost_microcny=829760, original_reserve_microcny=829760,
                          settled_known_microcny=0, uncertain_reserve_microcny=829760,
                          budget_cny=60, budget_amendment_sha256='a' * 64)
            self.save(start, dict(record, status='started'))
            self.save(completed, dict(record, status='transport_failure', retry_allowed=True, usage=None))

    def fixture(self):
        cells = []
        for index in range(1200):
            test = index < 1000
            config = ('no_bev' if index < 500 else 'frames16') if test else 'thinking'
            cell = dict(cell_id=f"{'test' if test else 'dev'}_{config}_scene_{index}",
                        phase='test' if test else 'thinking', stage='test' if test else 'dev',
                        config=config, scene_id='scene', qid=index,
                        generation=dict(engine.GEN, enable_thinking=not test),
                        reserved_cost_microcny=10560 if test else 829760)
            cell['cell_sha256'] = engine.canonical_sha(cell)
            cells.append(cell)
        plans = [dict(phase=phase, endpoint='https://example.invalid',
                      cells=[c for c in cells if c['phase'] == phase]) for phase in ('test', 'thinking')]
        for plan in plans:
            self.save(engine.OUT / f"{plan['phase']}_request_plan.json", plan)
        self.save(engine.OUT / 'input_provenance.json', dict(files={'frozen': 'fixture'}))
        self.save(engine.OUT / 'budget40_stop.json', dict(budget_cny=40, old_stop_immutable=True))
        pending = cells[1137:]
        unfinished = [dict(cell_id=c['cell_id'], state='pending', attempts_started=0)
                      for i, c in enumerate(pending)]
        self.save(engine.OUT / 'budget40_stop_snapshot.json', dict(thinking_unfinished=unfinished,
                  thinking_unfinished_count=63, thinking_unfinished_previously_attempted=0, thinking_unstarted=63))
        terminals = {}
        for index, cell in enumerate(cells[:1137]):
            # Test indices987..999 are the13 frozen terminal test failures.
            path = engine.OUT / 'responses' / f"{cell['cell_id']}.json"
            self.save(path, dict(cell, status='transport_failure' if 987 <= index < 1000 or index == 1136 else 'ok', answer='blue'))
            terminals[str(path)] = engine.sha(path)
        sources = [resume.WRAPPER, Path(engine.__file__).resolve(), engine.OUT / 'test_request_plan.json',
                   engine.OUT / 'thinking_request_plan.json', engine.OUT / 'input_provenance.json',
                   engine.OUT / 'budget40_stop_snapshot.json', engine.OUT / 'budget40_stop.json']
        sources += list((engine.OUT / 'attempt_starts').glob('*.json'))
        sources += list((engine.OUT / 'attempts').glob('*.json'))
        amendment = dict(approved=True, old_budget_cny=40, new_budget_cny=60,
                        authorization_text='提高到 ¥60，仅续跑剩余63题', effective_scope=resume.SCOPE,
                        wrapper_file=str(resume.WRAPPER), wrapper_sha256=engine.sha(resume.WRAPPER),
                        files={str(p): engine.sha(p) for p in sources}, prior_terminal_responses=terminals,
                        pending_cells=[dict(cell_id=c['cell_id'], cell_sha256=c['cell_sha256']) for c in pending])
        self.write_amendment(amendment)
        return plans, pending, amendment

    def write_amendment(self, amendment):
        self.save(resume.amendment_path(), amendment)
        self.save(resume.checksum_path(), dict(file=resume.amendment_path().name,
                                             sha256=engine.sha(resume.amendment_path())))

    def test_amendment_validates_and_original_engine_called_read_only(self):
        plans, pending, amendment = self.fixture()
        with mock.patch.object(engine, 'validate', return_value={'valid': True}) as validate, mock.patch.object(
                engine, 'load_plans', return_value=plans), mock.patch.object(
                engine, 'read_runtime_config', side_effect=AssertionError('No credential reads')):
            context = resume.load_and_validate()
            self.assertEqual(context['summary']['authorized_cells'], 63)
            self.assertEqual(context['summary']['current_authorized_cell_states'], {'pending': 63})
            self.assertEqual(resume.status(context)['budget_cny'], 60)
        validate.assert_called_once_with('all')
        self.assertEqual(engine.BUDGET_MICROCNY, 30_000_000)

    def test_rejects_unapproved_limit_scope_hash_and_pending_changes(self):
        plans, pending, amendment = self.fixture()
        changes = [dict(approved=False), dict(new_budget_cny=61), dict(old_budget_cny=30),
                   dict(authorization_text='Go ahead'), dict(effective_scope='all cells'),
                   dict(wrapper_sha256='0' * 64), dict(pending_cells=amendment['pending_cells'][:-1]),
                   dict(pending_cells=list(reversed(amendment['pending_cells'])))]
        with mock.patch.object(engine, 'validate', return_value={'valid': True}), mock.patch.object(
                engine, 'load_plans', return_value=plans):
            for change in changes:
                with self.subTest(change=list(change)):
                    edited = copy.deepcopy(amendment)
                    edited.update(change)
                    self.write_amendment(edited)
                    with self.assertRaises(ValueError):
                        resume.validate()

    def test_validate_after_authorized_completion_and_protect_prior_terminal(self):
        plans, pending, amendment = self.fixture()
        cell = pending[0]
        digest = engine.sha(resume.amendment_path())
        start, attempt = engine.attempt_paths(cell['cell_id'], 1)
        record = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], attempt=1,
                      status='ok', budget_amendment_sha256=digest)
        self.save(start, record)
        self.save(attempt, record)
        self.save(engine.OUT / 'responses' / f"{cell['cell_id']}.json",
                  dict(cell, status='ok', answer='blue', budget_amendment_sha256=digest))
        with mock.patch.object(engine, 'validate', return_value={'valid': True}), mock.patch.object(
                engine, 'load_plans', return_value=plans):
            summary = resume.validate()
            self.assertEqual(summary['current_authorized_cell_states'], {'ok': 1, 'pending': 62})
            old_terminal = Path(next(iter(amendment['prior_terminal_responses'])))
            original = old_terminal.read_bytes()
            old_terminal.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'Prior terminal response hash mismatch'):
                resume.validate()
            old_terminal.write_bytes(original)
            self.assertTrue(resume.validate()['valid'])

    def test_reuses_constructed_request_without_dispatch_and_adds_metadata_only_to_new_logs(self):
        cell = self.cell()
        request_path = engine.OUT / 'requests' / f"{cell['cell_id']}.json"
        content = [{'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' +
                    engine.base64.b64encode(Path(cell['images'][0]).read_bytes()).decode('ascii')}},
                   {'type': 'text', 'text': cell['prompt']}]
        raw = json.dumps(dict(cell['generation'], messages=[dict(role='user', content=content)]),
                         ensure_ascii=False).encode('utf-8')
        self.save(request_path, dict(cell, endpoint='https://example.invalid',
                  request_body_sha256=engine.hashlib.sha256(raw).hexdigest(), request_bytes=len(raw),
                  content_order='images then text'))
        request_hash = engine.sha(request_path)
        self.assertFalse(engine.attempt_paths(cell['cell_id'], 1)[0].exists())
        body = dict(id='continued', usage=dict(prompt_tokens=6000, completion_tokens=100),
                    choices=[dict(message=dict(content='blue', reasoning_content='reason secret-key retained'), finish_reason='stop')])
        continued_session = mock.Mock()
        continued_session.post.return_value = FakeResponse(200, body)
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session', return_value=continued_session):
            client = resume.Budget60Client('https://example.invalid', 'secret-key', 'a' * 64, {cell['cell_id']: cell})
            self.assertEqual(client.request(cell), 'ok')
            self.assertEqual(client.request(cell), 'ok')
            self.assertEqual(client.budget_snapshot()['budget_cny'], 60)
        self.assertEqual(continued_session.post.call_count, 1)
        self.assertEqual(engine.sha(request_path), request_hash)
        for path in engine.attempt_paths(cell['cell_id'], 1):
            record = engine.read(path)
            self.assertEqual(record['budget_amendment_sha256'], 'a' * 64)
            self.assertEqual(record['attempt'], 1)
            self.assertEqual(record['budget_cny'], 60)
        payload = json.loads(continued_session.post.call_args.kwargs['data'])
        self.assertNotIn('budget_amendment_sha256', payload)
        self.assertNotIn('thinking_budget', payload)
        self.assertEqual(payload['enable_thinking'], True)
        self.assertEqual(payload['max_tokens'], 256)
        response = engine.read(engine.OUT / 'responses' / f"{cell['cell_id']}.json")
        self.assertEqual(response['budget_amendment_sha256'], 'a' * 64)
        self.assertEqual(response['reasoning_content'], 'reason [REDACTED] retained')
        self.assertEqual(engine.BUDGET_MICROCNY, 30_000_000)

    def test_cumulative_four_attempts_never_restart_from_one(self):
        cell = self.cell()
        self.seed_attempts(cell, 3)
        old_hashes = {p: engine.sha(p) for folder in ('attempt_starts', 'attempts')
                      for p in (engine.OUT / folder).glob('*.json')}
        session = mock.Mock()
        session.post.return_value = FakeResponse(429, dict(error=dict(code='Throttling')))
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session', return_value=session):
            client = resume.Budget60Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            self.assertEqual(client.request(cell), 'transport_failure')
            self.assertEqual(client.request(cell), 'transport_failure')
            with self.assertRaisesRegex(ValueError, 'four-attempt'):
                client.admit(cell, 5, 'forbidden')
        self.assertEqual(session.post.call_count, 1)
        self.assertEqual(len(list((engine.OUT / 'attempts').glob('*.json'))), 4)
        self.assertTrue(all(engine.sha(p) == digest for p, digest in old_hashes.items()))

    def test_budget60_stop_preserves_both_prior_stop_files_and_reports60(self):
        cell = self.cell()
        self.save(engine.OUT / 'budget_stop.json', dict(budget_cny=30, immutable=True))
        self.save(engine.OUT / 'budget40_stop.json', dict(budget_cny=40, immutable=True))
        old_hashes = {p: engine.sha(p) for p in (engine.OUT / 'budget_stop.json', engine.OUT / 'budget40_stop.json')}
        session = mock.Mock()
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session', return_value=session):
            client = resume.Budget60Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            client.accounting['known'] = dict(original_reserve_microcny=59_900_000,
                settled_known_microcny=59_900_000, uncertain_reserve_microcny=0, inflight=False)
            client.reserved = 59_900_000
            self.assertEqual(client.request(cell), 'budget_stopped')
        session.post.assert_not_called()
        self.assertTrue(all(engine.sha(p) == digest for p, digest in old_hashes.items()))
        self.assertEqual(engine.read(engine.OUT / 'budget60_stop.json')['budget_cny'], 60)
        self.assertEqual(engine.read(engine.OUT / 'budget_ledger.json')['budget_cny'], 60)
        self.assertFalse(engine.attempt_paths(cell['cell_id'], 1)[0].exists())

    def test_scope_guard_and_runtime_budget_context(self):
        cell = self.cell()
        other = self.cell(2)
        with self.assertRaisesRegex(RuntimeError, 'runtime context'):
            resume.Budget60Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session') as sessions:
            client = resume.Budget60Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            with self.assertRaisesRegex(ValueError, 'authorized63'):
                client.request(other)
            sessions.assert_not_called()
        self.assertEqual(engine.BUDGET_MICROCNY, 30_000_000)
        with self.assertRaises(ValueError):
            resume.run(max_jobs=64)

    def test_new_attempts_cannot_use_prior40_amendment_tag_or_unknown_dispatch(self):
        plans, pending, amendment = self.fixture()
        cell = pending[0]
        start, attempt = engine.attempt_paths(cell['cell_id'], 1)
        stale = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], attempt=1,
                     status='transport_failure', retry_allowed=True, budget_amendment_sha256='old40')
        self.save(start, stale)
        self.save(attempt, stale)
        with mock.patch.object(engine, 'validate', return_value={'valid': True}), mock.patch.object(
                engine, 'load_plans', return_value=plans):
            with self.assertRaisesRegex(ValueError, 'exact amendment'):
                resume.validate()
            attempt.unlink()
            with self.assertRaisesRegex(ValueError, 'Unknown or inconsistent'):
                resume.validate()

    def test_preserves_exactly_one_prior_dev_failure(self):
        plans, pending, amendment = self.fixture()
        # Swap failure status while preserving aggregate1123ok/14fail: disallowed
        # because it would lose the original dev failure and create a14th test failure.
        response_dir = engine.OUT / 'responses'
        dev_path = response_dir / 'dev_thinking_scene_1136.json'
        test_path = response_dir / 'test_no_bev_scene_1.json'
        for path, status in ((dev_path, 'ok'), (test_path, 'transport_failure')):
            response = engine.read(path)
            response['status'] = status
            self.save(path, response)
            amendment['prior_terminal_responses'][str(path)] = engine.sha(path)
        self.write_amendment(amendment)
        with mock.patch.object(engine, 'validate', return_value={'valid': True}), mock.patch.object(
                engine, 'load_plans', return_value=plans):
            with self.assertRaisesRegex(ValueError, '13 test failures and1 devthinking'):
                resume.validate()


if __name__ == '__main__':
    unittest.main()
