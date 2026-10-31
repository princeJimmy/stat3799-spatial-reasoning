"""Fixed synthetic contract regressions. No images, truth labels or API calls.

Fixture categories are invented to exercise code branches. They do not constitute
annotations of GPT4Scene images or measurements of visual performance.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import object_protocol_v2 as p


def base():
    document = {
        "protocol_version": p.VERSION, "synthetic": True,
        "frame": {"frame_id": "SYNTHETIC_FRAME", "image_sha256": "a" * 64, "width": 1000, "height": 800},
        "question_scope": "visible_in_frame",
        "markers": [{"marker_key": "m11", "requested_digits": "11", "visibility": "visible",
                     "read_digits": "11", "bbox": [0.11, 0.11, 0.15, 0.15], "evidence": "SYNTHETIC readable label fixture."}],
        "candidates": [{"candidate_key": "cA", "bbox": [0.1, 0.1, 0.4, 0.8], "visible_parts": ["seat", "back", "legs"],
                        "category": "chair", "category_evidence": "SYNTHETIC visible seat/back/legs fixture, not image annotation."}],
        "observations": [{"row_key": "rA", "kind": "id_assertion", "target_id": "11", "marker_ref": "m11", "candidate_ref": "cA",
                          "binding": {"status": "supported", "reason": "SYNTHETIC independently registered region check.", "support_refs": ["sA"]},
                          "scope": {"status": "in_scope", "evidence": "SYNTHETIC candidate visible in supplied frame.", "anchor_candidate": None, "reference_frame": None},
                          "uncertainties": []}],
    }
    registry = {"registry_version": p.VERSION, "entries": [{
        "support_id": "sA", "kind": "synthetic_fixture", "image_sha256": "a" * 64, "marker_digits": "11",
        "candidate_bbox": [0.1, 0.1, 0.4, 0.8], "binding_result": "supported", "capabilities": ["binding"],
        "method": "SYNTHETIC regression support; no real person/image involved.", "source_path": None, "source_sha256": None,
        "curator_confirmed": True, "human_confirmed": False, "synthetic": True,
    }]}
    return document, registry


def absent(doc):
    doc["markers"][0].update(visibility="absent", read_digits=None, bbox=None)
    doc["observations"][0].update(candidate_ref=None,
        binding={"status": "not_applicable", "reason": None, "support_refs": []},
        scope={"status": "not_applicable", "evidence": None, "anchor_candidate": None, "reference_frame": None})


def second_row(doc, registry, *, new_marker=True, new_candidate=True):
    if new_marker:
        m = copy.deepcopy(doc["markers"][0])
        m.update(marker_key="m22", requested_digits="22", read_digits="22")
        doc["markers"].append(m)
    if new_candidate:
        c = copy.deepcopy(doc["candidates"][0])
        c.update(candidate_key="cB", bbox=[0.6, 0.1, 0.9, 0.8])
        doc["candidates"].append(c)
    r = copy.deepcopy(doc["observations"][0])
    r.update(row_key="rB", target_id="22" if new_marker else "11", marker_ref="m22" if new_marker else "m11",
             candidate_ref="cB" if new_candidate else "cA")
    r["binding"]["support_refs"] = ["sB"]
    doc["observations"].append(r)
    s = copy.deepcopy(registry["entries"][0])
    s.update(support_id="sB", marker_digits=r["target_id"], candidate_bbox=doc["candidates"][-1]["bbox"] if new_candidate else doc["candidates"][0]["bbox"])
    registry["entries"].append(s)


def fixed_fixtures():
    """Each case has frozen expected semantic outputs, not an automatic truth score."""
    fixtures = []
    def add(name, modify, expected):
        doc, registry = base()
        modify(doc, registry)
        fixtures.append({"name": name, "synthetic": True, "document": doc, "registry": registry, "expected_decisions": expected})
    add("supported_localized_chair", lambda d, r: None, ["accepted_evidence_record"])
    add("absent_id_with_null_not_applicable", lambda d, r: absent(d), ["rejected"])
    def no_chair(d, r):
        d["candidates"][0].update(category="not_chair", category_evidence="SYNTHETIC cabinet panels and drawers.")
        d["observations"][0]["scope"] = {"status": "not_applicable", "evidence": None, "anchor_candidate": None, "reference_frame": None}
    add("visible_id_bound_to_nonchair", no_chair, ["rejected"])
    add("chair_and_readable_digit_do_not_establish_binding", lambda d, r: r.update(entries=[]), ["invalid_row"])
    def unsupported_without_reference(d, r):
        d["observations"][0]["binding"].update(status="supported", reason="SYNTHETIC digit is nearby; self-declared clear.", support_refs=[])
    add("self_declared_clear_without_external_reference", unsupported_without_reference, ["undetermined"])
    def external_reject(d, r):
        r["entries"][0]["binding_result"] = "unsupported"
    add("external_binding_rejection_preserves_chair_category", external_reject, ["rejected"])
    def unclear(d, r):
        d["markers"][0].update(visibility="unclear", read_digits=None)
        d["observations"][0]["binding"].update(status="unknown", reason="SYNTHETIC digits unreadable.", support_refs=[])
    add("readable_object_unknown_digits", unclear, ["undetermined"])
    def unknown_category(d, r):
        d["candidates"][0].update(category="unknown", category_evidence="SYNTHETIC partial structure only.")
        d["observations"][0]["scope"].update(status="unknown", evidence="SYNTHETIC category prevents membership decision.")
    add("occluded_category_known_unknown", unknown_category, ["undetermined"])
    add("scope_unknown_preserves_binding", lambda d, r: d["observations"][0]["scope"].update(status="unknown", evidence="SYNTHETIC two plausible anchor tables."), ["undetermined"])
    add("scope_exclusion_preserves_chair", lambda d, r: d["observations"][0]["scope"].update(status="out_of_scope", evidence="SYNTHETIC outside specified region."), ["rejected"])
    for kind, stage, expected in [("concrete_relevant", "category", "undetermined"), ("out_of_scope", "scope", "accepted_evidence_record"),
                                  ("unsupported_offscreen", "coverage", "accepted_evidence_record")]:
        def uncertainty(d, r, k=kind, s=stage):
            d["observations"][0]["uncertainties"] = [{"kind": k, "stage": s, "detail": "SYNTHETIC uncertainty branch fixture."}]
        add("uncertainty_" + kind, uncertainty, [expected])
    add("two_ids_one_physical_candidate", lambda d, r: second_row(d, r, new_candidate=False), ["undetermined", "undetermined"])
    add("one_id_two_physical_candidates", lambda d, r: second_row(d, r, new_marker=False), ["undetermined", "undetermined"])
    def row_failure(d, r):
        second_row(d, r)
        d["observations"][1]["scope"]["evidence"] = ""
    add("bad_row_does_not_invalidate_good_row", row_failure, ["accepted_evidence_record", "invalid_row"])
    def shared_failure(d, r):
        second_row(d, r)
        d["candidates"][1]["bbox"] = [0, 0, 0, 1]
    add("bad_shared_candidate_only_invalidates_dependents", shared_failure, ["accepted_evidence_record", "invalid_row"])
    def inventory(d, r):
        d["observations"][0].update(kind="candidate_inventory", target_id=None, marker_ref=None,
            binding={"status": "not_applicable", "reason": None, "support_refs": []})
    add("inventory_candidate_with_no_id_is_legal", inventory, ["accepted_evidence_record"])
    def no_candidate(d, r):
        d["observations"][0].update(candidate_ref=None,
            binding={"status": "unknown", "reason": "SYNTHETIC readable digit with no localizable owner.", "support_refs": []},
            scope={"status": "not_applicable", "evidence": None, "anchor_candidate": None, "reference_frame": None})
    add("visible_id_no_localizable_candidate", no_candidate, ["undetermined"])
    return fixtures


class OfflineProtocolTests(unittest.TestCase):
    def setUp(self):
        # Even accidental standard-library network use fails this offline suite.
        self.socket_patch = patch("socket.socket.connect", side_effect=AssertionError("Network forbidden"))
        self.socket_patch.start()
        self.addCleanup(self.socket_patch.stop)

    def evaluate(self, doc=None, registry=None):
        if doc is None:
            doc, registry = base()
        return p.validate_document(doc, registry, allow_synthetic=True)

    def test_fixed_contract_fixtures(self):
        for case in fixed_fixtures():
            with self.subTest(case["name"]):
                result = self.evaluate(case["document"], case["registry"])
                self.assertEqual(result["document_status"], "validated_with_row_results")
                self.assertEqual([r["decision"] for r in result["rows"]], case["expected_decisions"])
                self.assertIsNone(result["scene_count"])
                self.assertFalse(result["human_ground_truth"])
                for row in result["rows"]:
                    self.assertTrue(row["reasons"])

    def test_synthetic_support_is_never_accepted_by_default(self):
        d, r = base()
        self.assertEqual(p.validate_document(d, r)["document_status"], "invalid_document")
        d["synthetic"] = False
        out = self.evaluate(d, r)
        self.assertEqual(out["rows"][0]["decision"], "invalid_row")
        self.assertIn("synthetic_support_forbidden", out["shared_errors"]["support_registry"]["sA"])

    def test_absent_id_rejects_only_specific_marker_assertion(self):
        d, r = base()
        absent(d)
        row = self.evaluate(d, r)["rows"][0]
        self.assertEqual(row["claim"], "target_id_visible_in_this_frame")
        self.assertEqual(row["category_status"], "not_applicable")
        self.assertIn("not_no_chairs", row["reasons"][0])

    def test_scope_unknown_does_not_erase_supported_category_or_binding(self):
        d, r = base()
        d["observations"][0]["scope"].update(status="unknown", evidence="SYNTHETIC ambiguous left reference.")
        row = self.evaluate(d, r)["rows"][0]
        self.assertEqual((row["category_status"], row["binding_status"]), ("chair", "supported"))
        self.assertFalse(row["id_merge_allowed"])

    def test_bbox_is_not_an_external_binding_proof(self):
        d, r = base()
        d["observations"][0]["binding"]["support_refs"] = []
        row = self.evaluate(d, r)["rows"][0]
        self.assertEqual(row["binding_status"], "unknown")
        self.assertEqual(row["category_status"], "chair")

    def test_registry_support_cannot_attest_category_or_scope(self):
        for capability in ["category", "scope", "coverage"]:
            d, r = base()
            r["entries"][0]["capabilities"].append(capability)
            self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "invalid_row")

    def test_support_requires_same_image_id_and_bounds(self):
        for field, bad in [("image_sha256", "b" * 64), ("marker_digits", "99"), ("candidate_bbox", [0.2, 0.2, 0.9, 0.9])]:
            d, r = base()
            r["entries"][0][field] = bad
            self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "invalid_row")

    def test_duplicate_conflicting_rows_stay_undetermined(self):
        d, r = base()
        row2 = copy.deepcopy(d["observations"][0])
        row2["row_key"] = "rB"
        row2["scope"].update(status="out_of_scope", evidence="SYNTHETIC conflicting scope.")
        d["observations"].append(row2)
        out = self.evaluate(d, r)
        self.assertEqual([x["decision"] for x in out["rows"]], ["undetermined", "undetermined"])

    def test_identical_duplicate_rows_are_never_additional_objects(self):
        d, r = base()
        row2 = copy.deepcopy(d["observations"][0])
        row2["row_key"] = "rB"
        d["observations"].append(row2)
        out = self.evaluate(d, r)
        self.assertTrue(all("duplicate_assertion_not_an_additional_object" in x["warnings"] for x in out["rows"]))
        self.assertIsNone(out["scene_count"])

    def test_same_bounds_two_keys_still_detects_identity_conflict(self):
        d, r = base()
        second_row(d, r)
        d["candidates"][1]["bbox"] = d["candidates"][0]["bbox"]
        r["entries"][1]["candidate_bbox"] = d["candidates"][0]["bbox"]
        self.assertEqual([x["decision"] for x in self.evaluate(d, r)["rows"]], ["undetermined", "undetermined"])

    def test_duplicate_row_keys_are_invalid_without_harming_independent_rows(self):
        d, r = base()
        second_row(d, r)
        d["observations"].append(copy.deepcopy(d["observations"][0]))
        self.assertEqual([x["decision"] for x in self.evaluate(d, r)["rows"]], ["invalid_row", "accepted_evidence_record", "invalid_row"])

    def test_malformed_shared_value_is_isolated(self):
        d, r = base()
        second_row(d, r)
        d["markers"][1]["visibility"] = {}
        self.assertEqual([x["decision"] for x in self.evaluate(d, r)["rows"]], ["accepted_evidence_record", "invalid_row"])

    def test_invalid_shared_marker_does_not_affect_inventory(self):
        case = next(x for x in fixed_fixtures() if x["name"] == "inventory_candidate_with_no_id_is_legal")
        case["document"]["markers"][0]["bbox"] = [9, 9, 9, 9]
        out = self.evaluate(case["document"], case["registry"])
        self.assertEqual(out["rows"][0]["decision"], "accepted_evidence_record")
        self.assertFalse(out["rows"][0]["id_merge_allowed"])

    def test_known_unknown_requires_reason(self):
        d, r = base()
        d["observations"][0]["binding"].update(status="unknown", reason="", support_refs=[])
        self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "invalid_row")

    def test_relation_scope_requires_localized_anchor_and_reference(self):
        d, r = base()
        d["question_scope"] = "relation_to_anchor"
        self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "invalid_row")
        d["candidates"].append({"candidate_key": "tableA", "bbox": [0.5, 0.1, 0.9, 0.7], "visible_parts": ["tabletop"],
                                "category": "not_chair", "category_evidence": "SYNTHETIC table structure."})
        d["observations"][0]["scope"].update(anchor_candidate="tableA", reference_frame="viewer-left in SYNTHETIC_FRAME")
        self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "accepted_evidence_record")

    def test_external_unknown_or_conflict_cannot_establish_binding(self):
        d, r = base()
        r["entries"][0]["binding_result"] = "unknown"
        self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "undetermined")
        extra = copy.deepcopy(r["entries"][0])
        extra.update(support_id="sB", binding_result="supported")
        r["entries"].append(extra)
        d["observations"][0]["binding"]["support_refs"].append("sB")
        self.assertEqual(self.evaluate(d, r)["rows"][0]["decision"], "undetermined")

    def test_author_centroid_cannot_enter_trusted_registry(self):
        with tempfile.TemporaryDirectory() as temp:
            artifact = Path(temp) / "author_source.json"
            artifact.write_text(json.dumps({"evidence_kind": "projected_centroid", "id": "11"}))
            d, r = base()
            d["synthetic"] = False
            entry = r["entries"][0]
            entry.update(kind="author_instance_projection", synthetic=False, source_path=str(artifact),
                         source_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest())
            out = self.evaluate(d, r)
            self.assertEqual(out["rows"][0]["decision"], "invalid_row")
            self.assertEqual(out["shared_errors"]["support_registry"]["sA"], "centroid_or_text_label_is_not_instance_region_support")

    def test_human_source_artifact_hash_is_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            artifact = Path(temp) / "human_review.json"
            artifact.write_text("SYNTHETIC test artifact; not real human input.")
            d, r = base()
            d["synthetic"] = False
            r["entries"][0].update(kind="human_full_frame_region_review", synthetic=False, human_confirmed=True,
                source_path=str(artifact), source_sha256="f" * 64)
            out = self.evaluate(d, r)
            self.assertEqual(out["shared_errors"]["support_registry"]["sA"], "source_artifact_hash_mismatch")


if __name__ == "__main__":
    unittest.main()
