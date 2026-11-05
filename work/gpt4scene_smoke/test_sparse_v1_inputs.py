from copy import deepcopy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sparse_v1_inputs as inputs


class SparseInputTests(unittest.TestCase):
    def example(self):
        question = 'How many chairs are there?'
        prompt = inputs.baseline_v1.prompt({'prompt': question}, 'P')
        marked = [f'/marked/P_{i}.jpg' for i in range(4)]
        case = dict(scene_id='scene0000_00', qid=1, question=question, prompt=prompt,
                    question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                    M_N_4={'images': marked})
        images = {}
        for condition in inputs.CONDITIONS:
            paths = [f'/{condition}/{i}.jpg' for i in range(4)]
            case[condition] = dict(images=paths, retained_counts=[1, 2, 1, 0], selected_ids=[3, 4])
            images.update({p: 'image-hash' for p in paths})
        previous = dict(scene_id=case['scene_id'], qid=case['qid'], prompt=prompt, images=marked)
        return case, previous, images

    def test_pairs_models_and_forbidden_fields(self):
        case, previous, images = self.example()
        cases = inputs.cases_from_render({'questions': [case]}, [previous], 1)
        for model in inputs.runtime.MODEL_CONFIG:
            cells = inputs.make_cells(model, 'test', cases, images)
            self.assertEqual([c['config'] for c in cells], ['S5_4', 'Q5_4'])
            for cell in cells:
                self.assertEqual(cell['prompt'], previous['prompt'])
                self.assertEqual(cell['generation'], inputs.runtime.MODEL_CONFIG[model]['generation'])
                self.assertEqual(len(cell['images']), 4)
                self.assertFalse({'obj_id', 'ref_captions'} & cell.keys())
                unsigned = {k: v for k, v in cell.items() if k != 'cell_sha256'}
                self.assertEqual(cell['cell_sha256'], inputs.runtime.canonical_sha(unsigned))

    def test_changed_prompt_order_or_bev_rejected(self):
        case, previous, _ = self.example()
        for change in ('prompt', 'order', 'bev'):
            modified = deepcopy(case)
            if change == 'prompt':
                modified['prompt'] += ' extra'
            elif change == 'order':
                modified['M_N_4']['images'].reverse()
            else:
                modified['S5_4']['images'][0] = '/bad/scene0000_00_3D_with_text.jpg'
            with self.assertRaises(ValueError):
                inputs.cases_from_render({'questions': [modified]}, [previous], 1)

    def test_changed_frozen_image_bytes_refused(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'image.jpg'
            path.write_bytes(b'original')
            sources = {str(path): inputs.runtime.sha(path)}
            inputs.verify_sources(sources)
            path.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Frozen render source changed'):
                inputs.verify_sources(sources)


if __name__ == '__main__':
    unittest.main()
