"""Offline safety and evidence-contract tests; never read credentials or call APIs."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import requests

import count_diagnostic as diagnostic
import run


class CountEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.frame_ids = ["0", "301", "678", "979", "1356", "1657", "2033", "2335"]
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "frames.jpg"
        Image.new("RGB", (24, 24), "white").save(self.image)
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline test"))
        self.network.start()
        self.addCleanup(self.network.stop)

    @staticmethod
    def observation(object_id="4", frame_id="0", **updates):
        result = {"object_id": object_id, "frame_id": frame_id, "category": "chair",
                  "in_scope": "yes", "evidence": "Visible chair beside the target table.",
                  "unresolved": []}
        result.update(updates)
        return result

    @staticmethod
    def document(observations, **updates):
        result = {"scope": {"anchor_id": "9", "reference_frame_id": "0",
                            "interpretation": "Chairs around the visible table.", "ambiguous": False},
                  "observations": observations,
                  "coverage": {"complete": True, "unresolved": []}}
        result.update(updates)
        return result

    def aggregate(self, observations, **updates):
        return diagnostic.aggregate_evidence(json.dumps(self.document(observations, **updates)), self.frame_ids)

    def test_payload_same_image_and_generation_for_both_modes(self):
        bodies = [diagnostic.make_payload("How many chairs surround the table?", self.frame_ids,
                                          self.image, mode) for mode in ("direct", "evidence")]
        images = []
        for body in bodies:
            self.assertEqual(body["model"], "qwen3-vl-plus")
            self.assertEqual(body["max_tokens"], 4096)
            self.assertEqual(body["temperature"], 0)
            self.assertFalse(body["enable_thinking"])
            content = body["messages"][0]["content"]
            images.append([part for part in content if part["type"] == "image_url"])
            self.assertEqual(len(images[-1]), 1)
            text = json.dumps(body)
            for forbidden in ("ref_captions", "normalized_em", "expected_count", "audit_record"):
                self.assertNotIn(forbidden, text)
        self.assertEqual(images[0], images[1])

    def test_request_excludes_gt_and_offline_audit_even_if_plan_contains_them(self):
        asset = {"frame_ids": self.frame_ids, "256": {"path": str(self.image)},
                 "512": {"path": str(self.image)}}
        plan = {"cases": [{"qid": 70, "scene_id": "fixture", "question": "How many chairs?",
                            "reference_count": 999, "references": ["SECRET_GT_999"],
                            "audit_record": "SECRET_AUDIT_777"}],
                "assets": {"fixture": asset},
                "offline_audits": [{"path": "/SECRET_AUDIT_777", "observations": ["secret"]}]}
        for mode in ("direct", "evidence"):
            cell = {"qid": 70, "size": 256, "mode": mode}
            data = diagnostic.request_bytes(plan, cell)
            changed = copy.deepcopy(plan)
            changed["cases"][0].update(reference_count=1, references=["OTHER_SECRET"], audit_record="changed")
            changed["offline_audits"] = []
            self.assertEqual(data, diagnostic.request_bytes(changed, cell))
            self.assertNotIn(b"SECRET_GT_999", data)
            self.assertNotIn(b"SECRET_AUDIT_777", data)

    def test_direct_parser_requires_entire_answer(self):
        for value, expected in [("0", 0), ("3", 3), (" 12\n", 12), ("three", 3), ("twenty", 20)]:
            with self.subTest(value=value):
                self.assertEqual(diagnostic.parse_direct(value), expected)
        for value in ("UNKNOWN", "about 3", "2 or 3", "IDs 3,4", "-1", "3.5", "3 chairs",
                      "there are 3", "true", "", "03 and 4", "3\n4"):
            with self.subTest(value=value):
                self.assertIsNone(diagnostic.parse_direct(value))

    def test_cross_frame_ids_merge_and_id_zero_is_valid(self):
        result = self.aggregate([self.observation("4", "0"), self.observation("4", "301"),
                                 self.observation("0", "678")])
        self.assertEqual(set(result["confirmed_ids"]), {"0", "4"})
        self.assertEqual(result["confirmed_count"], 2)
        self.assertEqual(result["resolved_total"], 2)
        self.assertEqual(len(result["raw_observations"]), 3)

    def test_duplicate_same_frame_does_not_inflate_count(self):
        observation = self.observation()
        result = self.aggregate([observation, copy.deepcopy(observation)])
        self.assertEqual(result["confirmed_count"], 1)
        self.assertEqual(result["duplicate_observation_count"], 1)
        self.assertEqual(len(result["raw_observations"]), 2)

    def test_membership_conflict_makes_entire_id_unresolved(self):
        for membership in ("no", "uncertain"):
            with self.subTest(membership=membership):
                result = self.aggregate([self.observation("4", "0"),
                                         self.observation("4", "301", in_scope=membership)])
                self.assertEqual(result["confirmed_count"], 0)
                self.assertNotIn("4", result["excluded_ids"])
                self.assertTrue(result["unresolved_items"])
                self.assertIsNone(result["resolved_total"])

    def test_class_conflict_missing_evidence_or_open_question_is_unresolved(self):
        for change in ({"category": "not_chair"}, {"category": "uncertain"},
                       {"evidence": ""}, {"unresolved": ["ID could be obscured"]}):
            with self.subTest(change=change):
                result = self.aggregate([self.observation("4", "0"),
                                         self.observation("4", "301", **change)])
                self.assertEqual(result["confirmed_count"], 0)
                self.assertTrue(result["unresolved_items"])
                self.assertIsNone(result["resolved_total"])

    def test_unknown_id_is_not_guessed_or_counted(self):
        result = self.aggregate([self.observation(None, "0"), self.observation(None, "301"),
                                 self.observation("4", "678")])
        self.assertEqual(result["confirmed_count"], 1)
        self.assertEqual(result["confirmed_ids"], ["4"])
        self.assertTrue(result["unresolved_items"])
        self.assertIsNone(result["resolved_total"])

    def test_out_of_scope_ids_can_be_excluded(self):
        result = self.aggregate([self.observation("4", "0", in_scope="no"),
                                 self.observation("4", "301", in_scope="no"),
                                 self.observation(None, "678", in_scope="no")])
        self.assertEqual(result["confirmed_count"], 0)
        self.assertIn("4", result["excluded_ids"])
        self.assertFalse(result["unresolved_items"])
        self.assertEqual(result["resolved_total"], 0)

    def test_clear_objects_are_only_lower_bound_when_coverage_unknown(self):
        result = self.aggregate([self.observation()],
                                coverage={"complete": False, "unresolved": ["Back of table not seen"]})
        self.assertEqual(result["confirmed_count"], 1)
        self.assertFalse(result["complete_claim"])
        self.assertTrue(result["unresolved_items"])
        self.assertIsNone(result["resolved_total"])

    def test_scope_ambiguity_prevents_claiming_resolved_total(self):
        scope = self.document([])["scope"]
        scope["ambiguous"] = True
        result = self.aggregate([self.observation()], scope=scope)
        self.assertIsNone(result["resolved_total"])
        self.assertTrue(result["unresolved_items"])

    def test_only_frozen_frame_ids_are_accepted(self):
        with self.assertRaises(ValueError):
            self.aggregate([self.observation(frame_id="999999")])

    def test_fenced_json_is_accepted_but_extra_narrative_is_not(self):
        raw = json.dumps(self.document([self.observation()]))
        result = diagnostic.aggregate_evidence("```json\n" + raw + "\n```", self.frame_ids)
        self.assertEqual(result["resolved_total"], 1)
        with self.assertRaises(ValueError):
            diagnostic.aggregate_evidence("I see a chair.\n" + raw, self.frame_ids)

    def test_supplemental_frame_prefix_retains_strict_failure_and_audit_changes(self):
        document = self.document([self.observation("4", "Frame 301")])
        document["scope"]["reference_frame_id"] = "Frame 0"
        raw = json.dumps(document)
        with self.assertRaises(ValueError):
            diagnostic.aggregate_evidence(raw, self.frame_ids)
        result = diagnostic.supplemental_frame_labels(raw, self.frame_ids)
        self.assertEqual(result["rule"], "frame_label_prefix_v1")
        self.assertEqual(result["analysis_status"], "resolved")
        self.assertEqual(result["aggregation"]["resolved_total"], 1)
        self.assertEqual({(change["before"], change["after"]) for change in result["changes"]},
                         {("Frame 301", "301"), ("Frame 0", "0")})
        self.assertEqual(len(result["changes"]), 2)
        self.assertTrue(all(change["path"].endswith((".frame_id", ".reference_frame_id"))
                            for change in result["changes"]))
        self.assertEqual(raw, json.dumps(document))
        # The strict parser remains strict after a supplemental parse.
        with self.assertRaises(ValueError):
            diagnostic.aggregate_evidence(raw, self.frame_ids)

    def test_supplemental_does_not_expand_to_unknown_or_nonliteral_frame_labels(self):
        for frame in ("Frame 999999", "Frame: 301", "Frame  301", "frame 301",
                      "Frames 0, 301", "Frame 301 or Frame 678", " Frame 301 "):
            with self.subTest(frame=frame):
                result = diagnostic.supplemental_frame_labels(
                    json.dumps(self.document([self.observation("4", frame)])), self.frame_ids)
                self.assertEqual(result["analysis_status"], "invalid_evidence_schema")
                self.assertEqual(result["changes"], [])

    def test_supplemental_does_not_change_object_anchor_ids_or_free_text(self):
        for field in ("object_id", "anchor_id"):
            with self.subTest(field=field):
                document = self.document([self.observation("4", "Frame 301")])
                if field == "object_id":
                    document["observations"][0][field] = "Frame 4"
                else:
                    document["scope"][field] = "Frame 9"
                result = diagnostic.supplemental_frame_labels(json.dumps(document), self.frame_ids)
                self.assertEqual(result["analysis_status"], "invalid_evidence_schema")
                self.assertFalse(any(change["path"].endswith((".object_id", ".anchor_id"))
                                     for change in result["changes"]))
        document = self.document([self.observation("4", "0", evidence="Visible in Frame 301")])
        result = diagnostic.supplemental_frame_labels(json.dumps(document), self.frame_ids)
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["aggregation"]["raw_observations"][0]["evidence"], "Visible in Frame 301")

    def test_supplemental_keeps_unresolved_semantics_and_regular_json_unchanged(self):
        document = self.document([self.observation("4", "Frame 301")],
                                 coverage={"complete": False, "unresolved": ["Hidden part of room"]})
        result = diagnostic.supplemental_frame_labels(json.dumps(document), self.frame_ids)
        self.assertEqual(result["analysis_status"], "unresolved")
        self.assertEqual(result["aggregation"]["confirmed_count"], 1)
        self.assertIsNone(result["aggregation"]["resolved_total"])
        valid_raw = json.dumps(self.document([self.observation()]))
        valid = diagnostic.supplemental_frame_labels(valid_raw, self.frame_ids)
        self.assertEqual(valid["changes"], [])
        self.assertEqual(valid["aggregation"], diagnostic.aggregate_evidence(valid_raw, self.frame_ids))

    def test_supplemental_is_not_a_general_schema_or_narrative_repair(self):
        documents = ["not JSON", "[]", "{}", "I see a chair.\n" + json.dumps(self.document([])),
                     json.dumps(self.document([self.observation("4", "Frame 301", in_scope="maybe")]))]
        for raw in documents:
            with self.subTest(raw=raw):
                result = diagnostic.supplemental_frame_labels(raw, self.frame_ids)
                self.assertEqual(result["analysis_status"], "invalid_evidence_schema")
                self.assertNotIn("aggregation", result)

    def test_malformed_schema_is_rejected_without_partial_count(self):
        documents = [{}, {"observations": []}, self.document([self.observation(in_scope="maybe")]),
                     self.document([self.observation(object_id="4 or 7")]),
                     self.document([self.observation(object_id=True)]),
                     self.document([self.observation(object_id="-1")]),
                     self.document([self.observation(object_id="3.5")]),
                     self.document([self.observation(unresolved="maybe occluded")]),
                     self.document([], coverage={"complete": "true", "unresolved": []})]
        for doc in documents:
            with self.subTest(document=doc):
                with self.assertRaises(ValueError):
                    diagnostic.aggregate_evidence(json.dumps(doc), self.frame_ids)
        for raw in ("not JSON", "[]", "null"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    diagnostic.aggregate_evidence(raw, self.frame_ids)


class CountPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ledger_path = self.root / "ledger.json"
        self.plan = {"cells": [{"cell_id": f"fixture_{n}", "mode": "direct"} for n in range(12)]}
        self.ledger = diagnostic.new_ledger(self.plan)
        self.save = lambda value: diagnostic.common.atomic_json(self.ledger_path, value)
        self.save(self.ledger)
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline test"))
        self.network.start()
        self.addCleanup(self.network.stop)

    @staticmethod
    def response(body=None, status=200):
        if body is None:
            body = {"model": "qwen3-vl-plus", "id": "fixture-response",
                    "choices": [{"message": {"content": "3"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 1}}
        return Mock(status_code=status, headers={"x-request-id": "fixture-request"},
                    json=Mock(return_value=body))

    def send(self, post, cell_id="fixture_0", ledger=None):
        return diagnostic.send_cell(self.ledger if ledger is None else ledger, cell_id,
                                    b"fixture-payload", "fixture-secret", self.save, post=post)

    def test_attempt_is_persisted_before_post(self):
        def post(*args, **kwargs):
            record = run.read_json(self.ledger_path)["records"]["fixture_0"]
            self.assertEqual(record["status"], "attempt_started")
            self.assertTrue(record["api_attempted"])
            self.assertEqual(kwargs["data"], b"fixture-payload")
            self.assertFalse(kwargs["allow_redirects"])
            return self.response()
        result = self.send(post)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["raw_answer"], "3")
        self.assertEqual(run.read_json(self.ledger_path)["records"]["fixture_0"], result)

    def test_transport_failure_persists_without_retry_or_secret(self):
        post = Mock(side_effect=requests.Timeout("fixture-secret"))
        self.assertEqual(self.send(post)["status"], "transport_error")
        self.send(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()
        self.assertNotIn("fixture-secret", self.ledger_path.read_text())

    def test_non_json_http_response_persists_without_retry(self):
        response = self.response()
        response.json.side_effect = ValueError("invalid body")
        post = Mock(return_value=response)
        self.assertEqual(self.send(post)["status"], "invalid_json_response")
        self.send(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_http_error_is_redacted_and_never_retried(self):
        post = Mock(return_value=self.response({"error": {"code": "RateLimit",
                        "message": "fixture-secret"}}, status=429))
        result = self.send(post)
        self.assertEqual(result["status"], "http_error")
        self.assertNotIn("fixture-secret", self.ledger_path.read_text())
        self.send(post, ledger=run.read_json(self.ledger_path))
        post.assert_called_once()

    def test_response_truncation_and_structure_failure_persist(self):
        tests = [({"choices": []}, "response_parse_error"),
                 ({"choices": [{"message": {"content": "3"}, "finish_reason": "length"}]},
                  "invalid_or_truncated_response")]
        for i, (body, status) in enumerate(tests):
            with self.subTest(status=status):
                post = Mock(return_value=self.response(body))
                result = self.send(post, cell_id=f"fixture_{i}")
                self.assertEqual(result["status"], status)
                self.send(post, cell_id=f"fixture_{i}", ledger=run.read_json(self.ledger_path))
                post.assert_called_once()

    def test_interrupted_attempt_does_not_repeat(self):
        self.ledger["records"]["fixture_0"].update(status="attempt_started", api_attempted=True)
        self.save(self.ledger)
        post = Mock(side_effect=AssertionError("Interrupted attempt must not be retried"))
        self.send(post, ledger=run.read_json(self.ledger_path))
        post.assert_not_called()

    def test_failed_disk_reservation_prevents_api_call(self):
        post = Mock()
        with self.assertRaises(OSError):
            diagnostic.send_cell(self.ledger, "fixture_0", b"payload", "fixture-secret",
                                 Mock(side_effect=OSError("disk full")), post=post)
        post.assert_not_called()

    def test_twelve_calls_maximum_survives_resume(self):
        post = Mock(return_value=self.response())
        for cell in self.plan["cells"]:
            self.send(post, cell["cell_id"])
        self.assertEqual(post.call_count, 12)
        restarted = run.read_json(self.ledger_path)
        for cell in self.plan["cells"]:
            self.send(post, cell["cell_id"], ledger=restarted)
        self.assertEqual(post.call_count, 12)
        restarted["records"]["extra"] = {"status": "pending", "api_attempted": False}
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            self.send(post, "extra", ledger=restarted)
        self.assertEqual(post.call_count, 12)

    def test_failed_attempts_also_exhaust_budget(self):
        post = Mock(side_effect=requests.Timeout("uncertain billing"))
        for cell in self.plan["cells"]:
            self.send(post, cell["cell_id"])
        self.assertEqual(post.call_count, 12)
        restarted = run.read_json(self.ledger_path)
        self.assertEqual(sum(record["api_attempted"] for record in restarted["records"].values()), 12)
        restarted["records"]["extra"] = {"status": "pending", "api_attempted": False}
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            self.send(post, "extra", ledger=restarted)
        self.assertEqual(post.call_count, 12)


class CountImagePreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "result"
        self.source_dir = self.root / "results/scanqa_scene0011_00_q0"
        self.source_dir.mkdir(parents=True)
        self.old_montage = self.source_dir / "frames.jpg"
        # Deliberately unlike every original: enlarging this old montage cannot pass.
        Image.new("RGB", (1024, 556), (0, 0, 0)).save(self.old_montage, quality=95)
        self.frame_ids = [str(n * 137) for n in range(8)]
        self.colors = [(40 + n * 20, 180 - n * 10, 30 + n * 8) for n in range(8)]
        self.paths = []
        for frame_id, color in zip(self.frame_ids, self.colors):
            relative = Path("data/images_2D/scene0011_00") / f"{frame_id}.jpg"
            absolute = self.root / relative
            absolute.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1296, 968), color).save(absolute, quality=95)
            self.paths.append(relative)
        self.prepared = {"selected_original_paths": ["data/images_3D/unused.jpg", *map(str, self.paths)],
                         "original_images": [run.file_info(self.root / path) for path in self.paths],
                         "api_images": {"frames": run.file_info(self.old_montage)}}
        run.write_json(self.source_dir / "prepared.json", self.prepared)
        for name, value in (("ROOT", self.root), ("OUT", self.out),
                            ("TARGETS", [("scene0011_00", 70)])):
            patcher = patch.object(diagnostic, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline test"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def test_512_uses_same_eight_original_frames_and_keeps_256_bytes(self):
        asset = diagnostic.prepare_assets()["scene0011_00"]
        self.assertEqual(asset["frame_ids"], self.frame_ids)
        self.assertEqual([Path(info["path"]) for info in asset["originals"]],
                         [(self.root / path).resolve() for path in self.paths])
        self.assertEqual(Path(asset["256"]["path"]).read_bytes(), self.old_montage.read_bytes())
        self.assertEqual(asset["256"]["dimensions"], [1024, 556])
        self.assertEqual(asset["512"]["dimensions"], [2048, 1112])
        with Image.open(asset["512"]["path"]) as img:
            for i, expected in enumerate(self.colors):
                actual = img.getpixel(((i % 4) * 512 + 256, (i // 4) * 556 + 44 + 256))
                self.assertLess(max(abs(a - b) for a, b in zip(actual, expected)), 5)

    def test_tampered_original_is_detected_before_asset_creation(self):
        Image.new("RGB", (1296, 968), "red").save(self.root / self.paths[0])
        with self.assertRaisesRegex(ValueError, "Original image changed"):
            diagnostic.prepare_assets()


if __name__ == "__main__":
    unittest.main(verbosity=2)
