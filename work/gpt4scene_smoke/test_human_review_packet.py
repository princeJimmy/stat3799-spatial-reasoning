"""Offline protocol checks; synthetic fixtures are never exported as human data."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
PACKET = ROOT / "results/protocol_revision_v2/human_review"
spec = importlib.util.spec_from_file_location("human_validation", PACKET / "validate_review.py")
validation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validation)
MANIFEST_BYTES = (PACKET / "manifest.json").read_bytes()
MANIFEST = json.loads(MANIFEST_BYTES)
DIGEST = hashlib.sha256(MANIFEST_BYTES).hexdigest()
BLANK = json.loads((PACKET / "blank_template.json").read_text())


def synthetic_completed():
    """Made-up schema fixture only; these are NOT actual image judgments."""
    record = deepcopy(BLANK)
    record.update(status="complete", created_at="2026-10-20T01:00:00Z",
                  updated_at="2026-10-20T01:10:00Z", completed_at="2026-10-20T01:10:00Z")
    record["reviewer"].update(participant_id="SYNTHETIC_UNIT_TEST_ONLY", human_confirmation=True)
    for case in record["cases"]:
        case.update(no_localizable_candidate=True, no_candidate_reason="Synthetic schema fixture; no visual claim.", reviewed=True)
        for target in case["targets"]:
            target.update(digit_visibility="not_visible", digit_evidence="Synthetic evidence text.",
                          binding_status="not_applicable", binding_uncertainty_reason="Synthetic absence.")
    return record


def add_candidate(record, *, binding="clear", visibility="visible"):
    case = record["cases"][0]
    case.update(no_localizable_candidate=False, no_candidate_reason="")
    case["candidates"] = [{"local_id": "C1", "visible_bbox": [1, 2, 101, 202],
                           "category": "uncertain", "free_label": "", "visible_evidence": "Synthetic visible region.",
                           "category_uncertainty_reason": "Synthetic uncertainty.",
                           "scope_status": "not_assessed", "scope_reason": "Not assessed."}]
    case["targets"][0].update(digit_visibility=visibility, marker_bbox=[10, 20, 20, 30],
                              binding_status=binding, candidate_ids=["C1"],
                              binding_evidence="Synthetic binding evidence.", binding_uncertainty_reason="")
    return record


def synthetic_partial_draft():
    """Model missing fields only; never import actual human judgments as fixtures."""
    record = add_candidate(deepcopy(BLANK))
    record["reviewer"].update(participant_id="SYNTHETIC_UNIT_TEST_ONLY", human_confirmation=True)
    target = record["cases"][0]["targets"][0]
    target.update(marker_bbox=None, digit_evidence="", binding_evidence="")
    return record


class HumanReviewTests(unittest.TestCase):
    def issues(self, record, **kwargs):
        return validation.validate(record, MANIFEST, DIGEST, **kwargs)

    def codes(self, record, **kwargs):
        return {x["code"] for x in self.issues(record, **kwargs)}

    def test_blank_is_valid_pending_draft(self):
        self.assertEqual([], self.issues(BLANK))
        self.assertEqual("pending_human_review", BLANK["status"])
        self.assertFalse(BLANK["reviewer"]["human_confirmation"])
        self.assertTrue(all(not c["candidates"] and not c["reviewed"] for c in BLANK["cases"]))

    def test_blank_never_complete(self):
        self.assertIn("not_complete", self.codes(BLANK, require_complete=True))
        fake = deepcopy(BLANK)
        fake["status"] = "complete"
        self.assertGreater(len(self.issues(fake)), 10)

    def test_require_complete_reports_partial_draft_gaps_without_mutation(self):
        record = synthetic_partial_draft()
        original = deepcopy(record)
        self.assertEqual([], self.issues(record))
        paths = {issue["path"] for issue in self.issues(record, require_complete=True)}
        self.assertTrue({"status", "cases[0].reviewed",
                         "cases[0].targets[0].marker_bbox", "cases[0].targets[0].digit_evidence",
                         "cases[0].targets[0].binding_evidence", "cases[1].candidates",
                         "cases[1].targets[0].digit_visibility", "cases[1].targets[0].binding_status",
                         "cases[3].reviewed"}.issubset(paths))
        self.assertEqual(original, record)
        self.assertIsNone(record["completed_at"])

    def test_require_complete_reports_draft_reviewer_requirements(self):
        record = deepcopy(BLANK)
        record["reviewer"]["participant_id"] = " "
        self.assertEqual([], self.issues(record))
        paths = {issue["path"] for issue in self.issues(record, require_complete=True)}
        self.assertTrue({"reviewer.participant_id", "reviewer.human_confirmation"}.issubset(paths))

    def test_cli_completion_check_preserves_draft_bytes_and_completion_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic_draft.json"
            path.write_text(json.dumps(synthetic_partial_draft()))
            original = path.read_bytes()
            result = subprocess.run([sys.executable, str(PACKET / "validate_review.py"),
                                     str(path), "--require-complete"], capture_output=True, text=True)
            self.assertEqual(1, result.returncode, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual("pending_human_review", report["status"])
            self.assertFalse(report["completed_review"])
            self.assertFalse(report["visual_truth_validated"])
            self.assertGreater(len(report["issues"]), 1)
            self.assertEqual(original, path.read_bytes())

    def test_synthetic_complete_schema_only(self):
        self.assertEqual([], self.issues(synthetic_completed(), require_complete=True))

    def test_image_changed(self):
        r = synthetic_completed()
        r["cases"][0]["image_sha256"] = "0" * 64
        self.assertIn("image_mismatch", self.codes(r))

    def test_target_changed(self):
        r = synthetic_completed()
        r["cases"][0]["targets"][0]["target_id"] = 99
        self.assertIn("target_mismatch", self.codes(r))

    def test_clear_binding_needs_readable_digit(self):
        r = add_candidate(synthetic_completed(), visibility="unclear")
        self.assertIn("unsupported_clear", self.codes(r))

    def test_clear_binding_needs_existing_candidate(self):
        r = add_candidate(synthetic_completed())
        self.assertEqual([], self.issues(r))
        r["cases"][0]["targets"][0]["candidate_ids"] = ["C99"]
        self.assertIn("reference", self.codes(r))

    def test_clear_binding_needs_written_evidence(self):
        r = add_candidate(synthetic_completed())
        r["cases"][0]["targets"][0]["binding_evidence"] = "  "
        self.assertIn("required", self.codes(r))

    def test_absent_digit_cannot_keep_marker_box(self):
        r = synthetic_completed()
        r["cases"][0]["targets"][0]["marker_bbox"] = [1, 2, 3, 4]
        self.assertIn("not_visible_box", self.codes(r))

    def test_not_applicable_reserved_for_absent_digit(self):
        r = synthetic_completed()
        r["cases"][0]["targets"][0]["digit_visibility"] = "unclear"
        self.assertIn("na_branch", self.codes(r))

    def test_boolean_not_pixel(self):
        r = add_candidate(synthetic_completed())
        r["cases"][0]["candidates"][0]["visible_bbox"][0] = True
        self.assertIn("bbox", self.codes(r))

    def test_no_candidate_contradiction(self):
        r = add_candidate(synthetic_completed())
        r["cases"][0]["no_localizable_candidate"] = True
        self.assertIn("candidate_contradiction", self.codes(r))

    def test_prior_exposure_cannot_claim_no_exposure_mode(self):
        r = synthetic_completed()
        r["review_mode"] = "independent_human_review_no_reported_prior_exposure"
        self.assertIn("exposure_inconsistent", self.codes(r))

    def test_unreviewed_frame_rejects_complete(self):
        r = synthetic_completed()
        r["cases"][3]["reviewed"] = False
        self.assertIn("required", self.codes(r))

    def test_malformed_containers_have_issues_not_crash(self):
        for update in ({"cases": None}, {"reviewer": []}, {"cases": [None] * 4}):
            r = synthetic_completed()
            r.update(update)
            self.assertTrue(self.issues(r))

    def test_malformed_enums_have_issues_not_crash(self):
        r = add_candidate(synthetic_completed())
        r["status"] = []
        r["reviewer"]["prior_exposure"] = {}
        r["cases"][0]["candidates"][0]["category"] = []
        r["cases"][0]["targets"][0]["binding_status"] = {}
        r["cases"][0]["targets"][0]["digit_visibility"] = []
        self.assertIn("enum", self.codes(r))


if __name__ == "__main__":
    unittest.main()
