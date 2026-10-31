"""Small offline contract tests for the object-level pilot; no API or credentials."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import requests

import object_verify as experiment
import run


class ObjectContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.image = Path(self.temp.name) / "full_frame.jpg"
        Image.new("RGB", (40, 30), "white").save(self.image)
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline tests"))
        self.network.start()
        self.addCleanup(self.network.stop)

    @staticmethod
    def verification(**updates):
        body = {
            "id_visibility": "visible", "association": "clear", "category_label": "chair",
            "category": "chair", "scope": "yes",
            "evidence": {"id": "Readable red ID.", "association": "Label lies within the seat boundary.",
                         "category": "Separate back, seat and legs.", "scope": "Beside the target table."},
            "uncertainties": [],
        }
        body.update(updates)
        return body

    @staticmethod
    def candidate(**updates):
        body = {"object_id": "02", "association": "clear", "category": "chair", "scope": "yes",
                "location": "Near left table edge.", "evidence": "Visible back and seat beside table.",
                "uncertainties": []}
        body.update(updates)
        return body

    def test_payload_is_independent_and_blind_to_prior_metadata(self):
        cell = {"kind": "verify", "scene_id": "scene0251_00", "target_id": "3",
                "image": {"path": str(self.image)}, "sampling_stratum": "SECRET_STRATUM",
                "reference_count": "SECRET_COUNT", "old_answer": "SECRET_EXPLANATION"}
        body = experiment.payload_for(cell)
        changed = copy.deepcopy(cell)
        changed.update(sampling_stratum="changed", reference_count=999, old_answer="other")
        self.assertEqual(body, experiment.payload_for(changed))
        self.assertEqual(len(body["messages"]), 1)
        self.assertEqual(body["messages"][0]["role"], "user")
        self.assertEqual(body["model"], "qwen3-vl-plus")
        for key, value in experiment.GENERATION.items():
            self.assertEqual(body[key], value)
        content = body["messages"][0]["content"]
        self.assertIn("Target ID: 3.", content[0]["text"])
        self.assertEqual(content[1]["image_url"]["url"],
                         "data:image/jpeg;base64," + run.image_base64(self.image))
        self.assertNotIn("SECRET_", json.dumps(body))

    def test_inventory_ignores_target_id_and_candidate_lists(self):
        cell = {"kind": "inventory", "scene_id": "scene0353_00", "image": {"path": str(self.image)}}
        clean = experiment.payload_for(cell)
        cell.update(target_id="SECRET_TARGET", old_candidates=["SECRET_CANDIDATE"])
        self.assertEqual(clean, experiment.payload_for(cell))
        text = clean["messages"][0]["content"][0]["text"]
        self.assertNotIn("Target ID:", text)
        self.assertNotIn("SECRET_", text)

    def test_binding_and_eligibility_distinguish_uncertain_and_rejected(self):
        cases = [
            ({}, "retained", "eligible_observation"),
            ({"scope": "no"}, "retained", "excluded"),
            ({"scope": "uncertain"}, "retained", "pending"),
            ({"association": "ambiguous", "scope": "uncertain"}, "unresolved", "pending"),
            ({"id_visibility": "unclear", "scope": "uncertain"}, "unresolved", "pending"),
            ({"category": "not_chair", "category_label": "table", "scope": "no"}, "rejected", "excluded"),
            ({"id_visibility": "absent", "association": "unestablished", "category": "uncertain",
              "category_label": "unknown", "scope": "uncertain"}, "rejected", "excluded"),
        ]
        for updates, binding, eligibility in cases:
            with self.subTest(updates=updates):
                body = experiment.parse_verification(json.dumps(self.verification(**updates)))
                self.assertEqual(experiment.binding_verdict(body), binding)
                self.assertEqual(experiment.eligibility(body), eligibility)
        for kind, expected in [("concrete_count_relevant", "pending"),
                               ("irrelevant_to_scope", "eligible_observation"),
                               ("unsupported_offscreen", "eligible_observation")]:
            body = self.verification(uncertainties=[{"kind": kind, "detail": "Fixture specific issue."}])
            self.assertEqual(experiment.eligibility(body), expected)

    def test_verification_schema_and_affirmative_scope_require_evidence(self):
        invalid = [self.verification(association="ambiguous"),
                   self.verification(id_visibility="unclear"),
                   self.verification(category="not_chair"),
                   self.verification(id_visibility="absent", association="unestablished",
                                     category="uncertain", category_label="chair", scope="uncertain"),
                   self.verification(uncertainties=[{"kind": "vague", "detail": "Maybe."}]),
                   self.verification(evidence={"id": "", "association": "a", "category": "c", "scope": "s"})]
        for body in invalid:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    experiment.parse_verification(json.dumps(body))
        raw = json.dumps(self.verification())
        self.assertEqual(experiment.parse_verification("```json\n" + raw + "\n```"), self.verification())
        with self.assertRaises(ValueError):
            experiment.parse_verification("Commentary\n" + raw)

    def test_inventory_keeps_visible_unidentified_candidates_without_inventing_identity(self):
        body = {"candidates": [self.candidate(), self.candidate(object_id=None, association="ambiguous")]}
        parsed = experiment.parse_inventory(json.dumps(body))
        self.assertEqual(parsed["candidates"][0]["object_id"], "2")
        self.assertIsNone(parsed["candidates"][1]["object_id"])
        self.assertEqual(parsed["candidates"][1]["scope"], "yes")
        invalid_candidates = [self.candidate(association="ambiguous"), self.candidate(object_id=True),
                              self.candidate(object_id="2 or 3"), self.candidate(category="uncertain"),
                              self.candidate(category="not_chair"), self.candidate(location=""),
                              self.candidate(uncertainties="none")]
        for candidate in invalid_candidates:
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    experiment.parse_inventory(json.dumps({"candidates": [candidate]}))


class BudgetPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "ledger.json"
        self.ledger = {"records": {str(i): {"status": "pending", "api_attempted": False} for i in range(16)}}
        self.save = lambda value: experiment.common.atomic_json(self.path, value)
        self.network = patch.object(requests.sessions.Session, "request",
                                    side_effect=AssertionError("Network forbidden in offline tests"))
        self.network.start()
        self.addCleanup(self.network.stop)

    @staticmethod
    def response():
        return Mock(status_code=200, headers={}, json=Mock(return_value={
            "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {}}))

    def send(self, cell, post):
        return experiment.send_cell(self.ledger, str(cell), b"offline-fixture", "fixture-key",
                                    self.save, post=post, max_calls=15)

    def test_reservation_is_persisted_before_post_and_fifteenth_is_last(self):
        seen = []
        def post(*args, **kwargs):
            saved = run.read_json(self.path)
            current = str(len(seen))
            self.assertEqual(saved["records"][current]["status"], "attempt_started")
            self.assertTrue(saved["records"][current]["api_attempted"])
            self.assertFalse(kwargs["allow_redirects"])
            seen.append(current)
            return self.response()
        for i in range(15):
            self.send(i, post)
        with self.assertRaises(RuntimeError):
            self.send(15, post)
        self.assertEqual(len(seen), 15)
        self.assertFalse(self.ledger["records"]["15"]["api_attempted"])

    def test_timeout_and_interrupted_reservations_are_never_retried(self):
        post = Mock(side_effect=requests.Timeout("fixture-key"))
        self.assertEqual(self.send(0, post)["status"], "transport_error")
        self.ledger = run.read_json(self.path)
        self.send(0, post)
        self.assertEqual(post.call_count, 1)
        self.assertNotIn("fixture-key", self.path.read_text())
        self.ledger["records"]["1"].update(status="attempt_started", api_attempted=True)
        self.send(1, post)
        self.assertEqual(post.call_count, 1)

    def test_execute_rejects_damaged_ledger_before_any_send(self):
        output = Path(self.temp.name)
        plan = {"cells": [{"cell_id": "V01"}], "max_attempts": 15}
        experiment.common.atomic_json(output / "plan.json", plan)
        valid = {"plan_sha256": experiment.common.digest(plan),
                 "records": {"V01": {"cell_id": "V01", "status": "pending", "api_attempted": False}}}
        invalid = []
        for status, attempted in [("pending", True), ("attempt_started", False), ("unknown", True), ("ok", 1)]:
            damaged = copy.deepcopy(valid)
            damaged["records"]["V01"].update(status=status, api_attempted=attempted)
            invalid.append(damaged)
        missing = copy.deepcopy(valid)
        missing["records"] = {}
        invalid.append(missing)
        config = {"VLM_MODEL": experiment.common.MODEL, "VLM_API_URL": experiment.common.ENDPOINT,
                  "VLM_API_KEY": "fixture-key"}
        with patch.object(experiment, "OUT", output), \
                patch.object(experiment, "validate", return_value={"V01": b"offline-fixture"}), \
                patch.object(run, "load_config", return_value=config), \
                patch.object(experiment, "send_cell") as send:
            for ledger in invalid:
                with self.subTest(ledger=ledger):
                    experiment.common.atomic_json(output / "ledger.json", ledger)
                    with self.assertRaises(ValueError):
                        experiment.execute("unused-offline-fixture")
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
