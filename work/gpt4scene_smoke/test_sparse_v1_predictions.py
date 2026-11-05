import unittest

from sparse_v1_predictions import category_matches, select_ids


def prediction_scene():
    labels = ['wall', 'office chair', 'chair', 'table', 'shelf', 'lamp', 'plant', 'box']
    volumes = [100., 1., 2., 9., 1., 1., 1., 1.]
    return dict(predicted_instances=len(labels), instances=[dict(id=i, label=label, volume=volume)
                for i, (label, volume) in enumerate(zip(labels, volumes))])


class SparseSelectionTests(unittest.TestCase):
    def test_plural_matching_uses_word_boundaries_and_existing_irregulars(self):
        self.assertTrue(category_matches('How many chairs surround the table?', 'office chair'))
        self.assertTrue(category_matches('What is above the shelves?', 'shelf'))
        self.assertTrue(category_matches('Are there office chairs?', 'office chair'))
        self.assertFalse(category_matches('Where is the wheelchair?', 'chair'))
        self.assertFalse(category_matches('What is beside the sofa?', 'couch'))

    def test_frequency_then_volume_then_id_and_no_duplicate_frequency(self):
        frames = [[0, 1, 1, 2, 3], [0, 1, 2, 3], [0, 1, 2], [0, 4, 5, 6, 7]]
        result = select_ids(frames, prediction_scene())
        self.assertEqual(result['ids'], [2, 1, 3, 4, 5])
        self.assertEqual(result['ranked_candidates'][1]['frames'], 3)
        self.assertEqual(result['excluded_structural'], [0])

    def test_q5_does_not_backfill_unmatched_categories(self):
        frames = [[1, 2, 3, 4, 5, 6, 7]] * 4
        self.assertEqual(select_ids(frames, prediction_scene(), 'How many chairs?')['ids'], [2, 1])
        result = select_ids(frames, prediction_scene(), 'Where is the window?')
        self.assertEqual(result['ids'], [])
        self.assertTrue(result['zero_matches'])

    def test_out_of_range_and_missing_boxes_stop(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            select_ids([[8], [], [], []], prediction_scene())
        scene = prediction_scene()
        scene['instances'][1]['volume'] = None
        with self.assertRaisesRegex(ValueError, 'no predicted box'):
            select_ids([[1], [], [], []], scene)


if __name__ == '__main__':
    unittest.main()
