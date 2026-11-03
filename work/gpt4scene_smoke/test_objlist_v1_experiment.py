"""Offline checks only: registered inputs plus fake API development execution."""
import collections
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import objlist_v1_experiment as ex


class FakeResponse:
    status_code = 200

    def __init__(self, answer='chair'):
        self.body = dict(id='fake-response', choices=[dict(finish_reason='stop',
                         message=dict(content=answer))],
                         usage=dict(prompt_tokens=100, completion_tokens=1, total_tokens=101))
        self.text = json.dumps(self.body)

    def json(self):
        return self.body


class FakeSession:
    calls = []

    def post(self, endpoint, **kwargs):
        self.calls.append((endpoint, json.loads(kwargs['data'])))
        return FakeResponse()

    def close(self):
        pass


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.out = self.root / 'results'
        self.patches = [mock.patch.object(ex, 'OUT', self.out),
                        mock.patch.object(ex.engine, 'OUT', self.out)]
        for item in self.patches:
            item.start()
        self.images = self.root / 'inputs'
        self.images.mkdir()
        self.paths = []
        for n in range(33):
            path = self.images / ('P_00_scene_3D_with_text.jpg' if n == 0 else f'P_{n:02d}.jpg')
            path.write_bytes(b'fake-image-data')
            self.paths.append(str(path))
        self.manifest = {'P': self.paths, 'frames16': [self.paths[0], *self.paths[1::2]]}
        self.hashes = {str(Path(p).relative_to(self.root)): ex.sha(p) for p in self.paths}
        self.old = dict(cell_id='dev_P0_scene_1', scene_id='scene', qid=1,
                        prompt='What is next to the table?' + ex.SUFFIX,
                        generation=ex.GEN, images=self.paths)
        self.rows = [dict(id=2, label='chair', center=[1., 2., 3.], size=[.5, .5, 1.])]
        self.prefix_patch = mock.patch.object(ex.improve, 'make_prompt',
                    side_effect=lambda case, spec: 'frozen S2 few-shot examples\n' + ex.baseline.prompt(case, 'P'))
        self.prefix_patch.start()
        FakeSession.calls = []

    def tearDown(self):
        self.prefix_patch.stop()
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def cell(self, variant):
        return ex.make_cell('dev', variant, self.old, self.rows, self.manifest,
                            self.hashes, self.root)

    def freeze_fake(self, case_count=1):
        cells = []
        for qid in range(1, case_count + 1):
            self.old.update(qid=qid, cell_id=f'dev_P0_scene_{qid}')
            cells.extend(self.cell(v) for v in ex.objects.VARIANTS)
        source = self.root / 'fake-source.txt'
        source.write_text('frozen')
        plan = dict(phase='dev', seed=0, endpoint='https://example.invalid/chat/completions',
                    variants=list(ex.objects.VARIANTS), cells=cells,
                    source_sha256={str(source): ex.sha(source)}, prereg_sha256='fake-prereg')
        path = ex.plan_path('dev')
        ex.write(path, plan)
        ex.write(path.with_suffix('.sha256.json'), dict(sha256=ex.sha(path)))
        return cells, source

    def test_all_variants_prefix_and_original_suffix(self):
        for variant, spec in ex.objects.VARIANTS.items():
            with self.subTest(variant=variant):
                cell = self.cell(variant)
                prefix = ex.objects.format_list(self.rows, spec['coords'])
                original = ex.baseline.prompt(ex.source_case(self.old), 'P')
                if variant == 'L4':
                    original = 'frozen S2 few-shot examples\n' + original
                self.assertEqual(cell['prompt'], prefix + '\n\n' + original)
                self.assertTrue(cell['prompt'].startswith(prefix))
                self.assertTrue(cell['prompt'].endswith(original))
                self.assertEqual(cell['generation'], ex.GEN)
                self.assertEqual(cell['postprocessing'], 'S1' if variant == 'L4' else 'none')

    def test_l3_removes_exactly_one_bev_without_reordering(self):
        cell = self.cell('L3')
        self.assertEqual(cell['images'], self.manifest['frames16'][1:])
        self.assertEqual(len(cell['images']), 16)
        self.assertEqual(len(self.manifest['frames16']), 17)
        self.assertEqual(len(self.cell('L1')['images']), 33)
        self.assertEqual(len(self.cell('L2')['images']), 33)
        self.assertEqual(len(self.cell('L4')['images']), 33)
        original = list(self.manifest['frames16'])
        self.manifest['frames16'] = original[1:]
        with self.assertRaises(ValueError):
            self.cell('L3')
        self.manifest['frames16'] = original + [original[0]]
        with self.assertRaises(ValueError):
            self.cell('L3')

    def test_changed_image_refused(self):
        Path(self.paths[2]).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Old image hash mismatch'):
            self.cell('L1')

    def test_frozen_source_and_plan_change_refused(self):
        _, source = self.freeze_fake()
        self.assertEqual(ex.validate('dev')['cells'], 4)
        source.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'frozen_source_code_changed'):
            ex.validate('dev')
        source.write_text('frozen')
        ex.plan_path('dev').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            ex.validate('dev')

    def test_scoring_provenance_hashes_bytes_without_parsing_references(self):
        reference = self.root / 'dev_set.json'
        # Deliberately invalid JSON/UTF-8 proves no reference decoding occurs.
        reference.write_bytes(b'\xffnot-json-reference-bytes')
        with mock.patch.object(ex, 'analysis_source_paths', return_value=[reference]):
            path, hashes = ex.analysis_provenance()
            self.assertEqual(hashes, {str(reference.resolve()): ex.sha(reference)})
            self.assertEqual(ex.read(path)['files'], hashes)
            self.assertEqual(ex.analysis_provenance()[1], hashes)
            reference.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'provenance changed'):
                ex.analysis_provenance()

    def test_fake_development_flow_and_resume_no_duplicate(self):
        cells, _ = self.freeze_fake()
        cfg = dict(DASHSCOPE_API_KEY='fake-key-never-written',
                   VLM_API_URL='https://example.invalid/chat/completions',
                   VLM_MODEL='qwen3-vl-plus')
        with mock.patch.object(ex.engine, 'read_runtime_config', return_value=cfg), \
             mock.patch.object(ex.engine.requests, 'Session', FakeSession), \
             contextlib.redirect_stdout(io.StringIO()):
            result = ex.run('dev', 800, 2, self.root / '.env.fake')
            self.assertEqual(result['counts'], {'ok': 4})
            again = ex.run('dev', 800, 2, self.root / '.env.fake')
            self.assertEqual(again['status'], 'no_pending_cells')
        self.assertEqual(len(FakeSession.calls), 4)
        self.assertEqual(collections.Counter(len(p['messages'][0]['content']) - 1
                                            for _, p in FakeSession.calls), {33: 3, 16: 1})
        for cell in cells:
            answer = ex.read(self.out / 'responses' / f"{cell['cell_id']}.json")
            self.assertEqual(answer['answer'], 'chair')
            self.assertEqual(answer['attempts'], 1)
        summary = ex.status('dev')
        self.assertEqual(summary['attempts_completed'], 4)
        self.assertEqual(summary['tokens']['prompt_tokens'], 400)
        self.assertAlmostEqual(summary['known_settled_cny'], .00044)
        for path in self.out.rglob('*.json'):
            self.assertNotIn('fake-key-never-written', path.read_text())

    def test_complete_800_cell_fake_development_flow_without_annotations(self):
        self.freeze_fake(case_count=200)
        cfg = dict(DASHSCOPE_API_KEY='fake-key-never-written',
                   VLM_API_URL='https://example.invalid/chat/completions',
                   VLM_MODEL='qwen3-vl-plus')
        original_text, original_bytes = Path.read_text, Path.read_bytes

        def allowed(path):
            if path.name in {'scanqa_val.json', 'dev_set.json', 'eval_set.json'} or path.suffix == '.pt':
                raise AssertionError(f'Forbidden annotation/Mask3D source read: {path.name}')

        def guarded_text(path, *args, **kwargs):
            allowed(path)
            return original_text(path, *args, **kwargs)

        def guarded_bytes(path, *args, **kwargs):
            allowed(path)
            return original_bytes(path, *args, **kwargs)

        with mock.patch.object(Path, 'read_text', guarded_text), \
             mock.patch.object(Path, 'read_bytes', guarded_bytes), \
             mock.patch.object(ex.engine, 'read_runtime_config', return_value=cfg), \
             mock.patch.object(ex.engine.requests, 'Session', FakeSession), \
             contextlib.redirect_stdout(io.StringIO()):
            result = ex.run('dev', 800, 4, self.root / '.env.fake')
        self.assertEqual(result['counts'], {'ok': 800})
        self.assertEqual(len(FakeSession.calls), 800)
        self.assertEqual(result['summary']['attempts_started'], 800)
        for variant in ex.objects.VARIANTS:
            self.assertEqual(result['summary']['by_configuration']['dev_' + variant],
                             dict(planned=200, counts={'ok': 200}))

    def test_mid_run_source_or_image_change_prevents_next_dispatch(self):
        for target_kind in ('source', 'image'):
            with self.subTest(target_kind=target_kind):
                # Independent output subtrees retain the first subtest's logs.
                self.out = self.root / ('results_' + target_kind)
                with mock.patch.object(ex, 'OUT', self.out), mock.patch.object(ex.engine, 'OUT', self.out):
                    _, source = self.freeze_fake()
                    target = source if target_kind == 'source' else Path(self.paths[1])
                    original = target.read_bytes()
                    cfg = dict(DASHSCOPE_API_KEY='fake-key',
                               VLM_API_URL='https://example.invalid/chat/completions',
                               VLM_MODEL='qwen3-vl-plus')
                    calls = []

                    class MutatingSession(FakeSession):
                        def post(self, endpoint, **kwargs):
                            calls.append(endpoint)
                            target.write_bytes(b'changed after first dispatch')
                            return FakeResponse()

                    with mock.patch.object(ex.engine, 'read_runtime_config', return_value=cfg), \
                         mock.patch.object(ex.engine.requests, 'Session', MutatingSession), \
                         contextlib.redirect_stdout(io.StringIO()):
                        result = ex.run('dev', 800, 1, self.root / '.env.fake')
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(result['stop_reason'], 'frozen_source_code_changed')
                    self.assertEqual(result['summary']['attempts_started'], 1)
                    target.write_bytes(original)

    def test_mid_retry_source_change_prevents_retry_dispatch(self):
        cells, source = self.freeze_fake()
        calls = []

        class MutatingFailure(FakeSession):
            def post(self, endpoint, **kwargs):
                calls.append(endpoint)
                source.write_text('changed during failed attempt')
                raise ex.engine.requests.ConnectionError('fake connection failure')

        client = ex.Client('https://example.invalid', 'fake-key')
        with mock.patch.object(ex.engine.requests, 'Session', MutatingFailure), \
             mock.patch.object(client.stop, 'wait', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'frozen_source_code_changed'):
                client.request(cells[0])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(list((self.out / 'attempt_starts').glob('*.json'))), 1)
        self.assertEqual(len(list((self.out / 'attempts').glob('*.json'))), 1)

    def test_unknown_dispatch_blocks_without_retry(self):
        cells, _ = self.freeze_fake()
        cell = cells[0]
        started, _ = ex.engine.attempt_paths(cell['cell_id'], 1)
        ex.write(started, dict(cell_sha256=cell['cell_sha256']))
        with mock.patch.object(ex.engine.requests, 'Session', FakeSession):
            with self.assertRaisesRegex(RuntimeError, 'Prior dispatch'):
                ex.run('dev', 800, 1, self.root / '.env.fake')
        self.assertEqual(FakeSession.calls, [])

    def test_budget_stop_happens_before_dispatch(self):
        self.freeze_fake()
        cell = self.cell('L1')
        client = ex.Client('https://example.invalid', 'unused-secret')
        client.accounting['earlier'] = dict(original_reserve_microcny=29_999_999,
                    settled_known_microcny=29_999_999, uncertain_reserve_microcny=0, inflight=False)
        client.reserved = 29_999_999
        with mock.patch.object(ex.engine.requests, 'Session', FakeSession):
            self.assertEqual(client.request(cell), 'budget_stopped')
        self.assertEqual(FakeSession.calls, [])
        self.assertFalse((self.out / 'attempt_starts').exists())

    def test_no_reference_fields_copied_from_prior_cell(self):
        self.old['answers'] = ['must never be copied']
        self.old['reference'] = 'must never be copied'
        cell = self.cell('L1')
        self.assertNotIn('answers', cell)
        self.assertNotIn('reference', cell)
        self.assertNotIn('must never be copied', json.dumps(cell))

    def test_generation_and_price_tier_guard(self):
        self.assertGreater(self.cell('L1')['reserved_cost_microcny'], 10560)
        with self.assertRaisesRegex(ValueError, 'price tier'):
            ex.input_upper('a' * 33000, 33)
        with self.assertRaises(ValueError):
            ex.input_upper('question', 17)
        self.old['generation'] = dict(ex.GEN, enable_thinking=True)
        with self.assertRaisesRegex(ValueError, 'generation mismatch'):
            self.cell('L1')


if __name__ == '__main__':
    unittest.main()
