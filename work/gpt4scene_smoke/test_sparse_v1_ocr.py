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
        components = [dict(mask=line, x=0, y=0, height=28, width=20),
                      dict(mask=wide, x=25, y=0, height=28, width=20)]
        templates = {'1': [ocr.normalize_glyph(line)], '0': [ocr.normalize_glyph(wide)]}
        with patch.object(ocr, 'digit_components', return_value=components):
            result = ocr.recognize_marker(None, {}, templates, .99)
            self.assertEqual(result['id'], 10)
            self.assertEqual(result['digit_count'], 2)
            self.assertTrue(all(s > .99 for s in result['scores']))

    def test_thin_horizontal_bridge_splits_but_solid_glyph_does_not(self):
        mask = np.zeros((30, 46), np.uint8)
        mask[:, 2:19] = 255
        mask[:, 27:44] = 255
        mask[15, 19:27] = 255
        component = dict(x=5, y=7, width=46, height=30, area=int((mask > 0).sum()), mask=mask)
        split = ocr.split_touching(component)
        self.assertEqual(len(split), 2)
        self.assertTrue(ocr.aligned_digits(split))
        component['mask'][:] = 255
        self.assertEqual(len(ocr.split_touching(component)), 1)

    def test_vertical_overlapping_layout_is_rejected(self):
        components = [dict(y=0, height=25), dict(y=20, height=25)]
        self.assertFalse(ocr.aligned_digits(components))
        with patch.object(ocr, 'digit_components', return_value=components):
            self.assertEqual(ocr.recognize_marker(None, {}, {})['reason'], 'non_horizontal_digit_layout')


if __name__ == '__main__':
    unittest.main()
