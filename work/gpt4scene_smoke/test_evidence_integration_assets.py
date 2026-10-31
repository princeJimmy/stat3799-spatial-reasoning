"""Offline invariants for the held-out evidence-integration inputs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence_integration_assets as assets
import keyframe_assets as old


class AnswerGuard(dict):
    def __getitem__(self, key):
        if key in {"ref_captions", "obj_id", "answer", "answers"}:
            raise AssertionError("Selection inspected a forbidden reference field")
        return super().__getitem__(key)


class IntegrationSelectionTests(unittest.TestCase):
    def examples(self):
        rows, published = [], {}
        for n in range(15):
            scene = f"scene{2000+n:04d}_00"
            published[scene] = [f"data/images_2D/scene/{scene}/{f}.jpg" for f in range(32)]
            for q in range(3):
                rows.append(AnswerGuard(scene_id=scene, qid=n*10+q, prompt=f"How many chairs near item {q}?",
                                        ref_captions=[str(q)], obj_id=q))
            rows.append(AnswerGuard(scene_id=scene, qid=n*10+9, prompt="What color is the chair?"))
        return rows, published

    def test_never_reads_references_or_object_ids(self):
        rows, published = self.examples()
        cases, _ = assets.choose_cases(rows, published, [])
        self.assertEqual(len(cases), 20)
        self.assertTrue(all("ref_captions" not in c and "obj_id" not in c for c in cases))
        self.assertTrue(all(c["prompt"].startswith("How many") for c in cases))

    def test_all_exclusions_hold_with_exact_two_per_scene(self):
        rows, published = self.examples()
        excluded = list(published)[:5]
        cases, _ = assets.choose_cases(rows, published, excluded)
        scenes = [c["scene_id"] for c in cases]
        self.assertEqual(len(set(scenes)), 10)
        self.assertFalse(set(scenes) & set(excluded))
        self.assertTrue(all(scenes.count(scene) == 2 for scene in set(scenes)))
        self.assertEqual([c["case_id"] for c in cases], [f"Q{i:02d}" for i in range(1,21)])

    def test_new_seed_does_not_mutate_old_module_globals(self):
        before = (old.OUT, old.SEED, old.rank("scene", "scene2000_00"))
        rows, published = self.examples()
        self.assertEqual(assets.choose_cases(rows,published,[]), assets.choose_cases(rows,published,[]))
        self.assertEqual(before, (old.OUT, old.SEED, old.rank("scene", "scene2000_00")))
        self.assertNotEqual(assets.rank("scene", "scene2000_00"), before[2])

    def test_insufficient_new_scenes_errors_instead_of_replacement(self):
        rows, published = self.examples()
        with self.assertRaises(ValueError):
            assets.choose_cases(rows, published, list(published)[:6])

    def test_freeze_includes_old_manifest_and_detects_source_change(self):
        rows, published = self.examples()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            annotation, published_path, old_manifest = (root/name for name in ("annotation.json","published.json","old.json"))
            annotation.write_text(json.dumps(rows))
            published_path.write_text(json.dumps(published))
            old_manifest.write_text(json.dumps({"scenes": {"scene2000_00": {}, "scene2001_00": {}}}))
            with patch.object(old, "ANNOTATION", annotation), patch.object(old, "PUBLISHED", published_path), \
                 patch.object(old, "prior_experiment_scenes", return_value=(["scene2002_00"], [])), \
                 patch.object(assets, "OLD_MANIFEST", old_manifest):
                selected = assets.freeze_selection(root/"out")
                self.assertFalse(set(selected["scenes"]) & {"scene2000_00","scene2001_00","scene2002_00"})
                self.assertEqual(selected,assets.freeze_selection(root/"out"))
                frozen = (root/"out/selection.json").read_bytes()
                old_manifest.write_text(json.dumps({"scenes": {"scene2003_00": {}}}))
                with self.assertRaises(ValueError):
                    assets.freeze_selection(root/"out")
                self.assertEqual(frozen,(root/"out/selection.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
