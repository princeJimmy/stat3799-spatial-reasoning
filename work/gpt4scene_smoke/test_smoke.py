"""Local correctness checks. Fixtures are not predictions from a real VLM."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import run


class SmokeTests(unittest.TestCase):
    def test_default_config_prefers_local_and_falls_back_to_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / ".env"
            local = root / ".env.local"
            legacy.write_text("VLM_MODEL=legacy-model\n")
            with patch.object(run, "ROOT", root), patch.dict(run.os.environ, {}, clear=True):
                self.assertEqual(run.load_config()["VLM_MODEL"], "legacy-model")
                local.write_text("VLM_MODEL=local-model\n")
                self.assertEqual(run.load_config()["VLM_MODEL"], "local-model")
                self.assertEqual(run.load_config(legacy)["VLM_MODEL"], "legacy-model")
                with patch.dict(run.os.environ, {"VLM_MODEL": "environment-model"}):
                    self.assertEqual(run.load_config()["VLM_MODEL"], "environment-model")

    def test_dry_run_uses_default_config_without_network_or_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "fixture.jpg"
            Image.new("RGB", (32, 32), "white").save(image)
            run.write_json(root / "case.json", {"prompt": "What color is the chair?", "sample_id": "fixture"})
            run.write_json(root / "prepared.json", {"api_images": {
                "frames": {"path": str(image)}, "bev": {"path": str(image)}}})
            (root / ".env.local").write_text("VLM_MODEL=qwen3-vl-plus\nVLM_API_URL=https://example.com/v1/chat/completions\n")
            args = SimpleNamespace(output=str(root), env_file=None, model=None, endpoint=None,
                                   provider="qwen", condition="frames_bev", max_tokens=256, dry_run=True)
            with patch.object(run, "ROOT", root), patch.dict(run.os.environ, {}, clear=True), \
                    patch.object(run.requests, "post") as post, patch("builtins.print"):
                run.infer(args)
            post.assert_not_called()
            info = run.read_json(root / "request_info_qwen_frames_bev.json")
            self.assertFalse(info["api_called"])
            self.assertEqual(info["image_count"], 2)

    def test_config_values_are_literal_and_environment_overrides_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text('# local config\nDASHSCOPE_API_KEY="fixture-secret"\nVLM_MODEL=qwen3-vl-plus\nVLM_API_URL=https://example.com/v1/chat/completions\n')
            with patch.dict(run.os.environ, {"VLM_MODEL": "environment-model"}, clear=True):
                config = run.load_config(path)
            self.assertEqual(config["DASHSCOPE_API_KEY"], "fixture-secret")
            self.assertEqual(config["VLM_MODEL"], "environment-model")
            path.write_text("DASHSCOPE_API_KEY=$(this-must-not-execute)\n")
            with patch.dict(run.os.environ, {}, clear=True):
                self.assertEqual(run.load_config(path)["DASHSCOPE_API_KEY"], "$(this-must-not-execute)")

    def test_strict_scoring_rejects_negation_substrings_and_empty_answers(self):
        cases = [(" BROWN. ", ["dark brown", "brown"], 1),
                 ("dark brown", ["dark brown", "brown"], 1),
                 ("white", ["dark brown", "brown"], 0),
                 (" \t\n", ["brown"], 0), ("not brown", ["brown"], 0),
                 ("brown", ["brownish"], 0), ("two", ["2"], 1),
                 ("TV", ["tv"], 1), ("anything", [""], 0)]
        for pred, refs, expected in cases:
            with self.subTest(pred=pred):
                self.assertEqual(run.score_answer(pred, refs)["normalized_em"], expected)

    def test_question_request_never_contains_answer_or_gt_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "fixture.jpg"
            Image.new("RGB", (32, 32), "white").save(image)
            case = {"prompt": "What color is the chair?", "ref_captions": ["SECRET_REFERENCE_947"], "obj_id": 947}
            prepared = {"api_images": {"frames": {"path": str(image)}, "bev": {"path": str(image)}}}
            for provider in ["qwen", "openai", "gemini"]:
                body, images = run.make_request(case, prepared, provider, "fixture-model", "frames_bev", 256)
                serialized = json.dumps(body)
                self.assertNotIn("SECRET_REFERENCE_947", serialized)
                self.assertNotIn("ref_captions", serialized)
                self.assertNotIn("obj_id", serialized)
                self.assertEqual(len(images), 2)

    def test_uniform_frame_selection_is_stable_and_includes_endpoints(self):
        paths = list(range(32))
        self.assertEqual(run.select_frames(paths, 8), [0, 4, 9, 13, 18, 22, 27, 31])
        self.assertEqual(run.select_frames(paths, 1), [0])
        with self.assertRaises(ValueError):
            run.select_frames(paths, 33)

    def test_gemini_thoughts_are_not_scored_as_answers(self):
        body = {"candidates": [{"content": {"parts": [{"thought": True, "text": "thinking"}, {"text": "brown"}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 100}}
        pred, usage, _, finish = run.parse_response("gemini", body)
        self.assertEqual(pred, "brown")
        self.assertEqual(finish, "STOP")
        self.assertEqual(usage["promptTokenCount"], 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
