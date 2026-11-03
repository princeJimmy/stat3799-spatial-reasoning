"""Synthetic continuation tests; every HTTP session is mocked, no credentials read."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import analysis_v2_resume_budget40 as resume

engine = resume.engine


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.text = json.dumps(body)

    def json(self):
        return self.body


class ResumeBudget40Tests(unittest.TestCase):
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
                          settled_known_microcny=0, uncertain_reserve_microcny=829760)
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
        self.save(engine.OUT / 'budget_stop.json', dict(budget_cny=30, old_stop_immutable=True))
        pending = cells[1123:]
        unfinished = [dict(cell_id=c['cell_id'], state='pending', attempts_started=int(i < 12))
                      for i, c in enumerate(pending)]
        self.save(engine.OUT / 'budget_stop_snapshot.json', dict(thinking_unfinished=unfinished,
                  thinking_unfinished_count=77, thinking_unfinished_previously_attempted=12, thinking_unstarted=65))
        for cell in pending[:12]:
            self.seed_attempts(cell, 1)
        terminals = {}
        for index, cell in enumerate(cells[:1123]):
            # Test indices987..999 are the13 frozen terminal test failures.
            path = engine.OUT / 'responses' / f"{cell['cell_id']}.json"
            self.save(path, dict(cell, status='transport_failure' if 987 <= index < 1000 else 'ok', answer='blue'))
            terminals[str(path)] = engine.sha(path)
        sources = [resume.WRAPPER, Path(engine.__file__).resolve(), engine.OUT / 'test_request_plan.json',
                   engine.OUT / 'thinking_request_plan.json', engine.OUT / 'input_provenance.json',
                   engine.OUT / 'budget_stop_snapshot.json', engine.OUT / 'budget_stop.json']
        sources += list((engine.OUT / 'attempt_starts').glob('*.json'))
        sources += list((engine.OUT / 'attempts').glob('*.json'))
        amendment = dict(approved=True, old_budget_cny=30, new_budget_cny=40,
                        authorization_text='提高到 ¥40，完成剩余 77 题', effective_scope=resume.SCOPE,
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
            self.assertEqual(context['summary']['authorized_cells'], 77)
            self.assertEqual(context['summary']['current_authorized_cell_states'], {'pending': 77})
            self.assertEqual(resume.status(context)['budget_cny'], 40)
        validate.assert_called_once_with('all')
        self.assertEqual(engine.BUDGET_MICROCNY, 30_000_000)

    def test_rejects_unapproved_limit_scope_hash_and_pending_changes(self):
        plans, pending, amendment = self.fixture()
        changes = [dict(approved=False), dict(new_budget_cny=41), dict(old_budget_cny=40),
                   dict(authorization_text='Go ahead'), dict(effective_scope='all cells'),
                   dict(wrapper_sha256='0' * 64), dict(pending_cells=amendment['pending_cells'][:-1])]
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
        start, attempt = engine.attempt_paths(cell['cell_id'], 2)
        record = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], attempt=2,
                      status='ok', budget_amendment_sha256=digest)
        self.save(start, record)
        self.save(attempt, record)
        self.save(engine.OUT / 'responses' / f"{cell['cell_id']}.json",
                  dict(cell, status='ok', answer='blue', budget_amendment_sha256=digest))
        with mock.patch.object(engine, 'validate', return_value={'valid': True}), mock.patch.object(
                engine, 'load_plans', return_value=plans):
            summary = resume.validate()
            self.assertEqual(summary['current_authorized_cell_states'], {'ok': 1, 'pending': 76})
            old_terminal = Path(next(iter(amendment['prior_terminal_responses'])))
            original = old_terminal.read_bytes()
            old_terminal.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'Prior terminal response hash mismatch'):
                resume.validate()
            old_terminal.write_bytes(original)
            self.assertTrue(resume.validate()['valid'])

    def test_reuses_original_request_payload_and_appends_attempt2_with_metadata(self):
        cell = self.cell()
        first_session = mock.Mock()
        first_session.post.return_value = FakeResponse(429, dict(error=dict(code='Throttling')))
        with mock.patch.object(engine.requests, 'Session', return_value=first_session):
            original = engine.Client('https://example.invalid', 'secret-key')
            with mock.patch.object(original.stop, 'wait', return_value=True):
                self.assertEqual(original.request(cell), 'not_started')
        request_path = engine.OUT / 'requests' / f"{cell['cell_id']}.json"
        request_hash = engine.sha(request_path)
        first_start, first_attempt = engine.attempt_paths(cell['cell_id'], 1)
        old_hashes = [engine.sha(first_start), engine.sha(first_attempt)]
        body = dict(id='continued', usage=dict(prompt_tokens=6000, completion_tokens=100),
                    choices=[dict(message=dict(content='blue', reasoning_content='reason secret-key retained'), finish_reason='stop')])
        continued_session = mock.Mock()
        continued_session.post.return_value = FakeResponse(200, body)
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session', return_value=continued_session):
            client = resume.Budget40Client('https://example.invalid', 'secret-key', 'a' * 64, {cell['cell_id']: cell})
            self.assertEqual(client.request(cell), 'ok')
            self.assertEqual(client.request(cell), 'ok')
            self.assertEqual(client.budget_snapshot()['budget_cny'], 40)
        self.assertEqual(continued_session.post.call_count, 1)
        self.assertEqual(engine.sha(request_path), request_hash)
        self.assertEqual([engine.sha(first_start), engine.sha(first_attempt)], old_hashes)
        for path in engine.attempt_paths(cell['cell_id'], 2):
            record = engine.read(path)
            self.assertEqual(record['budget_amendment_sha256'], 'a' * 64)
            self.assertEqual(record['attempt'], 2)
            self.assertEqual(record['budget_cny'], 40)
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
            client = resume.Budget40Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            self.assertEqual(client.request(cell), 'transport_failure')
            self.assertEqual(client.request(cell), 'transport_failure')
            with self.assertRaisesRegex(ValueError, 'four-attempt'):
                client.admit(cell, 5, 'forbidden')
        self.assertEqual(session.post.call_count, 1)
        self.assertEqual(len(list((engine.OUT / 'attempts').glob('*.json'))), 4)
        self.assertTrue(all(engine.sha(p) == digest for p, digest in old_hashes.items()))

    def test_budget40_stop_preserves_original_stop_and_reports40(self):
        cell = self.cell()
        self.save(engine.OUT / 'budget_stop.json', dict(budget_cny=30, immutable=True))
        old_hash = engine.sha(engine.OUT / 'budget_stop.json')
        session = mock.Mock()
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session', return_value=session):
            client = resume.Budget40Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            client.accounting['known'] = dict(original_reserve_microcny=39_900_000,
                settled_known_microcny=39_900_000, uncertain_reserve_microcny=0, inflight=False)
            client.reserved = 39_900_000
            self.assertEqual(client.request(cell), 'budget_stopped')
        session.post.assert_not_called()
        self.assertEqual(engine.sha(engine.OUT / 'budget_stop.json'), old_hash)
        self.assertEqual(engine.read(engine.OUT / 'budget40_stop.json')['budget_cny'], 40)
        self.assertEqual(engine.read(engine.OUT / 'budget_ledger.json')['budget_cny'], 40)
        self.assertFalse(engine.attempt_paths(cell['cell_id'], 1)[0].exists())

    def test_scope_guard_and_runtime_budget_context(self):
        cell = self.cell()
        other = self.cell(2)
        with self.assertRaisesRegex(RuntimeError, 'runtime context'):
            resume.Budget40Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
        with resume.amended_runtime_budget(), mock.patch.object(engine.requests, 'Session') as sessions:
            client = resume.Budget40Client('https://example.invalid', 'secret', 'a' * 64, {cell['cell_id']: cell})
            with self.assertRaisesRegex(ValueError, 'authorized77'):
                client.request(other)
            sessions.assert_not_called()
        self.assertEqual(engine.BUDGET_MICROCNY, 30_000_000)
        with self.assertRaises(ValueError):
            resume.run(max_jobs=78)


if __name__ == '__main__':
    unittest.main()
