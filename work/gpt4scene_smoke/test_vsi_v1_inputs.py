import unittest
import vsi_v1_inputs as i


class InputsTest(unittest.TestCase):
    def test_ten_conditions_image_counts_and_order(self):
        frames = [f'frame_{n:03d}.jpg' for n in range(32)]
        entry = dict(P=['room_3D_with_text.jpg']+frames, unmarked={p:'unmarked_'+p for p in frames})
        for condition, count in zip(i.CONDITIONS, i.EXPECTED_IMAGES):
            result = i.images_for(entry, condition)
            self.assertEqual(len(result), count)
            if condition.startswith('U'):
                self.assertTrue(all(x.startswith('unmarked_') for x in result))
            if '_B_' in condition:
                self.assertEqual(result[0], entry['P'][0])
        self.assertEqual(i.images_for(entry, 'M_N_4'), [frames[j] for j in [0,10,21,31]])

    def test_identical_text_all_conditions_and_no_truth(self):
        row = dict(question='Which object appears first?', options=['A. table','B. chair'], question_type='obj_appearance_order')
        self.assertEqual(i.prompt(row), "Which object appears first?\nOptions:\nA. table\nB. chair\nAnswer with the option's letter from the given choices directly.\nDo not answer using an object ID.")
        self.assertNotIn('BEV', i.prompt(row))
        self.assertNotIn('ground_truth', row)

    def test_pilot_disjoint_reproducible_and_total_cap(self):
        data = [dict(id=n, scene_name=f'scene{n%50:04d}_00', question_type=t)
                for n,t in enumerate((i.scoring.MCA_QUESTION_TYPES+i.scoring.NA_QUESTION_TYPES)*100)]
        pilot, test = i.select_cases(data)
        self.assertEqual(len(pilot), 10)
        self.assertEqual(len(test), 690)
        self.assertEqual(len({r['id'] for r in pilot+test}),700)
        self.assertEqual((pilot,test), i.select_cases(data))


if __name__ == '__main__':
    unittest.main()
