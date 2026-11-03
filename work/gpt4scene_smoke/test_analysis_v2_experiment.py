"""Offline safety/protocol tests. Mock sessions never make network requests."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

import requests

import analysis_v2_experiment as experiment


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self.body = body
        self.text = json.dumps(body)

    def json(self):
        return self.body


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.out_patch = mock.patch.object(experiment, 'OUT', self.root / 'results/analysis_v2')
        self.out_patch.start()

    def tearDown(self):
        self.out_patch.stop()
        self.temporary.cleanup()

    def cell(self, thinking=False):
        image = self.root / 'cached.jpg'
        image.write_bytes(b'existing frozen resized bytes')
        generation = dict(experiment.GEN)
        if thinking:
            generation.update(enable_thinking=True)
        cell = dict(cell_id='dev_thinking_scene0001_00_1' if thinking else 'test_no_bev_scene0001_00_1',
                    config='thinking' if thinking else 'no_bev', stage='dev' if thinking else 'test',
                    phase='thinking' if thinking else 'test', scene_id='scene0001_00', qid=1,
                    images=[str(image)], image_sha256=[experiment.sha(image)],
                    prompt='What color?', generation=generation,
                    reserved_cost_microcny=experiment.reserve_microcny(generation))
        cell['cell_sha256'] = experiment.canonical_sha(cell)
        return cell

    def session(self, responses):
        session = mock.Mock()
        session.post.side_effect = responses
        return session

    def test_budget_accounts_for_separate_thinking_tokens(self):
        self.assertEqual(experiment.reserve_microcny(experiment.GEN), 10560)
        generation = dict(experiment.GEN, enable_thinking=True)
        self.assertEqual(experiment.reserve_microcny(generation), 829760)
        self.assertEqual(experiment.reserve_microcny(dict(generation, thinking_budget=None)), 829760)
        with self.assertRaises(ValueError):
            experiment.reserve_microcny(dict(generation, thinking_budget=4096))

    def test_thinking_requires_approval_before_reading_sources(self):
        with mock.patch.object(experiment, 'read', side_effect=AssertionError('No source read allowed')):
            with self.assertRaisesRegex(RuntimeError, 'thinking-approved'):
                experiment.freeze_phase('thinking', self.root / 'preregistration.md')

    def test_raw_reasoning_preserved_answer_separate_no_repeated_success(self):
        cell = self.cell(thinking=True)
        body = dict(id='response-one', usage=dict(prompt_tokens=6000, completion_tokens=201,
                    completion_tokens_details=dict(reasoning_tokens=199)), choices=[dict(
                    message=dict(content='blue', reasoning_content='private reasoning preserved verbatim'),
                    finish_reason='stop')])
        session = self.session([FakeResponse(200, body)])
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', 'runtime-secret')
            self.assertEqual(client.request(cell), 'ok')
            self.assertEqual(client.request(cell), 'ok')
        self.assertEqual(session.post.call_count, 1)
        response = experiment.read(experiment.OUT / 'responses' / (cell['cell_id'] + '.json'))
        attempt = experiment.read(experiment.attempt_paths(cell['cell_id'], 1)[1])
        self.assertEqual(response['answer'], 'blue')
        self.assertEqual(response['reasoning_content'], 'private reasoning preserved verbatim')
        self.assertEqual(attempt['response_json'], body)
        self.assertEqual(attempt['usage'], body['usage'])
        self.assertEqual(client.reserved, 8010)
        self.assertEqual(attempt['original_reserve_microcny'], 829760)
        self.assertEqual(attempt['settled_known_microcny'], 8010)
        self.assertEqual(attempt['uncertain_reserve_microcny'], 0)
        for path in experiment.OUT.rglob('*.json'):
            self.assertNotIn('runtime-secret', path.read_text())
        payload = json.loads(session.post.call_args.kwargs['data'])
        self.assertEqual(payload['max_tokens'], 256)
        self.assertNotIn('thinking_budget', payload)
        self.assertEqual(payload['enable_thinking'], True)
        self.assertEqual(payload['messages'][0]['content'][-1]['text'], cell['prompt'])

    def test_unknown_dispatch_blocks_without_session_or_second_start(self):
        cell = self.cell()
        started, _ = experiment.attempt_paths(cell['cell_id'], 1)
        experiment.write(started, dict(cell_sha256=cell['cell_sha256'], reserved_cost_microcny=10560))
        with mock.patch.object(experiment.requests, 'Session') as factory:
            client = experiment.Client('https://example.invalid', 'secret')
            self.assertEqual(client.request(cell), 'unknown_dispatch')
        factory.assert_not_called()
        self.assertEqual(client.reason, 'unknown_dispatch')
        self.assertEqual(len(list((experiment.OUT / 'attempt_starts').glob('*.json'))), 1)

    def test_account_error_stops_and_is_terminal_without_retry(self):
        cell = self.cell()
        session = self.session([FakeResponse(400, dict(error=dict(code='Arrearage')))])
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', 'secret')
            self.assertEqual(client.request(cell), 'transport_failure')
            self.assertEqual(client.request(cell), 'transport_failure')
        self.assertEqual(session.post.call_count, 1)
        self.assertEqual(client.reason, 'account_blocked')
        self.assertEqual(experiment.state(cell), 'transport_failure')

    def test_transport_retries_cap_at_four_and_preserve_each_attempt(self):
        cell = self.cell()
        session = self.session([requests.Timeout('not saved with secret context')] * 4)
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', 'secret')
            with mock.patch.object(client.stop, 'wait', return_value=False) as waiting:
                self.assertEqual(client.request(cell), 'transport_failure')
        self.assertEqual(session.post.call_count, 4)
        self.assertEqual([c.args[0] for c in waiting.call_args_list], [1, 2, 4])
        self.assertEqual(client.reserved, 4 * 10560)
        self.assertEqual(len(list((experiment.OUT / 'attempts').glob('*.json'))), 4)
        self.assertEqual(experiment.state(cell), 'transport_failure')

    def test_budget_stop_does_not_dispatch_or_create_attempt_start(self):
        cell = self.cell()
        session = self.session([])
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', 'secret')
            client.reserved = experiment.BUDGET_MICROCNY - 10559
            client.accounting['previous'] = dict(original_reserve_microcny=client.reserved,
                settled_known_microcny=client.reserved, uncertain_reserve_microcny=0, inflight=False)
            self.assertEqual(client.request(cell), 'budget_stopped')
        session.post.assert_not_called()
        self.assertFalse(experiment.attempt_paths(cell['cell_id'], 1)[0].exists())
        self.assertFalse(experiment.read(experiment.OUT / 'budget_stop.json')['dispatched'])

    def test_completed_attempt_assembles_response_without_dispatch(self):
        cell = self.cell()
        start, attempt = experiment.attempt_paths(cell['cell_id'], 1)
        experiment.write(start, dict(cell_sha256=cell['cell_sha256'], reserved_cost_microcny=10560))
        experiment.write(attempt, dict(status='ok', answer='blue', retry_allowed=False,
                                      usage=dict(prompt_tokens=6000, completion_tokens=1)))
        with mock.patch.object(experiment.requests, 'Session') as factory:
            self.assertEqual(experiment.Client('https://example.invalid', 'secret').request(cell), 'ok')
        factory.assert_not_called()
        self.assertEqual(experiment.state(cell), 'ok')

    def test_freeze_exact_ablation_inputs_and_detect_changed_source(self):
        base = self.root / 'results/baseline_v1'
        base.mkdir(parents=True)
        images = []
        frozen = {}
        for index in range(33):
            path = base / 'inputs' / f'P_{index}.jpg'
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(f'cached{index}'.encode())
            images.append(str(path))
            frozen[str(path.relative_to(base))] = experiment.sha(path)
        rows = [dict(scene_id='scene0001_00', qid=i, prompt=f'Question{i}?') for i in range(500)]
        cells = [dict(cell_id=f"P_scene0001_00_{r['qid']}", config='P', scene_id=r['scene_id'],
                      qid=r['qid'], prompt=r['prompt'] + ' Answer in a short English word or phrase. Do not answer using an object ID.',
                      question_type='其他问句', images=images, generation=dict(experiment.GEN)) for r in rows]
        files = {'eval_set.json': rows, 'input_manifest.json': {'scene0001_00': {'P': images}},
                 'frozen_hashes.json': frozen, 'config_P.json': dict(experiment.GEN),
                 'request_plan.json': dict(endpoint='https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions', cells=cells)}
        for name, value in files.items():
            (base / name).write_text(json.dumps(value))
        prereg = self.root / 'preregistration.md'
        prereg.write_text('Fixed pre-registration')
        dependency = self.root / 'scoring_dependency.py'
        dependency.write_text('Frozen scoring implementation')
        experiment.write(experiment.OUT / 'input_provenance.json',
                         dict(files={str(dependency): experiment.sha(dependency)}))
        with mock.patch.object(experiment, 'BASE', base), mock.patch.object(
                experiment, 'TEST_SHA256', experiment.sha(base / 'eval_set.json')):
            result = experiment.freeze_phase('test', prereg)
        self.assertEqual(result['planned'], 1000)
        plan = experiment.read(experiment.plan_path('test'))
        by = {c['config']: c for c in plan['cells']}
        self.assertEqual(by['no_bev']['images'], images[1:])
        self.assertEqual(by['frames16']['images'], [images[0], *experiment.select_frames(images[1:], 16)])
        self.assertEqual(by['frames16']['images'][1], images[1])
        self.assertEqual(by['frames16']['images'][-1], images[-1])
        self.assertTrue(all(c['generation'] == experiment.GEN for c in plan['cells']))
        self.assertEqual(experiment.validate('test')['cells'], 1000)
        (base / 'config_P.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Frozen source'):
            experiment.validate('test')
        (base / 'config_P.json').write_text(json.dumps(files['config_P.json']))
        dependency.write_text('Altered scoring implementation')
        with self.assertRaisesRegex(ValueError, 'provenance source mismatch'):
            experiment.validate('test')

    def next_cell(self, original, qid):
        cell = copy.deepcopy(original)
        cell['qid'] = qid
        cell['cell_id'] = f"{cell['stage']}_{cell['config']}_{cell['scene_id']}_{qid}"
        del cell['cell_sha256']
        cell['cell_sha256'] = experiment.canonical_sha(cell)
        return cell

    def test_success_settles_and_restart_uses_known_cost_not_original_upper(self):
        first = self.cell(thinking=True)
        second = self.next_cell(first, 2)
        body = dict(id='ok', usage=dict(prompt_tokens=6000, completion_tokens=100),
                    choices=[dict(message=dict(content='blue', reasoning_content='reasoning'), finish_reason='stop')])
        session = self.session([FakeResponse(200, body), FakeResponse(200, body)])
        with mock.patch.object(experiment, 'BUDGET_MICROCNY', 1_000_000), mock.patch.object(
                experiment.requests, 'Session', return_value=session):
            first_client = experiment.Client('https://example.invalid', 'secret')
            self.assertEqual(first_client.request(first), 'ok')
            self.assertEqual(first_client.reserved, 7000)
            restarted = experiment.Client('https://example.invalid', 'secret')
            self.assertEqual(restarted.reserved, 7000)
            self.assertEqual(restarted.request(second), 'ok')
            snapshot = restarted.budget_snapshot()
        self.assertEqual(session.post.call_count, 2)
        self.assertEqual(snapshot['budget_exposure_cny'], .014)
        self.assertEqual(snapshot['original_cumulative_reservation_cny'], 1.65952)
        self.assertEqual(snapshot['uncertain_reserve_cny'], 0)
        self.assertEqual(snapshot['inflight_attempts'], 0)

    def test_incomplete_usage_and_failed_cost_keep_upper_bounds_on_restart(self):
        cell = self.cell(thinking=True)
        for usage in [None, {}, dict(prompt_tokens=6000), dict(prompt_tokens=True, completion_tokens=1)]:
            self.assertEqual(experiment.settlement(dict(status='ok', usage=usage), 829760), (0, 829760))
        # Even reported partial failure usage cannot release its uncertainty bound.
        self.assertEqual(experiment.settlement(dict(status='transport_failure',
            usage=dict(prompt_tokens=6000, completion_tokens=100)), 829760), (7000, 822760))
        session = self.session([FakeResponse(400, dict(error=dict(code='BadRequest')))])
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', 'secret')
            self.assertEqual(client.request(cell), 'transport_failure')
        restarted = experiment.Client('https://example.invalid', 'secret')
        self.assertEqual(restarted.reserved, 829760)
        self.assertEqual(restarted.budget_snapshot()['inflight_attempts'], 0)
        self.assertEqual(restarted.budget_snapshot()['uncertain_reserve_cny'], .82976)

    def test_inflight_reserve_waits_then_settlement_releases_for_next_call(self):
        first = self.cell(thinking=True)
        second = self.next_cell(first, 2)
        done = threading.Event()
        started = threading.Event()
        result = []
        with mock.patch.object(experiment, 'BUDGET_MICROCNY', 1_000_000):
            client = experiment.Client('https://example.invalid', 'secret')
            first_record = client.admit(first, 1, 'request-one')
            self.assertEqual(client.budget_snapshot()['inflight_worst_case_cny'], .82976)

            def waiter():
                started.set()
                result.append(client.admit(second, 1, 'request-two'))
                done.set()

            thread = threading.Thread(target=waiter)
            thread.start()
            self.assertTrue(started.wait(1))
            self.assertFalse(done.wait(.05))
            first_record.update(status='ok', usage=dict(prompt_tokens=6000, completion_tokens=100))
            client.settle(first, 1, first_record)
            self.assertTrue(done.wait(2))
            thread.join(2)
            self.assertIsNotNone(result[0])
            self.assertEqual(client.reserved, 836760)
            self.assertEqual(client.budget_snapshot()['inflight_attempts'], 1)
            second_record = result[0]
            second_record.update(status='ok', usage=dict(prompt_tokens=6000, completion_tokens=100))
            client.settle(second, 1, second_record)
            self.assertEqual(client.reserved, 14000)

    def test_account_stop_wakes_budget_waiter_without_new_dispatch(self):
        first = self.cell(thinking=True)
        second = self.next_cell(first, 2)
        done = threading.Event()
        result = []
        with mock.patch.object(experiment, 'BUDGET_MICROCNY', 1_000_000):
            client = experiment.Client('https://example.invalid', 'secret')
            first_record = client.admit(first, 1, 'request-one')

            def waiter():
                result.append(client.admit(second, 1, 'request-two'))
                done.set()

            thread = threading.Thread(target=waiter)
            thread.start()
            self.assertFalse(done.wait(.05))
            client.halt('account_blocked')
            self.assertTrue(done.wait(2))
            thread.join(2)
            self.assertIsNone(result[0])
            self.assertFalse(experiment.attempt_paths(second['cell_id'], 1)[0].exists())
            first_record.update(status='transport_failure', usage=None)
            client.settle(first, 1, first_record)
            self.assertEqual(client.reserved, 829760)
            self.assertEqual(client.budget_snapshot()['inflight_attempts'], 0)
            self.assertEqual(client.reason, 'account_blocked')

    def test_exact_api_key_redaction_keeps_other_reasoning_and_fields(self):
        cell = self.cell(thinking=True)
        secret = 'actual-runtime-key-123'
        body = dict(id='response-safe', usage=dict(prompt_tokens=6000, completion_tokens=100),
                    choices=[dict(message=dict(content='blue', reasoning_content=f'First reason. Key={secret}. Last reason.'),
                                  finish_reason='stop')],
                    debug=dict(echo=[secret, 'unrelated-token-retained']))
        session = self.session([FakeResponse(200, body)])
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', secret)
            self.assertEqual(client.request(cell), 'ok')
        for path in experiment.OUT.rglob('*.json'):
            self.assertNotIn(secret, path.read_text())
        attempt = experiment.read(experiment.attempt_paths(cell['cell_id'], 1)[1])
        self.assertEqual(attempt['response_json']['debug']['echo'], ['[REDACTED]', 'unrelated-token-retained'])
        self.assertEqual(attempt['reasoning_content'], 'First reason. Key=[REDACTED]. Last reason.')
        self.assertTrue(attempt['exact_api_key_redacted'])
        self.assertEqual(attempt['usage'], body['usage'])

    def test_exception_message_redacts_only_actual_key(self):
        cell = self.cell()
        secret = 'actual-runtime-key-123'
        error = requests.Timeout(f'Connection failure {secret}; other details stay')
        session = self.session([error] * 4)
        with mock.patch.object(experiment.requests, 'Session', return_value=session):
            client = experiment.Client('https://example.invalid', secret)
            with mock.patch.object(client.stop, 'wait', return_value=False):
                self.assertEqual(client.request(cell), 'transport_failure')
        attempt = experiment.read(experiment.attempt_paths(cell['cell_id'], 1)[1])
        self.assertEqual(attempt['error_message'], 'Connection failure [REDACTED]; other details stay')
        for path in experiment.OUT.rglob('*.json'):
            self.assertNotIn(secret, path.read_text())


if __name__ == '__main__':
    unittest.main()
