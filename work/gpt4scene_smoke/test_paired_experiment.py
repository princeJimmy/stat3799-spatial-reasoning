"""Offline invariants for the paired pilot. Never loads real config or calls APIs."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import requests

import paired_experiment as paired
import run


class PairedExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.frames = self.root / "frames.jpg"
        self.bev = self.root / "bev.jpg"
        Image.new("RGB", (24, 24), "white").save(self.frames)
        Image.new("RGB", (24, 24), "black").save(self.bev)
        self.prepared = {"api_images": {
            "frames": run.file_info(self.frames), "bev": run.file_info(self.bev)}}
        self.case = {"sample_id": "scanqa:val:fixture:0", "scene_id": "fixture",
                     "qid": 0, "number": 1, "prompt": "Where is the chair?",
                     "ref_captions": ["SECRET_REFERENCE_947"], "obj_id": 947}
        self.plan = {"cases": [], "cells": [], "scenes": {"fixture": self.prepared},
                     "max_new_attempts": 19, "max_condition_cells": 20}
        for number in range(1, 11):
            case = dict(self.case, number=number, qid=number - 1,
                        sample_id=f"scanqa:val:fixture:{number - 1}")
            self.plan["cases"].append(case)
            for arm, condition in (("A", "frames"), ("B", "frames_bev")):
                payload, key = paired.request_for(case, self.prepared, condition)
                cell = {"cell_id": f"Q{number:02d}_{arm}", "number": number,
                        "arm": arm, "condition": condition, "sample_id": case["sample_id"],
                        "cache_key": key, "payload_sha256": hashlib.sha256(payload).hexdigest()}
                if number == 1 and arm == "B":
                    cell["reused_result"] = {"status": "ok", "pred": "SECRET_REFERENCE_947",
                                             "cache_key": key, "normalized_em": 0}
                self.plan["cells"].append(cell)
        self.ledger_path = self.root / "ledger.json"
        self.ledger = paired.new_ledger(self.plan)
        self.save = lambda ledger: paired.atomic_json(self.ledger_path, ledger)
        self.save(self.ledger)
        # A global guard makes accidental network use fail immediately.
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline test"))
        self.network.start()
        self.addCleanup(self.network.stop)

    @staticmethod
    def response(body=None, status=200):
        return Mock(status_code=status, headers={"x-request-id": "fixture-request"},
                    json=Mock(return_value=body if body is not None else {
                        "id": "fixture-response", "model": paired.MODEL,
                        "choices": [{"message": {"content": "SECRET_REFERENCE_947"},
                                     "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 2}}))

    def execute(self, post, cell_id="Q01_A", ledger=None, max_new=19):
        ledger = self.ledger if ledger is None else ledger
        return paired.execute_cell(ledger, cell_id, self.case, b"fixture-payload",
                                   "fixture-key", self.save, post=post, max_new=max_new)

    def test_payload_fairness_settings_and_no_gt_leakage(self):
        a, _ = paired.request_for(self.case, self.prepared, "frames")
        b, _ = paired.request_for(self.case, self.prepared, "frames_bev")
        first, second = json.loads(a), json.loads(b)
        for body in (first, second):
            self.assertEqual(body["model"], "qwen3-vl-plus")
            self.assertEqual(body["max_tokens"], 256)
            self.assertFalse(body["enable_thinking"])
            for omitted in ("temperature", "top_p", "seed"):
                self.assertNotIn(omitted, body)
            serialized = json.dumps(body)
            self.assertNotIn("SECRET_REFERENCE_947", serialized)
            self.assertNotIn("ref_captions", serialized)
            self.assertNotIn("obj_id", serialized)
        ac = first["messages"][0]["content"]
        bc = second["messages"][0]["content"]
        self.assertEqual((len(ac), len(bc)), (2, 3))
        self.assertEqual(ac[1], bc[1])

    def test_request_key_matches_legacy_exact_fingerprint(self):
        payload, key = paired.request_for(self.case, self.prepared, "frames_bev")
        legacy, _ = run.make_request(self.case, self.prepared, "qwen", paired.MODEL,
                                     "frames_bev", 256)
        serialized = json.dumps(legacy, ensure_ascii=False, sort_keys=True).encode()
        expected = hashlib.sha256((paired.ENDPOINT + "\nqwen\n" + self.case["sample_id"] +
                                   "\nframes_bev\n").encode() + serialized).hexdigest()
        self.assertEqual(payload, serialized)
        self.assertEqual(key, expected)

    def test_frozen_inputs_and_prompt_are_verified(self):
        self.assertEqual(len(paired.validate(self.plan)), 20)
        changed = copy.deepcopy(self.plan)
        changed["cases"][0]["prompt"] += " Changed."
        with self.assertRaisesRegex(ValueError, "Frozen request changed"):
            paired.validate(changed)
        Image.new("RGB", (24, 24), "red").save(self.frames)
        with self.assertRaisesRegex(ValueError, "Frozen input image changed"):
            paired.validate(self.plan)

    def test_exact_reuse_is_rescored_and_never_posts(self):
        post = Mock(side_effect=AssertionError("Cached cell must not call POST"))
        record = self.execute(post, "Q01_B")
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["normalized_em"], 1)
        self.assertTrue(record["reused"])
        self.assertFalse(record["new_api_attempt"])
        post.assert_not_called()

    def test_reservation_is_on_disk_before_post_and_success_persists(self):
        def post(*args, **kwargs):
            saved = run.read_json(self.ledger_path)["records"]["Q01_A"]
            self.assertEqual(saved["status"], "attempt_started")
            self.assertTrue(saved["new_api_attempt"])
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["data"], b"fixture-payload")
            return self.response()
        result = self.execute(post)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["normalized_em"], 1)
        self.assertEqual(run.read_json(self.ledger_path)["records"]["Q01_A"], result)

    def test_transport_failure_persists_and_restart_does_not_retry(self):
        post = Mock(side_effect=requests.Timeout("fixture timeout with fixture-key"))
        result = self.execute(post)
        self.assertEqual(result["status"], "transport_error")
        self.assertEqual(result["exception_class"], "Timeout")
        self.assertIsNone(result["normalized_em"])
        self.assertNotIn("fixture-key", self.ledger_path.read_text())
        self.execute(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_non_json_response_persists_and_restart_does_not_retry(self):
        response = self.response()
        response.json.side_effect = ValueError("invalid body")
        post = Mock(return_value=response)
        self.assertEqual(self.execute(post)["status"], "invalid_json_response")
        self.execute(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_malformed_response_and_truncation_are_not_scored(self):
        for body, expected in [({"choices": []}, "response_parse_error"),
                               ({"choices": [{"message": {"content": "SECRET_REFERENCE_947"},
                                              "finish_reason": "length"}]},
                                "invalid_or_truncated_response")]:
            with self.subTest(status=expected):
                ledger = paired.new_ledger(self.plan)
                result = self.execute(Mock(return_value=self.response(body)), ledger=ledger)
                self.assertEqual(result["status"], expected)
                self.assertIsNone(result["normalized_em"])

    def test_http_error_is_persisted_with_secret_redacted(self):
        post = Mock(return_value=self.response({"error": {
            "code": "RateLimit", "message": "bad credential fixture-key"}}, status=429))
        result = self.execute(post)
        self.assertEqual(result["status"], "http_error")
        self.assertEqual(result["request_id"], "fixture-request")
        self.assertNotIn("fixture-key", self.ledger_path.read_text())
        self.execute(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_interrupted_reserved_attempt_is_never_repeated(self):
        self.ledger["records"]["Q01_A"].update(status="attempt_started", new_api_attempt=True)
        self.save(self.ledger)
        post = Mock(side_effect=AssertionError("Interrupted attempt must not be retried"))
        result = self.execute(post, ledger=run.read_json(self.ledger_path))
        self.assertEqual(result["status"], "attempt_started")
        post.assert_not_called()

    def test_failed_reservation_cannot_reach_post(self):
        post = Mock()
        with self.assertRaises(OSError):
            paired.execute_cell(self.ledger, "Q01_A", self.case, b"fixture", "fixture-key",
                                Mock(side_effect=OSError("disk unavailable")), post=post)
        post.assert_not_called()

    def test_nineteen_new_attempts_and_reused_cell_total_twenty(self):
        post = Mock(return_value=self.response())
        for cell in self.plan["cells"]:
            self.execute(post, cell["cell_id"])
        self.assertEqual(post.call_count, 19)
        self.assertEqual(sum(r["new_api_attempt"] for r in self.ledger["records"].values()), 19)
        restarted = run.read_json(self.ledger_path)
        for cell in self.plan["cells"]:
            self.execute(post, cell["cell_id"], ledger=restarted)
        self.assertEqual(post.call_count, 19)
        extra = copy.deepcopy(restarted["records"]["Q01_A"])
        extra.update(status="pending", new_api_attempt=False)
        restarted["records"]["EXTRA"] = extra
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            self.execute(post, "EXTRA", ledger=restarted)
        self.assertEqual(post.call_count, 19)


if __name__ == "__main__":
    unittest.main(verbosity=2)
