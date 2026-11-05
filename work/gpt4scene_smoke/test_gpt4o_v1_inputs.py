"""Offline checks of pairing, input parity, and frozen plan integrity."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gpt4o_v1_inputs as inputs


def fake_material(root):
    p_images = [str(root / '00_3D_with_text.jpg')]
    p_images += [str(root / f'marked_{i}.jpg') for i in range(32)]
    mapping = {path: str(root / f'unmarked_{i}.jpg') for i, path in enumerate(p_images[1:])}
    hashes = {}
    for name in [*p_images, *mapping.values()]:
        Path(name).write_bytes(name.encode())
        hashes[name] = inputs.sha(name)
    cases = [dict(scene_id='scene0001_00', qid=i, images=p_images,
                  prompt=inputs.baseline.prompt({'prompt': f'What is object {i}?'}, 'P'))
             for i in range(5)]
    return cases, {'scene0001_00': {'P': p_images}}, mapping, hashes, []


class GPT4oInputsTests(unittest.TestCase):
    def test_pilot_freeze_adjacent_conditions_and_refuse_changed_bytes(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            material = fake_material(root)
            (root / 'PREREGISTRATION.md').write_text('Fake preregistration')
            with patch.object(inputs, 'OUT', root), patch.object(inputs, 'development_material', return_value=material), \
                 patch.object(inputs, 'test_material', side_effect=AssertionError('Pilot accessed test inputs')):
                plan = inputs.prepare('pilot')
                self.assertEqual(len(plan['cells']), 20)
                for start in range(0, 20, 4):
                    group = plan['cells'][start:start + 4]
                    self.assertEqual(tuple(c['config'] for c in group), inputs.STAGES['pilot'])
                    self.assertEqual([len(c['images']) for c in group], [4, 4, 8, 8])
                    self.assertEqual(len({inputs.identity(c) for c in group}), 1)
                    self.assertEqual(len({c['prompt'] for c in group}), 1)
                    for cell in group:
                        self.assertFalse({'answer', 'reference', 'ground_truth'} & cell.keys())
                        if cell['config'].startswith('U_'):
                            self.assertLessEqual(set(cell['images']), set(material[2].values()))
                self.assertEqual(plan, inputs.prepare('pilot'))
                Path(plan['cells'][0]['images'][0]).write_bytes(b'different JPEG bytes')
                with self.assertRaisesRegex(ValueError, 'Frozen GPT-4o input changed'):
                    inputs.load_plan('pilot')

    def test_test_match_checks_prompt_image_order_and_bytes(self):
        with TemporaryDirectory() as scratch:
            cases, scenes, mapping, hashes, _ = fake_material(Path(scratch))
            case = cases[0]
            p_images = scenes[case['scene_id']]['P']
            gpt = inputs.make_cell('4', 'U_N_4', case, p_images, mapping, hashes)
            qwen = {**gpt, 'generation': {'model': 'qwen3-vl-plus'}}
            inputs.verify_test_match([gpt], [qwen])
            for k, changed in [('images', gpt['images'][::-1]), ('prompt', gpt['prompt'] + ' '),
                               ('image_sha256', gpt['image_sha256'][::-1])]:
                with self.subTest(k=k), self.assertRaisesRegex(ValueError, 'do not match'):
                    inputs.verify_test_match([gpt], [{**qwen, k: changed}])


if __name__ == '__main__':
    unittest.main()
