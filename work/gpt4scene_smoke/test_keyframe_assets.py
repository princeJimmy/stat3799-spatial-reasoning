"""Meaningful offline invariants: no reference selection, stable frame layout."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
import keyframe_assets as assets


class SelectionTests(unittest.TestCase):
    def data(self):
        rows = []
        published = {}
        for n in range(12):
            scene = f"scene{1000+n:04d}_00"
            published[scene] = [f"data/images_2D/val/marked/{scene}/{i}.jpg" for i in range(32)]
            for q in range(3):
                rows.append({"scene_id": scene, "qid": n * 10 + q, "prompt": f"How many chairs near item {q}?",
                             "ref_captions": [str(q)], "obj_id": q})
            rows.append({"scene_id": scene, "qid": n * 10 + 9, "prompt": "What color is the chair?",
                         "ref_captions": ["blue"], "obj_id": 9})
        return rows, published

    def test_answers_and_obj_id_cannot_change_selection(self):
        rows, published = self.data()
        a, _ = assets.choose_cases(rows, published, [])
        changed = copy.deepcopy(rows)
        for row in changed:
            row["ref_captions"] = ["ENTIRELY DIFFERENT"]
            row["obj_id"] = -9999
        b, _ = assets.choose_cases(changed, published, [])
        self.assertEqual(a, b)
        self.assertEqual(len(a), 20)
        self.assertEqual(len({c["scene_id"] for c in a}), 10)
        for case in a:
            self.assertNotIn("ref_captions", case)
            self.assertNotIn("obj_id", case)

    def test_exclusion_and_question_type(self):
        rows, published = self.data()
        cases, _ = assets.choose_cases(rows, published, ["scene1000_00", "scene1001_00"])
        self.assertFalse({"scene1000_00", "scene1001_00"} & {c["scene_id"] for c in cases})
        self.assertTrue(all(c["prompt"].startswith("How many") for c in cases))
        self.assertEqual(len({c["sample_id"] for c in cases}), 20)
        with self.assertRaises(ValueError):
            assets.choose_cases(rows, published, list(published))

    def test_same_question_order_same_manifest(self):
        rows, published = self.data()
        self.assertEqual(assets.choose_cases(rows, published, []), assets.choose_cases(rows, published, []))

    def test_frames_exact_uniform_published_order(self):
        paths = ["data/images_3D/bev.jpg"] + [f"data/images_2D/scene/{n}.jpg" for n in range(32)]
        selected, indices, count = assets.choose_frames(paths)
        self.assertEqual(indices, [0, 4, 9, 13, 18, 22, 27, 31])
        self.assertEqual([Path(p).stem for p in selected], [str(i) for i in indices])
        self.assertEqual(count, 32)

    def test_frames_reject_duplicates_or_short_inputs(self):
        with self.assertRaises(ValueError): assets.choose_frames(["data/images_2D/scene/1.jpg"] * 8)
        with self.assertRaises(ValueError): assets.choose_frames(["data/images_2D/scene/1.jpg"])

    def test_montage_reads_original_and_keeps_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            paths = []
            for i in range(8):
                path = directory / f"{i * 100}.jpg"
                Image.new("RGB", (1296, 968), (i * 30, 30, 10)).save(path)
                paths.append(path)
            result = assets.montage(paths, directory / "montage.jpg")
            self.assertEqual(result["dimensions"], [1024, 556])
            with Image.open(result["path"]) as image:
                self.assertAlmostEqual(image.getpixel((128, 150))[0], 0, delta=6)
                self.assertAlmostEqual(image.getpixel((896, 428))[0], 210, delta=6)

    def test_budget_counts_reserved_even_when_no_response(self):
        budget = assets.ConcurrentBudget(8, 12)
        budget.reserve(8)
        self.assertEqual(budget.received, 0)
        with self.assertRaises(Exception): budget.reserve(5)
        budget.reserve(4)
        with self.assertRaises(Exception): budget.reserve(1)


if __name__ == "__main__":
    unittest.main()
