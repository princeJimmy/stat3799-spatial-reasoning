"""Offline safeguards for the small stage-0 model capability check."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json

import vsi_v3_model_check as m


class ModelCheckTests(unittest.TestCase):
    def original(self, paths):
        return dict(cell_id='pilot_M_N_32_scene_x_1', stage='pilot', phase='pilot',
                    config='M_N_32', qid=1, scene_id='scene_x', prompt='Exact frozen prompt',
                    images=paths, image_sha256=[m.sha(p) for p in paths],
                    generation=dict(model='qwen3-vl-plus', enable_thinking=False),
                    reserved_cost_microcny=1, cell_sha256='old')

    def test_probe_is_pilot_only_and_preserves_images_prompt(self):
        original = self.original([])
        with self.assertRaises(ValueError):m.probe_cell(original, m.MODELS[0])
        original['images'] = ['frame.jpg']*32
        cell = m.probe_cell(original, m.MODELS[0])
        self.assertEqual(cell['prompt'], original['prompt'])
        self.assertEqual(cell['images'], original['images'])
        self.assertNotIn('enable_thinking', cell['generation'])
        original['stage'] = 'test'
        with self.assertRaises(ValueError):m.probe_cell(original, m.MODELS[0])

    def test_fake_http_preserves_payload_records_and_skips_finished(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); image = root/'frame.jpg'; image.write_bytes(b'test-image')
            original = self.original([str(image)]*32)
            cell = m.probe_cell(original, m.MODELS[0])
            out = root/'runtime'; posts = []
            body = {'error':{'code':'model_not_found','message':'The model does not exist.'}}
            class Response:
                status_code = 404
                text = json.dumps(body)
                def json(self):return body
            class Session:
                def post(self, endpoint, **kw):
                    posts.append(json.loads(kw['data']))
                    return Response()
                def close(self):pass
            with patch.object(m.engine, 'OUT', out), patch.object(m.engine.requests, 'Session', Session):
                client = m.Client('https://example.invalid/chat/completions','fake-key',m.old_runtime.FrozenGuard({}))
                self.assertEqual(client.request(cell),'transport_failure')
                self.assertEqual(client.request(cell),'transport_failure')
                self.assertEqual(len(posts),1)
                content = posts[0]['messages'][0]['content']
                self.assertEqual(sum(x['type']=='image_url' for x in content),32)
                self.assertEqual(content[-1],dict(type='text',text=original['prompt']))
                self.assertNotIn('enable_thinking',posts[0])
                self.assertEqual(client.budget_snapshot()['uncertain_reserve_cny'],1)
                self.assertEqual(len(list((out/'attempt_starts').glob('*.json'))),1)
                self.assertEqual(len(list((out/'attempts').glob('*.json'))),1)


if __name__ == '__main__':unittest.main()
