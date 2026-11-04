import unittest

import frames_v1 as fv

P = ["/x/P_00_scene0019_00_3D_with_text.jpg"] + [f"/x/P_{i+1:02d}_{i*10}.jpg" for i in range(32)]


class FramesV1Tests(unittest.TestCase):
    def test_counts_and_bev(self):
        self.assertEqual(len(fv.images_for(P, "F8")), 9)
        self.assertEqual(len(fv.images_for(P, "F4")), 5)
        self.assertEqual(len(fv.images_for(P, "F4_noBEV")), 4)
        self.assertEqual(fv.images_for(P, "F4")[0], P[0])
        self.assertNotIn(P[0], fv.images_for(P, "F4_noBEV"))

    def test_uniform_rule_matches_previous_ablations(self):
        self.assertEqual(fv.images_for(P, "F4")[1:], [P[1 + i] for i in (0, 10, 21, 31)])
        self.assertEqual(fv.images_for(P, "F8")[1:], [P[1 + i] for i in (0, 4, 9, 13, 18, 22, 27, 31)])

    def test_rejects_unexpected_input(self):
        with self.assertRaises(ValueError):
            fv.images_for(P[1:], "F4")
        with self.assertRaises(ValueError):
            fv.images_for(P[:20], "F4")
        with self.assertRaises(ValueError):
            fv.images_for(P[:1] + [P[0]] + P[2:], "F4")

    def test_family_level(self):
        self.assertAlmostEqual(fv.ci_level(), 1 - 0.05 / 3)
        self.assertEqual(fv.NONINFERIORITY_MARGIN_PP, 3.0)


if __name__ == "__main__":
    unittest.main()
