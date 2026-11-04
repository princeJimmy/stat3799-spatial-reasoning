import collections
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import factors_v1_experiment as experiment


class FactorsExecutionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for module in (experiment, experiment.engine):
            override = patch.object(module, 'OUT', self.root)
            override.start()
            self.addCleanup(override.stop)
        self.marked = [str(self.root / 'P_00_scene0019_00_3D_with_text.jpg')]
        self.marked.extend(str(self.root / f'P_{i + 1:02d}_{i}.jpg') for i in range(32))
        self.mapping = {p: str(self.root / f'unmarked_{i}.jpg') for i, p in enumerate(self.marked[1:])}
        self.image_hashes = {}
        for name in [*self.marked, *self.mapping.values()]:
            Path(name).write_bytes(b'fake image bytes')
            self.image_hashes[name] = experiment.sha(name)
        self.prompt = experiment.baseline.prompt({'prompt': 'What color is the chair?'}, 'P')
        old = dict(scene_id='scene0019_00', qid='1', prompt=self.prompt,
                   images=self.marked, generation=experiment.engine.GEN)
        self.cells = list(experiment.cells_for(old, self.marked, self.mapping, self.image_hashes))
        path = experiment.plan_path()
        experiment.engine.write(path, dict(phase='test', endpoint='https://example.invalid/chat/completions',
                                           prereg_sha256='fake', sources={}, images=self.image_hashes, cells=self.cells))
        experiment.engine.write(path.with_suffix('.sha256.json'), {'sha256': experiment.sha(path)})

    def test_registered_lists(self):
        self.assertEqual([len(c['images']) for c in self.cells], [9, 5, 8, 4, 32, 8, 4])
        for cell in self.cells:
            self.assertEqual(cell['prompt'], self.prompt)
            if cell['config'].startswith('U_'):
                self.assertLessEqual(set(cell['images']), set(self.mapping.values()))
                self.assertNotIn(self.marked[0], cell['images'])
        self.assertEqual(self.cells[3]['images'], [self.marked[i + 1] for i in (0, 10, 21, 31)])

    def test_fake_requests_resume_and_rate_limit(self):
        payloads = collections.Counter()
        hit_limit = False

        class Response:
            def __init__(self, status, body):
                self.status_code = status
                self.body = body
                self.text = json.dumps(body)

            def json(self):
                return self.body

        class Session:
            def post(self, endpoint, *, headers, data, timeout):
                nonlocal hit_limit
                messages = json.loads(data)['messages'][0]['content']
                if not hit_limit:
                    hit_limit = True
                    return Response(429, {'error': {'code': 'Throttling'}})
                payloads[len(messages) - 1] += 1
                return Response(200, dict(id='fake', choices=[dict(message={'content': 'blue'}, finish_reason='stop')],
                                          usage={'prompt_tokens': 100, 'completion_tokens': 1, 'total_tokens': 101}))

            def close(self):
                pass

        config = dict(DASHSCOPE_API_KEY='fake', VLM_API_URL='https://example.invalid/chat/completions')
        with patch.object(experiment.engine, 'read_runtime_config', return_value=config), \
             patch.object(experiment.engine.requests, 'Session', Session):
            result = experiment.run(self.root / '.env.fake')
            resumed = experiment.run(self.root / '.env.fake')
        self.assertEqual(result['counts'], {'ok': 7})
        self.assertEqual(resumed['dispatched'], 0)
        self.assertEqual(dict(payloads), {9: 1, 5: 1, 8: 2, 4: 2, 32: 1})
        self.assertEqual(experiment.read(self.root / 'rate_limit.json')['workers'], 2)
        self.assertEqual(len(list((self.root / 'attempts').glob('*.json'))), 8)

    def test_changed_image_rejected_before_dispatch(self):
        Path(self.marked[0]).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Frozen factors input changed'):
            experiment.validate()


if __name__ == '__main__':
    unittest.main()
