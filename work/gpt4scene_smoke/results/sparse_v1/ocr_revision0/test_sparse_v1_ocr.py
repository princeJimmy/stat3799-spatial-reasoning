import unittest
from unittest.mock import patch

import numpy as np

import sparse_v1_ocr as ocr


class OCRTests(unittest.TestCase):
    def test_normalize_crops_to_glyph_and_preserves_aspect(self):
        first = np.zeros((20, 20), np.uint8)
        first[5:15, 9:11] = 255
        second = np.zeros((30, 30), np.uint8)
        second[10:20, 16:18] = 255
        self.assertTrue(np.array_equal(ocr.normalize_glyph(first), ocr.normalize_glyph(second)))
        self.assertEqual(ocr.normalize_glyph(first).shape, (28, 20))

    def test_white_components_are_left_to_right(self):
        img = np.zeros((80, 80, 3), np.uint8)
        img[30:40, 30:33] = 255
        img[30:40, 39:43] = 255
        img[1:20, 1:20] = 255
        components = ocr.digit_components(img, dict(x=38., y=36., r=20.))
        self.assertEqual(len(components), 2)
        self.assertLess(components[0]['x'], components[1]['x'])

    def test_bad_digit_count_is_unrecognized(self):
        with patch.object(ocr, 'digit_components', return_value=[]):
            self.assertEqual(ocr.recognize_marker(None, {}, {})['reason'], 'digit_count')

    def test_threshold_is_applied_to_weakest_digit(self):
        # Abstract masks test the matcher; production templates are real development glyphs.
        line = np.zeros((28, 20), np.uint8)
        line[2:26, 9:11] = 255
        wide = np.zeros((28, 20), np.uint8)
        wide[2:26, 2:18] = 255
        components = [dict(mask=line), dict(mask=wide)]
        templates = {'1': [ocr.normalize_glyph(line)], '0': [ocr.normalize_glyph(wide)]}
        with patch.object(ocr, 'digit_components', return_value=components):
            result = ocr.recognize_marker(None, {}, templates, .99)
            self.assertEqual(result['id'], 10)
            self.assertEqual(result['digit_count'], 2)
            self.assertTrue(all(s > .99 for s in result['scores']))


if __name__ == '__main__':
    unittest.main()
