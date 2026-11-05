from io import BytesIO
import unittest

import cv2
import numpy as np
from PIL import Image

import sparse_v1_render as render


class SparseRenderTests(unittest.TestCase):
    def test_restores_only_selected_recognized_marker_discs(self):
        original = np.full((200, 300, 3), 180, np.uint8)
        clean = original.copy()
        markers = []
        for i, x in enumerate((50, 150, 250)):
            cv2.circle(original, (x, 100), 15, (0, 0, 140), -1)
            markers.append(dict(x=x, y=100, r=15, id=i, status='recognized', in_bounds=True))
        markers[-1].update(status='unknown', in_bounds=False)
        sparse, restored = render.render_frame_bgr(original, clean, markers, {0, 2})
        self.assertEqual(restored, [{'marker_index': 0, 'id': 0}])
        self.assertTrue(np.array_equal(sparse[100, 50], original[100, 50]))
        self.assertTrue(np.array_equal(sparse[100, 150], clean[100, 150]))
        self.assertTrue(np.array_equal(sparse[100, 250], clean[100, 250]))

    def test_empty_render_is_identical_to_clean_scaling(self):
        original = np.arange(968 * 1296 * 3, dtype=np.uint8).reshape((968, 1296, 3))
        empty, restored = render.render_frame_bgr(original, original, [], set())
        self.assertEqual(restored, [])
        im = render.image_from_bgr(empty)
        expected = Image.fromarray(cv2.cvtColor(original, cv2.COLOR_BGR2RGB)).convert('RGB')
        expected = expected.resize((512, 382), Image.Resampling.NEAREST)
        a, b = BytesIO(), BytesIO()
        im.save(a, format='JPEG', quality=95)
        expected.save(b, format='JPEG', quality=95)
        self.assertEqual(a.getvalue(), b.getvalue())

    def test_gate_required_before_any_output(self):
        with self.assertRaisesRegex(ValueError, 'quality gate'):
            render.render()


if __name__ == '__main__':
    unittest.main()
