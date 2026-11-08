import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import objlist_v1 as original
import vsi_objlist_v1_inputs as i
import vsi_objlist_v1_runtime as r
import vsi_objlist_v1_analysis as a


ROWS = [{'id': 2, 'label': 'chair', 'center': [1., 2., 3.], 'size': [.5, .6, .7]}]


def source(qid, arm, images):
    prompt = 'How many chairs? Please answer the question using a single word or phrase. Do not answer using an object ID.'
    return dict(cell_id=f'pilot_{i.ARMS[arm]}_fake_{qid}', stage='pilot', phase='pilot', config=i.ARMS[arm],
        qid=qid, scene_id='fake', task='object_counting', question_type='object_counting', prompt=prompt,
        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(), images=images,
        image_sha256=[i.sha(p) for p in images], generation=i.MODELS['q3'], cell_sha256='source')


class ListTests(unittest.TestCase):
    def test_exact_header_differences_and_original_rows(self):
        self.assertEqual(i.HEADER_M, original.HEADER_COORDS)
        self.assertEqual(i.HEADER_R, original.HEADER_COORDS.replace(i.ID_DRAWN, i.ID_REFERENCE))
        self.assertEqual(i.HEADER_T, i.HEADER_R.replace(i.IMAGE_PRIORITY, ''))
        suffix = original.format_list(ROWS)[len(original.HEADER_COORDS):]
        for arm in i.ARMS:
            self.assertEqual(i.block(ROWS, arm), i.HEADERS[arm] + suffix)
        self.assertNotIn('trust the images', i.HEADER_T)

    def test_no_reference_fields_and_no_other_prompt_changes(self):
        for arm in i.ARMS:
            for model in i.MODELS:
                c = source(1, arm, [])
                out = i.convert(c, model, arm, 'pilot', {'fake': ROWS})
                self.assertEqual(out['prompt'], i.block(ROWS, arm) + '\n\n' + c['prompt'])
                for name in ('images', 'image_sha256', 'question_type', 'task', 'qid', 'scene_id'):
                    self.assertEqual(out[name], c[name])
                self.assertEqual(out['generation'], i.MODELS[model])
        with self.assertRaises(ValueError):
            i.convert(dict(source(1, 'RL', []), ground_truth='secret'), 'q3', 'RL', 'pilot', {'fake': ROWS})
        with self.assertRaises(ValueError):
            i.reject_references({'nested': [{'ground_truth': 1}]})

    def test_existing_duplicate_rule(self):
        rows = ROWS + [dict(ROWS[0], id=3, center=[1.1, 2., 3.]), dict(ROWS[0], id=4, center=[1.3, 2., 3.])]
        kept, dropped = original.dedupe(rows)
        self.assertEqual([x['id'] for x in kept], [2, 4])
        self.assertEqual(dropped, [{'id': 3, 'duplicate_of': 2}])


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.private = self.root / 'local/runtime'
        self.patchers = [patch.object(r.engine, 'OUT', self.private), patch.object(r, 'PRIVATE', self.private),
            patch.object(r.base, 'PRIVATE', self.private), patch.object(r.base, 'OUT', self.root), patch.object(r, 'OUT', self.root)]
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in reversed(self.patchers):
            p.stop()
        self.tmp.cleanup()

    def client(self):
        return r.Client('https://example.invalid/chat/completions', 'dummy-local-test-key', r.FrozenGuard({}))

    def test_fake_60_cell_pilot_both_models_resume_cost_and_images(self):
        image = self.root / 'image.jpg'
        image.write_bytes(b'fake-jpeg')
        sent = []
        class Response:
            status_code = 200
            def __init__(self, payload):
                tokens = 1000 if len(payload['messages'][0]['content']) == 1 else 7000
                self.body = dict(model=payload['model'], usage=dict(prompt_tokens=tokens, completion_tokens=2),
                    choices=[dict(message=dict(content='2', reasoning_content=''), finish_reason='stop')])
                self.text = json.dumps(self.body)
            def json(self):
                return self.body
        class Session:
            def post(self, url, **kw):
                payload = json.loads(kw['data'])
                sent.append(payload)
                return Response(payload)
            def close(self):
                pass
        cells, rows = [], []
        with patch.object(r.engine.requests, 'Session', Session):
            client = self.client()
            for qid in range(10):
                for model, arm in i.ORDER1 + i.ORDER2:
                    c = i.convert(source(qid, arm, [] if arm == 'TL' else [str(image)] * 32), model, arm, 'pilot', {'fake': ROWS})
                    cells.append(c)
                    self.assertEqual(client.request(c), 'ok')
                    self.assertEqual(client.request(c), 'ok')
                    payload = sent[-1]
                    content = payload['messages'][0]['content']
                    self.assertEqual(len(content), 1 if arm == 'TL' else 33)
                    self.assertEqual(content[-1]['text'], c['prompt'])
                    self.assertEqual({k: payload[k] for k in i.MODELS[model]}, i.MODELS[model])
                    self.assertNotIn('ground_truth', json.dumps(payload))
                    rows.append(i.read(self.private / 'responses' / (c['cell_id'] + '.json')))
            self.assertEqual(len(sent), 60)
            expected = (20 * (7000 + 20) + 10 * (1000 + 20) + 20 * (14000 + 24) + 10 * (2000 + 24)) / 1e6
            self.assertAlmostEqual(client.budget_snapshot()['known_settled_cny'], expected)
            self.assertAlmostEqual(self.client().budget_snapshot()['known_settled_cny'], expected)
        gate = r.assess_gate(rows, cells, {q: dict(options=[]) for q in range(10)}, expected)
        self.assertEqual(gate['invalid'], 0)
        self.assertTrue(gate['passed'])
        self.assertTrue(gate['stage2_allowed'])
        self.assertFalse(r.assess_gate(rows, cells, {q: dict(options=[]) for q in range(10)}, 37)['passed'])
        for x in rows[:4]:
            x['answer'] = 'Cannot tell'
        self.assertFalse(r.assess_gate(rows, cells, {q: dict(options=[]) for q in range(10)}, 0)['passed'])

    def test_uncertain_cost_and_budget_stop_before_dispatch(self):
        self.assertEqual(r.settlement(dict(config='q3_TL', status='transport_failure', usage=None), 100), (0, 100))
        self.assertEqual(r.settlement(dict(config='q36_TL', status='transport_failure', usage=dict(prompt_tokens=10, completion_tokens=1)), 100), (32, 68))
        c = i.convert(source(1, 'TL', []), 'q3', 'TL', 'pilot', {'fake': ROWS})
        with patch.object(r.engine, 'BUDGET_MICROCNY', 1), patch.object(r.engine.requests, 'Session') as session:
            self.assertEqual(self.client().request(c), 'budget_stopped')
            session.return_value.post.assert_not_called()

    def test_unknown_dispatch_kept_and_not_reissued(self):
        c = i.convert(source(1, 'TL', []), 'q3', 'TL', 'pilot', {'fake': ROWS})
        client = self.client()
        client.admit(c, 1, self.private / 'request.json')
        with patch.object(r.engine.requests, 'Session') as session:
            self.assertEqual(client.request(c), 'unknown_dispatch')
            session.assert_not_called()
        self.assertTrue(r.engine.attempt_paths(c['cell_id'], 1)[0].exists())

    def test_429_downgrades_and_retains_reserve(self):
        c = i.convert(source(1, 'TL', []), 'q36', 'TL', 'pilot', {'fake': ROWS})
        client = self.client()
        started = client.admit(c, 1, self.private / 'request.json')
        record = dict(started, status='transport_failure', http_status=429, usage=None, response_json={})
        client.settle(c, 1, record)
        self.assertEqual(client.limit, 2)
        self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'], c['reserved_cost_microcny'] / 1e6)

    def test_formal_gate_and_closed_run(self):
        (self.root / 'pilot_gate.json').write_text('{"passed":false}')
        with patch.object(r.base, 'run', side_effect=AssertionError('must not dispatch')):
            with self.assertRaises(ValueError):
                r.run('stage1')
        (self.root / 'RUN_CLOSED.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Run closed'):
            r.require_preregistered()


class AnalysisTests(unittest.TestCase):
    def test_no_reference_before_closure(self):
        with patch.object(a, 'ensure_closed', side_effect=ValueError('not closed')), patch.object(a.old, 'reference_rows') as refs:
            with self.assertRaises(ValueError):
                a.load_scored()
            refs.assert_not_called()

    def test_incomplete_h2_excluded_from_holm(self):
        arms = {}
        for model in i.MODELS:
            for condition in ('R_G32', 'RL', 'M_N_32', 'ML'):
                arms[model + '_' + condition] = {q: dict(qid=q, scene_id='x', score=1 if condition in ('RL', 'ML') else 0) for q in range(5)}
        result, family = a.comparisons(arms, dict(stage1=True, stage2=False))
        self.assertEqual(family, ['H1a', 'H1b'])
        self.assertEqual(result['H2a']['status'], '未完成')
        self.assertIsNone(result['H2a']['p_holm'])
        self.assertIsNone(result['H2a']['p'])
        self.assertEqual(result['H1a']['difference'], 1)


if __name__ == '__main__':
    unittest.main()
