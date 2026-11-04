import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import factors_v1 as fx
import marker_removal as mr

P = ["/x/P_00_scene0019_00_3D_with_text.jpg"] + [f"/x/P_{i+1:02d}_{i*10}.jpg" for i in range(32)]
U = {p: p.replace("/x/", "/u/") for p in P[1:]}


def synthetic_frame():
    img = np.full((968, 1296, 3), 200, np.uint8)
    cv2.rectangle(img, (100, 600), (600, 900), (60, 90, 120), -1)
    cv2.rectangle(img, (900, 100), (1250, 500), (30, 30, 170), -1)       # large red object, must stay
    for (x, y) in [(300, 300), (700, 650)]:
        cv2.circle(img, (x, y), 22, (0, 0, 140), -1)                     # marker disc (BGR)
        cv2.putText(img, "12", (x - 14, y + 8), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    for (x, y) in [(1000, 800), (1030, 800)]:                            # two overlapping markers
        cv2.circle(img, (x, y), 22, (0, 0, 140), -1)
    return img


class ConditionTests(unittest.TestCase):
    def test_design(self):
        self.assertEqual(len(fx.CONDITIONS), 9)
        self.assertEqual(sorted(fx.NEW), sorted(["M_B_8", "M_B_4", "M_N_8", "M_N_4", "U_N_32", "U_N_8", "U_N_4"]))
        self.assertTrue(all(not fx.CONDITIONS[c][1] for c in fx.CONDITIONS if c.startswith("U_")))

    def test_images(self):
        self.assertEqual(fx.images_for(P, "M_B_32"), P)
        self.assertEqual(len(fx.images_for(P, "M_B_8")), 9)
        self.assertEqual(fx.images_for(P, "M_N_4"), [P[1 + i] for i in (0, 10, 21, 31)])
        u4 = fx.images_for(P, "U_N_4", U)
        self.assertEqual(u4, [U[P[1 + i]] for i in (0, 10, 21, 31)])
        self.assertEqual(len(fx.images_for(P, "U_N_32", U)), 32)
        with self.assertRaises(ValueError):
            fx.images_for(P, "U_N_8")
        with self.assertRaises(ValueError):
            fx.images_for(P[1:], "M_B_8")


class MarkerRemovalTests(unittest.TestCase):
    def test_removes_markers_keeps_large_red(self):
        img = synthetic_frame()
        singles, clusters, _ = mr.find_markers(img, with_clusters=True)
        self.assertEqual(len(singles), 2)
        self.assertEqual(len(clusters), 1)
        out, info = mr.remove(img)
        self.assertEqual(info["residual_markers"], 0)
        self.assertTrue((out[300, 1100] == img[300, 1100]).all())      # red object untouched
        self.assertTrue((out[100:200, 100:200] == img[100:200, 100:200]).all())

    def test_scale_aware_at_512(self):
        img = cv2.resize(synthetic_frame(), (512, 382), interpolation=cv2.INTER_NEAREST)
        out, info = mr.remove(img)
        self.assertGreaterEqual(info["markers_removed"] + info["marker_clusters_removed"], 3)
        self.assertEqual(info["residual_markers"], 0)

    def test_unmarked_p_image_matches_p_resize(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "f.jpg", Path(tmp) / "u.jpg"
            cv2.imwrite(str(src), synthetic_frame())
            info = fx.make_unmarked_p_image(src, dst)
            with Image.open(dst) as im:
                self.assertEqual(im.size, (512, 382))
            self.assertEqual(info["residual_markers"], 0)


if __name__ == "__main__":
    unittest.main()
