"""Offline end-to-end tests for fresh40 with synthetic images and a fake API.

Fake model answers do not depend on references; results here are pipeline
checks only, never visual accuracy.
"""
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

import run
import keyframe_assets as shared
import fresh_validation_assets as assets
import fresh_validation_experiment as fx
import fresh_validation_analysis as fa
import integration_protocol as protocol
import ledger_protocol as lp

SELECTION = assets.OUT / "selection.json"


class FakeResponse:
    status_code = 200
    headers = {"x-request-id": "fake"}

    def __init__(self, text):
        self.body = {"id": "r", "model": "fake", "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050},
                     "choices": [{"finish_reason": "stop", "message": {"content": text}}]}

    def json(self):
        return self.body


def fake_post(url, headers, data, timeout, allow_redirects):
    payload = json.loads(data)
    text = payload["messages"][0]["content"][0]["text"]
    allowed = json.loads(text.split("Allowed frame IDs: ")[1].split("\n")[0])
    if text.startswith(lp.LEDGER_INSTRUCTION[:40]):
        assert payload["max_tokens"] == fx.E_MAX_TOKENS
        out = {"target": "x", "instances": [{"id": "I1", "desc": "a", "frames": allowed[:2]},
                                             {"id": "I2", "desc": "b", "frames": allowed[2:3]},
                                             {"id": "I3", "desc": "c", "frames": allowed[3:4]}],
               "rejected": [{"desc": "same a", "why": "duplicate_of:I1", "frames": allowed[4:5]}], "answer": "3"}
    elif text.startswith(protocol.INTEGRATION_INSTRUCTION[:40]):
        assert payload["max_tokens"] == 256
        out = {"answer": "3", "unit": "u", "anchor": "none", "scope": "room", "changed": True,
               "changes": [{"op": "add", "subject": "c", "reason": "new_visible", "frames": allowed[:1], "evidence": "seen"}],
               "global_frames": allowed[:2], "global_note": "n"}
    else:
        out = {"answer": "2", "selected_frame_ids": allowed[:2], "check": "c"}
    return FakeResponse(json.dumps(out))


def build_fake_manifest(out):
    selection = json.loads(SELECTION.read_text())
    scenes = {}
    for scene_id, sel in selection["scenes"].items():
        frames = []
        for i, frame_id in enumerate(sel["frame_ids"]):
            path = out / "img" / scene_id / f"{frame_id}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (64, 48), (i * 30, 10, 200)).save(path)
            frames.append({"frame_id": frame_id, **shared.image_info(path)})
        scenes[scene_id] = {"frames": frames,
                            "montage": shared.montage([Path(f["path"]) for f in frames], out / "assets" / scene_id / "m.jpg")}
    manifest = {"experiment": assets.EXPERIMENT, "cases": selection["cases"], "scenes": scenes,
                "selection": selection["selection"]}
    (out / "inference_manifest.json").write_text(json.dumps(manifest))
    (out / "PREREGISTRATION.txt").write_text("test prereg")
    prior = run.read_json(fx.PRIOR_PLAN)
    env = out / "env"
    env.write_text(f"VLM_MODEL={prior['model']}\nVLM_API_URL={prior['endpoint']}\nDASHSCOPE_API_KEY=sk-test\n")
    return env


class FreshValidationTests(unittest.TestCase):
    def test_selection_is_fresh_and_answer_free(self):
        s = json.loads(SELECTION.read_text())
        self.assertEqual(len(s["cases"]), 40)
        self.assertEqual(len(s["scenes"]), 20)
        self.assertFalse(set(s["scenes"]) & set(s["selection"]["excluded_prior_scenes"]))
        for m in assets.PRIOR_MANIFESTS:
            self.assertFalse(set(s["scenes"]) & set(json.loads((assets.ROOT / m).read_text())["scenes"]))
        text = SELECTION.read_text()
        for word in ("ref_captions", "obj_id\"", "\"answers\""):
            self.assertNotIn(word, text)
        assets.freeze_selection()  # source hashes verify with relative paths

    def test_end_to_end_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake_manifest(out)
            fx.freeze(out, env)
            fx.preflight(run.read_json(out / "plan.json"), run.read_json(out / "inference_manifest.json"), out)
            fx.execute(out, env, post=fake_post)
            ledger = run.read_json(out / "ledger.json")
            self.assertEqual(sum(r["api_called"] for r in ledger["records"].values()), 120)
            self.assertTrue(all(r["status"] == "ok" for r in ledger["records"].values()))
            self.assertEqual(ledger["records"]["Q01_E"]["parsed"]["duplicate_rejections"], 1)
            # Rerun never re-posts finished cells.
            fx.execute(out, env, post=lambda *a, **k: self.fail("reposted"))
            report = fa.score(out)
            self.assertTrue(run.read_json(out / "decisions.json")["written_before_reference_access"])
            self.assertEqual(report["rules"]["keep_A"]["correct"], report["arms"]["A"]["correct"])
            self.assertEqual(report["rules"]["take_E"]["correct"], report["arms"]["E"]["correct"])
            self.assertEqual(report["rules"]["increase_new_visible"]["accepted_changes"], 40)
            self.assertEqual(report["rules"]["no_decrease_control"]["accepted_changes"], 40)
            self.assertIn("H1", (out / "paired_results.txt").read_text(encoding="utf-8"))

    def test_scoring_refuses_before_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake_manifest(out)
            fx.freeze(out, env)
            fx.execute(out, env, max_cells=2, post=fake_post)
            with self.assertRaisesRegex(ValueError, "reference_unopened"):
                fa.score(out)

    def test_prereg_change_blocks_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake_manifest(out)
            fx.freeze(out, env)
            (out / "PREREGISTRATION.txt").write_text("edited after freeze")
            with self.assertRaisesRegex(ValueError, "preregistration_changed"):
                fx.execute(out, env, post=fake_post)

    def test_e_selector_rules(self):
        a = {"status": "ok", "answer": "3"}
        d = {"status": "ok", "answer": "2"}
        e_up = {"status": "ok", "answer": "4", "parsed": {"metadata_valid": False}}
        e_down = {"status": "ok", "answer": "2", "parsed": {"metadata_valid": True}}
        self.assertEqual(fa.select_e("E_increase_only", a, d, e_up)["answer"], "4")
        self.assertEqual(fa.select_e("E_increase_only", a, d, e_down)["answer"], "3")
        self.assertEqual(fa.select_e("E_metadata", a, d, e_up)["answer"], "3")
        self.assertEqual(fa.select_e("E_metadata", a, d, e_down)["answer"], "2")
        self.assertEqual(fa.select_e("DE_agree", a, d, e_down)["answer"], "2")
        self.assertEqual(fa.select_e("DE_agree", a, d, e_up)["answer"], "3")
        failed = {"status": "invalid_output", "answer": None}
        self.assertEqual(fa.select_e("take_E", a, d, failed)["status"], "invalid_output")
        self.assertEqual(fa.select_e("E_metadata", a, d, failed)["answer"], "3")

    def test_sign_test(self):
        self.assertIsNone(fa.sign_test(0, 0))
        self.assertAlmostEqual(fa.sign_test(5, 0), 0.0625)
        self.assertEqual(fa.sign_test(2, 2), 1.0)


if __name__ == "__main__":
    unittest.main()
