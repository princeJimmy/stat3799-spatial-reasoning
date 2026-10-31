"""Offline invariants that protect the paid A/B/C experiment and its budget."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import requests

import keyframe_experiment as k
import run


class KeyframeExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.montage = self.root / "montage.jpg"
        Image.new("RGB", (96, 64), "white").save(self.montage)
        self.frames = []
        for i in range(8):
            p = self.root / f"{100 + i}.jpg"
            Image.new("RGB", (100, 80), (i * 25, 1, 2)).save(p)
            self.frames.append(dict(run.file_info(p), frame_id=str(100 + i)))
        self.scene = {"montage": run.file_info(self.montage), "frames": self.frames}
        self.case = {"case_id": "Q01", "sample_id": "scanqa:val:new_scene:1",
                     "scene_id": "new_scene", "qid": 1, "prompt": "How many chairs are in the room?"}
        self.plan = {"experiment": "keyframe20", "model": "qwen3-vl-plus", "endpoint": "https://example.invalid/v1/chat/completions",
                     "generation": copy.deepcopy(k.GENERATION), "max_new_attempts": 60}
        self.ids = [f["frame_id"] for f in self.frames]
        self.initial = {"status": "ok", "parsed": k.parse_output(json.dumps({
            "answer": "2", "selected_frame_ids": ["101", "106"], "check": "Check for duplicate chairs."}), "A", self.ids)}
        self.manifest = {"cases": [dict(self.case, case_id=f"Q{i:02}", sample_id=f"fixture:{i}", scene_id=f"new_scene_{(i-1)//2}")
                                   for i in range(1, 21)],
                         "scenes": {f"new_scene_{i}": copy.deepcopy(self.scene) for i in range(10)}}
        self.ledger = k.new_ledger(self.plan, self.manifest)
        self.ledger_path = self.root / "ledger.json"
        self.save = lambda value: k.atomic_json(self.ledger_path, value)
        self.save(self.ledger)
        self.net = patch.object(requests.sessions.Session, "request", side_effect=AssertionError("Network forbidden in offline tests"))
        self.net.start()
        self.addCleanup(self.net.stop)

    def request(self, arm="A"):
        return k.build_request(self.case, self.scene, arm, self.plan, None if arm == "A" else self.initial)

    @staticmethod
    def response(text=None, finish="stop", status=200, body=None):
        if body is None:
            text = text or '{"answer":"2","selected_frame_ids":["101"],"check":"Check obscured chair."}'
            body = {"id": "fixture-response", "model": "qwen3-vl-plus", "choices": [
                {"message": {"content": text}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}
        return Mock(status_code=status, headers={"x-request-id": "fixture-request"}, json=Mock(return_value=body))

    def call(self, post, cell="Q01_A", ledger=None):
        body, info = self.request(cell[-1])
        return k.execute_cell(self.ledger if ledger is None else ledger, cell, body, info,
                              "SECRET_TEST_KEY", self.plan, self.ids, self.save, post=post)

    def test_reviews_share_exact_initial_prompt_and_montage(self):
        b, bi = self.request("B"); c, ci = self.request("C")
        b, c = json.loads(b), json.loads(c)
        self.assertEqual(b["messages"][0]["content"], c["messages"][0]["content"][:2])
        self.assertEqual(bi["prompt"], ci["prompt"])
        self.assertEqual(bi["initial_context_sha256"], ci["initial_context_sha256"])
        self.assertEqual(bi["images"], ci["images"][:1])
        self.assertEqual([p["sha256"] for p in ci["images"][1:]], [self.frames[1]["sha256"], self.frames[6]["sha256"]])
        self.assertEqual(len(b["messages"][0]["content"]), 2)
        self.assertEqual(len(c["messages"][0]["content"]), 6)
        for name in k.GENERATION:
            self.assertEqual(b[name], c[name])

    def test_payload_uses_no_annotation_answers_or_object_ids(self):
        self.case.update(ref_captions=["SECRET_REFERENCE_X"], obj_id=1234567)
        for arm in k.ARMS:
            payload, info = self.request(arm)
            self.assertNotIn(b"SECRET_REFERENCE_X", payload)
            self.assertNotIn(b"1234567", payload)
            self.assertNotIn("SECRET_REFERENCE_X", json.dumps(info))

    def test_invalid_selection_preserves_count_but_prevents_C(self):
        for selected in (["999"], ["101", "101"], [], ["100", "101", "102"], [True], ["Frame 101"], "101"):
            with self.subTest(selected=selected):
                parsed = k.parse_output(json.dumps({"answer": "3", "selected_frame_ids": selected, "check": "Inspect."}), "A", self.ids)
                self.assertEqual(parsed["answer"], "3")
                self.assertEqual(parsed["selection_status"], "invalid")
                self.initial["parsed"] = parsed
                self.request("B")
                with self.assertRaisesRegex(ValueError, "invalid_frame_selection"):
                    self.request("C")

    def test_zero_and_UNKNOWN_are_distinct_valid_answers(self):
        for value, normalized in [(0,"0"),("0","0"),("003","3"),("UNKNOWN","UNKNOWN")]:
            obj = k.parse_output(json.dumps({"answer": value, "note": "Inspect."}), "B", [])
            self.assertEqual(obj["answer"], normalized)
        for bad in (True, -1, 2.5, "two", "unknown", "2 chairs", None):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                k.parse_output(json.dumps({"answer": bad, "note": "Inspect."}), "B", [])

    def test_only_full_json_or_single_fenced_block_is_accepted(self):
        valid = '{"answer":"1","note":"Inspect."}'
        self.assertEqual(k.parse_output("```json\n" + valid + "\n```", "B", [])["answer"], "1")
        for text in ("Answer: " + valid, valid + " trailing", '{"answer":"1"}', valid[:-1]+',"unexpected":1}'):
            with self.assertRaises(ValueError):
                k.parse_output(text, "B", [])

    def test_changed_original_or_out_of_scene_id_cannot_reach_request(self):
        self.initial["parsed"]["selected_frame_ids"] = ["999"]
        with self.assertRaises(KeyError):
            self.request("C")
        self.initial["parsed"]["selected_frame_ids"] = ["101"]
        Image.new("RGB", (100, 80), "red").save(self.frames[1]["path"])
        with self.assertRaisesRegex(ValueError, "frozen_image_changed"):
            self.request("C")

    def test_manifest_checks_prior_scenes_hashes_and_gt_fields(self):
        self.assertTrue(k.validate_manifest(self.manifest))
        changed = copy.deepcopy(self.manifest)
        changed["cases"][0]["ref_captions"] = ["SECRET_REFERENCE_X"]
        with self.assertRaisesRegex(ValueError, "reference_bearing"):
            k.validate_manifest(changed)
        changed = copy.deepcopy(self.manifest)
        changed["scenes"]["scene0011_00"] = changed["scenes"].pop("new_scene_0")
        for case in changed["cases"]:
            if case["scene_id"] == "new_scene_0": case["scene_id"] = "scene0011_00"
        with self.assertRaisesRegex(ValueError, "old_or_unused_scene"):
            k.validate_manifest(changed)
        Image.new("RGB", (96, 64), "red").save(self.montage)
        with self.assertRaisesRegex(ValueError, "frozen_image_changed"):
            k.validate_manifest(self.manifest)

    def test_reservation_is_persisted_before_post_and_no_redirect(self):
        def post(url, **kwargs):
            saved = run.read_json(self.ledger_path)["records"]["Q01_A"]
            self.assertEqual(saved["status"], "attempt_started")
            self.assertTrue(saved["api_called"])
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer SECRET_TEST_KEY")
            return self.response()
        self.assertEqual(self.call(post)["answer"], "2")
        self.assertNotIn("SECRET_TEST_KEY", self.ledger_path.read_text())

    def test_successful_cell_resumes_without_repeating_request(self):
        post = Mock(return_value=self.response())
        self.call(post)
        self.call(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_timeout_consumes_opportunity_and_is_not_retried(self):
        post = Mock(side_effect=requests.Timeout("SECRET_TEST_KEY"))
        self.assertEqual(self.call(post)["status"], "transport_error")
        self.call(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()
        self.assertNotIn("SECRET_TEST_KEY", self.ledger_path.read_text())

    def test_reserved_interrupted_call_is_closed_without_post(self):
        self.ledger["records"]["Q01_A"].update(status="attempt_started", api_called=True)
        post = Mock(side_effect=AssertionError("Must not retry interrupted request"))
        record = self.call(post)
        self.assertEqual(record["status"], "transport_error")
        self.assertEqual(record["billing_status"], "unknown_possible_charge")
        post.assert_not_called()

    def test_http_error_secret_redaction_and_usage_preservation(self):
        body={"error":{"code":"AccessDenied","message":"SECRET_TEST_KEY"},"usage":{"prompt_tokens":3,"completion_tokens":0}}
        record = self.call(Mock(return_value=self.response(status=403, body=body)))
        self.assertEqual(record["status"], "http_error")
        self.assertEqual(record["usage"]["prompt_tokens"], 3)
        self.assertNotIn("SECRET_TEST_KEY", self.ledger_path.read_text())

    def test_truncation_and_invalid_selection_do_not_trigger_another_A(self):
        post=Mock(return_value=self.response(finish="length"))
        record=self.call(post)
        self.assertEqual(record["status"], "invalid_or_truncated_response")
        self.assertIsNone(record["answer"])
        self.call(post)
        post.assert_called_once()

    def test_budget_cap_checks_before_post_and_save_failure_prevents_post(self):
        self.plan["max_new_attempts"] = 1
        self.ledger["records"]["Q02_A"].update(status="ok", api_called=True)
        post = Mock()
        with self.assertRaisesRegex(ValueError, "budget_exhausted"):
            self.call(post)
        post.assert_not_called()
        self.plan["max_new_attempts"] = 60
        self.save = Mock(side_effect=OSError("unwritable fixture"))
        with self.assertRaises(OSError): self.call(post)
        post.assert_not_called()

    def test_blocked_review_consumes_no_request_and_preserves_denominator(self):
        result = k.blocked(self.ledger, "Q01_C", "invalid_frame_selection", self.save)
        self.assertFalse(result["api_called"])
        self.assertEqual(result["status"], "blocked_initial")
        self.assertEqual(len(self.ledger["records"]), 60)


if __name__ == "__main__":
    unittest.main()
