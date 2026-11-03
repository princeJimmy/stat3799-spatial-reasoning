import json
import unittest

import objlist_v1 as ol


class ObjectListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(ol.LISTS.read_text())

    def test_covers_all_dev_and_test_scenes(self):
        scenes = {r["scene_id"] for r in json.loads(ol.DEV_SET.read_text())} | \
                 {r["scene_id"] for r in json.loads(ol.TEST_SET.read_text())}
        self.assertEqual(set(self.data["lists"]), scenes)
        self.assertEqual(self.data["source_sha256"], ol.sha(ol.ATTRS))

    def test_rows_have_no_reference_or_structural_fields(self):
        for rows in self.data["lists"].values():
            for r in rows:
                self.assertEqual(set(r), {"id", "label", "center", "size"})
                self.assertLess(r["id"], ol.MAX_WITH_BOX)
                self.assertNotIn(r["label"].lower(), ol.STRUCTURAL)

    def test_known_ids_match_alignment_check(self):
        rows = {r["id"]: r["label"] for r in self.data["lists"]["scene0011_00"]}
        for i in (2, 3, 5, 9, 10, 11, 12, 13):
            self.assertEqual(rows[i], "chair")
        self.assertEqual(rows[23], "table")
        self.assertNotIn(93, rows)  # exact duplicate of chair 4

    def test_dedupe_rule(self):
        rows = [{"id": 1, "label": "Chair", "center": [0, 0, 0.5], "size": [1, 1, 1]},
                {"id": 7, "label": "chair", "center": [0.1, 0.1, 0.5], "size": [1, 1, 1]},
                {"id": 8, "label": "chair", "center": [1.0, 0, 0.5], "size": [1, 1, 1]},
                {"id": 9, "label": "table", "center": [0, 0, 0.5], "size": [1, 1, 1]}]
        kept, dropped = ol.dedupe(rows)
        self.assertEqual([r["id"] for r in kept], [1, 8, 9])
        self.assertEqual(dropped, [{"id": 7, "duplicate_of": 1}])

    def test_format(self):
        rows = [{"id": 5, "label": "chair", "center": [1.234, -0.05, 0.5], "size": [0.5, 0.6, 1.0]}]
        text = ol.format_list(rows)
        self.assertTrue(text.startswith(ol.HEADER_COORDS))
        self.assertIn("OBJ005 chair (x=1.2, y=-0.1, z=0.5; size 0.5x0.6x1.0)", text)
        self.assertIn("OBJ005 chair", ol.format_list(rows, coords=False))
        self.assertNotIn("x=", ol.format_list(rows, coords=False))
        prompt = ol.with_list("What is next to the sink?", rows)
        self.assertTrue(prompt.endswith("\n\nWhat is next to the sink?"))

    def test_images_for(self):
        paths = ["/x/P_00_scene_3D_with_text.jpg", "/x/P_01_0.jpg", "/x/P_02_9.jpg"]
        self.assertEqual(ol.images_for(paths, False), paths)
        self.assertEqual(ol.images_for(paths, True), paths[1:])
        with self.assertRaises(ValueError):
            ol.images_for(paths[1:], True)

    def test_variants_fixed(self):
        self.assertEqual(set(ol.VARIANTS), {"L1", "L2", "L3", "L4"})
        self.assertTrue(ol.VARIANTS["L3"]["drop_bev"] and ol.VARIANTS["L3"]["input"] == "frames16")


if __name__ == "__main__":
    unittest.main()
