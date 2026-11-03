"""Offline tests for spatial40: scoring, parsing, retry policy, end-to-end with a fake API."""
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
import requests

import run
import keyframe_assets as shared
import spatial_assets as assets
import spatial_experiment as sx
import spatial_analysis as sa
import spatial_scoring as sc

SELECTION = assets.OUT / "selection.json"
IDS = ["10", "20", "30", "40", "50", "60", "70", "80"]


class ScoringTests(unittest.TestCase):
    def test_lenient_matches(self):
        self.assertTrue(sc.phrase_match("right side", "to right of it"))
        self.assertTrue(sc.phrase_match("trash can", "the trash cans"))
        self.assertTrue(sc.phrase_match("couch", "sofa"))
        self.assertTrue(sc.phrase_match("night stand", "nightstand"))
        self.assertTrue(sc.phrase_match("table", "brown table"))
        self.assertTrue(sc.phrase_match("shelves", "shelf"))
        self.assertFalse(sc.phrase_match("chair", "table"))
        self.assertFalse(sc.phrase_match("left", "right"))
        self.assertFalse(sc.phrase_match("the", "a"))

    def test_score_statuses(self):
        self.assertEqual(sc.score("UNKNOWN", ["chair"]), {"lenient": False, "strict": False, "answer_status": "unknown"})
        self.assertFalse(sc.score("chair", ["chair"], status="transport_error")["lenient"])
        s = sc.score("Brown Table", ["brown table"])
        self.assertTrue(s["strict"] and s["lenient"])
        s = sc.score("table", ["brown table"])
        self.assertTrue(s["lenient"] and not s["strict"])

    def test_same_answer(self):
        self.assertTrue(sc.same_answer("the trash can", "trash cans"))
        self.assertFalse(sc.same_answer("chair", "table"))
        self.assertTrue(sc.same_answer("unknown", "UNKNOWN"))


class ParseTests(unittest.TestCase):
    def test_initial(self):
        p = sx.parse_output(json.dumps({"answer": "lamp", "selected_frame_ids": ["10", 20], "check": "c"}), "A", IDS)
        self.assertEqual((p["answer"], p["selection_status"], p["selected_frame_ids"]), ("lamp", "ok", ["10", "20"]))
        bad = sx.parse_output(json.dumps({"answer": "lamp", "selected_frame_ids": ["99"], "check": "c"}), "A", IDS)
        self.assertEqual(bad["selection_status"], "invalid")

    def test_long_answer_invalid(self):
        with self.assertRaises(ValueError):
            sx.parse_output(json.dumps({"answer": " ".join(["word"] * 13), "note": "n"}), "R", IDS, "lamp")

    def test_structured_audit(self):
        good = {"answer": "sofa", "anchor": "table", "relation": "next to", "frames": ["10"], "changed": True, "note": "n"}
        p = sx.parse_output(json.dumps(good), "S", IDS, "chair")
        self.assertTrue(p["metadata_valid"] and p["answer_changed"])
        wrong = dict(good, changed=False, frames=["99"])
        p = sx.parse_output(json.dumps(wrong), "S", IDS, "chair")
        self.assertFalse(p["metadata_valid"])
        self.assertEqual(p["answer"], "sofa")


class FakeResponse:
    status_code = 200
    headers = {}

    def __init__(self, text):
        self.body = {"id": "x", "usage": {"prompt_tokens": 900, "completion_tokens": 40, "total_tokens": 940},
                     "choices": [{"finish_reason": "stop", "message": {"content": text}}]}

    def json(self):
        return self.body


class FakeAPI:
    def __init__(self, fail_first=()):
        self.fail_first, self.calls, self.failed = set(fail_first), 0, set()

    def __call__(self, url, headers, data, timeout, allow_redirects):
        self.calls += 1
        payload = json.loads(data)
        text = payload["messages"][0]["content"][0]["text"]
        question = text.split("Question: ")[1].split("\n")[0]
        key = (text[:30], question)
        if key in self.fail_first and key not in self.failed:
            self.failed.add(key)
            raise requests.ReadTimeout("fake")
        allowed = json.loads(text.split("Allowed frame IDs: ")[1].split("\n")[0])
        if text.startswith(sx.INITIAL_INSTRUCTION[:40]):
            out = {"answer": "chair", "selected_frame_ids": allowed[:1], "check": "c"}
        elif text.startswith(sx.REVIEW_INSTRUCTION[:40]):
            out = {"answer": "chair", "note": "same"}
        else:
            out = {"answer": "table", "anchor": "a", "relation": "next to", "frames": allowed[:1], "changed": True, "note": "n"}
        return FakeResponse(json.dumps(out))


def build_fake(out):
    selection = json.loads(SELECTION.read_text())
    scenes = {}
    for scene_id, sel in selection["scenes"].items():
        frames = []
        for i, frame_id in enumerate(sel["frame_ids"]):
            path = out / "img" / scene_id / f"{frame_id}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (64, 48), (i * 30, 50, 90)).save(path)
            frames.append({"frame_id": frame_id, **shared.image_info(path)})
        scenes[scene_id] = {"frames": frames, "montage": shared.montage([Path(f["path"]) for f in frames], out / "m" / scene_id / "m.jpg")}
    (out / "inference_manifest.json").write_text(json.dumps({"experiment": assets.EXPERIMENT, "cases": selection["cases"],
                                                             "scenes": scenes, "selection": selection["selection"]}))
    (out / "PREREGISTRATION.txt").write_text("test")
    prior = run.read_json(sx.PRIOR_PLAN)
    env = out / "env"
    env.write_text(f"VLM_MODEL={prior['model']}\nVLM_API_URL={prior['endpoint']}\nDASHSCOPE_API_KEY=sk-test\n")
    return env


class EndToEndTests(unittest.TestCase):
    def test_selection_is_fresh_and_answer_free(self):
        s = json.loads(SELECTION.read_text())
        self.assertEqual((len(s["cases"]), len(s["scenes"])), (40, 20))
        self.assertFalse(set(s["scenes"]) & set(s["selection"]["excluded_prior_scenes"]))
        self.assertEqual(len(s["selection"]["excluded_prior_scenes"]), 43)
        self.assertTrue(all(assets.question_type(c["prompt"]) for c in s["cases"]))
        self.assertNotIn("ref_captions", SELECTION.read_text())
        assets.freeze_selection()

    def test_run_with_one_retry_and_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake(out)
            sx.freeze(out, env)
            q1 = json.loads(SELECTION.read_text())["cases"][0]["prompt"]
            q2 = json.loads(SELECTION.read_text())["cases"][1]["prompt"]
            api = FakeAPI(fail_first={(sx.INITIAL_INSTRUCTION[:30], q1), (sx.REVIEW_INSTRUCTION[:30], q2)})
            sx.execute(out, env, post=api, sleep=lambda s: None)
            ledger = run.read_json(out / "ledger.json")
            self.assertTrue(all(r["status"] == "ok" for r in ledger["records"].values()))
            self.assertEqual(len(ledger["records"]["Q01_A"]["attempts"]), 2)
            self.assertEqual(api.calls, 122)
            sx.execute(out, env, post=lambda *a, **kw: self.fail("reposted"), sleep=lambda s: None)
            report = sa.score(out)
            self.assertEqual(report["transport_retries_used"], 2)
            g = report["by_group"]["all"]["lenient"]
            self.assertEqual(g["rule_keep_A"], g["A"])
            self.assertEqual(g["rule_take_S"], g["S"])
            self.assertEqual(g["rule_S_valid"], g["S"])  # every fake S change is metadata-valid
            self.assertIn("H2", (out / "paired_results.txt").read_text(encoding="utf-8"))

    def test_second_transport_failure_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake(out)
            sx.freeze(out, env)

            def always_timeout(*a, **kw):
                raise requests.ConnectionError("down")
            sx.execute(out, env, max_cells=1, post=always_timeout, sleep=lambda s: None)
            rec = run.read_json(out / "ledger.json")["records"]["Q01_A"]
            self.assertEqual((rec["status"], len(rec["attempts"])), ("transport_error", 2))
            with self.assertRaisesRegex(ValueError, "reference_unopened"):
                sa.score(out)

    def test_http_error_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake(out)
            sx.freeze(out, env)

            class R500(FakeResponse):
                status_code = 500
            sx.execute(out, env, max_cells=1, post=lambda *a, **kw: R500("x"), sleep=lambda s: None)
            rec = run.read_json(out / "ledger.json")["records"]["Q01_A"]
            self.assertEqual((rec["status"], len(rec["attempts"])), ("http_error", 1))

    def test_prereg_change_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            env = build_fake(out)
            sx.freeze(out, env)
            (out / "PREREGISTRATION.txt").write_text("edited")
            with self.assertRaisesRegex(ValueError, "preregistration_changed"):
                sx.execute(out, env, post=FakeAPI())


if __name__ == "__main__":
    unittest.main()
