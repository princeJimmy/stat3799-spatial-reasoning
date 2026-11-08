import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import vsi_objlist_v1_amended as a
import vsi_objlist_v1_amended_analysis as report
import vsi_objlist_v1_inputs as i
import vsi_objlist_v1_runtime as r


def cell(n=1, arm='RL', model='q3'):
    return dict(cell_id=f'stage1_{model}_{arm}_fake_{n}', cell_sha256=f'hash{n}{arm}{model}',
        stage='stage1', phase='stage1', config=f'{model}_{arm}', qid=n, scene_id='fake',
        images=[], image_sha256=[], prompt='Fixed prompt', generation=dict(i.MODELS[model]),
        reserved_cost_microcny=10000)


class AmendedRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patchers = [patch.object(a, 'PRIVATE', self.root), patch.object(r.engine, 'OUT', self.root),
            patch.object(r.base, 'PRIVATE', self.root), patch.object(r, 'PRIVATE', self.root),
            patch.object(r.engine, 'BUDGET_MICROCNY', 48_000_000), patch.object(r.engine, 'write', a.write)]
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in reversed(self.patchers):
            p.stop()
        self.tmp.cleanup()

    def client(self):
        return a.Client('https://example.invalid', 'test-not-real-key', r.FrozenGuard({}))

    def test_mixed_queue_grouping_preserves_cells_and_skips_completed(self):
        cells = []
        for q in (1, 2, 3):
            for model, arm in i.ORDER1 + i.ORDER2:
                c = cell(q, arm, model)
                c['phase'] = 'stage2' if arm == 'ML' else 'stage1'
                cells.append(c)
        def state(c):
            return 'ok' if c['qid'] == 1 and c['phase'] == 'stage1' else 'pending'
        queue = a.ordered_pending(cells, state)
        self.assertEqual(list(dict.fromkeys(c['qid'] for c in queue)), [2, 3, 1])
        self.assertEqual(len(queue), 14)
        self.assertEqual(queue[:6], cells[6:12])
        self.assertEqual([c['phase'] for c in queue[-2:]], ['stage2', 'stage2'])
        self.assertTrue(all(any(c is old for old in cells) for c in queue))

    def test_retry_existing_failure_number_and_budget_are_preserved(self):
        c = cell()
        first = self.client()
        start = first.admit(c, 1, self.root / 'requests/x.json')
        failure = dict(start, status='transport_failure', http_status=None, usage=None,
                       response_json=None, retry_allowed=True, error_type='ConnectionError')
        first.settle(c, 1, failure)
        old_start = r.engine.attempt_paths(c['cell_id'], 1)[0].read_bytes()
        old_failure = r.engine.attempt_paths(c['cell_id'], 1)[1].read_bytes()
        body = dict(model=i.MODELS['q3']['model'], usage=dict(prompt_tokens=100, completion_tokens=1),
            choices=[dict(message=dict(content='2', reasoning_content=''), finish_reason='stop')])
        class Response:
            status_code = 200
            text = json.dumps(body)
            def json(self):
                return body
        second = self.client()
        with patch.object(r.engine.requests, 'Session') as session:
            session.return_value.post.return_value = Response()
            self.assertEqual(second.request(c), 'ok')
            self.assertEqual(second.request(c), 'ok')
            self.assertEqual(session.return_value.post.call_count, 1)
        self.assertEqual(r.engine.attempt_paths(c['cell_id'], 1)[0].read_bytes(), old_start)
        self.assertEqual(r.engine.attempt_paths(c['cell_id'], 1)[1].read_bytes(), old_failure)
        self.assertTrue(r.engine.attempt_paths(c['cell_id'], 2)[1].exists())
        ledger = second.budget_snapshot()
        self.assertEqual(ledger['budget_cny'], 48)
        self.assertEqual(ledger['known_settled_cny'], .00011)
        self.assertEqual(ledger['uncertain_reserve_cny'], .01)
        self.assertEqual(ledger['budget_exposure_cny'], .01011)

    def test_six_slots_and_three_429s_reduce_to_four_persistently(self):
        client = self.client()
        self.assertEqual(client.limit, 6)
        for n in range(1, 4):
            c = cell(n)
            record = client.admit(c, 1, self.root / f'requests/{n}.json')
            client.settle(c, 1, dict(record, status='transport_failure', http_status=429, usage=None, response_json={}))
            self.assertEqual(client.limit, 6 if n < 3 else 4)
        self.assertEqual(self.client().limit, 4)
        self.assertEqual(len(list((self.root / 'amended_rate_events').glob('*.json'))), 3)

    def test_actual_parallel_dispatch_never_exceeds_six(self):
        client = self.client()
        lock = threading.Lock()
        occupancy = dict(active=0, peak=0)
        body = dict(model=i.MODELS['q3']['model'], usage=dict(prompt_tokens=100, completion_tokens=1),
            choices=[dict(message=dict(content='2'), finish_reason='stop')])
        class Response:
            status_code = 200
            text = json.dumps(body)
            def json(self):
                return body
        class Session:
            def post(self, *args, **kwargs):
                with lock:
                    occupancy['active'] += 1
                    occupancy['peak'] = max(occupancy['peak'], occupancy['active'])
                time.sleep(.06)
                with lock:
                    occupancy['active'] -= 1
                return Response()
            def close(self):
                pass
        with patch.object(r.engine.requests, 'Session', Session), ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(client.request, [cell(q) for q in range(12)]))
        self.assertEqual(results, ['ok'] * 12)
        self.assertEqual(occupancy['peak'], 6)

    def test_hard_budget_stops_before_dispatch(self):
        with patch.object(r.engine, 'BUDGET_MICROCNY', 9999), patch.object(r.engine.requests, 'Session') as session:
            self.assertEqual(self.client().request(cell()), 'budget_stopped')
            session.return_value.post.assert_not_called()

    def test_reference_scoring_stays_closed(self):
        with patch.object(a, 'load_queue'), patch.object(i, 'OUT', self.root):
            with self.assertRaisesRegex(ValueError, 'All formal cells'):
                report.analyze()

    def test_report_changes_only_budget_label_and_adds_disclosure(self):
        source = 'scores unchanged\n预算占用¥42.000000/¥38。估价\n'
        with patch.object(i, 'OUT', self.root), patch.object(i, 'text') as save:
            report.amended_text(self.root / 'README.md', source)
            result = save.call_args.args[1]
        self.assertTrue(result.startswith(source.replace('/¥38。', '/¥48。')))
        self.assertIn('AMENDMENT.md', result)


if __name__ == '__main__':
    unittest.main()
