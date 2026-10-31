#!/usr/bin/env python3
"""Validate a local human-review JSON; this does NOT authenticate its author."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
VISIBILITY = {"visible", "not_visible", "unclear"}
BINDING = {"clear", "uncertain", "unestablished", "not_applicable"}
CATEGORY = {"chair", "not_chair", "uncertain"}
SCOPE = {"not_assessed", "satisfies", "does_not_satisfy", "uncertain", "not_applicable"}
EXPOSURE = {"seen_prior_results", "not_seen_prior_results", "unsure"}


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def oneof(value, allowed):
    return isinstance(value, str) and value in allowed


def timestamp(value):
    if not nonblank(value):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def valid_box(value, image):
    return (isinstance(value, list) and len(value) == 4
            and all(type(x) is int for x in value)
            and 0 <= value[0] < value[2] <= image["width"]
            and 0 <= value[1] < value[3] <= image["height"])


def validate(record, manifest, manifest_sha256, *, require_complete=False):
    """Return issues without modifying records, including requested readiness gaps.

    Drafts remain valid by default. ``require_complete`` also inspects unfinished
    rows, so a draft's status does not hide missing evidence or frame review.
    """
    import re
    issues = []

    def issue(path, code, message):
        issues.append({"path": path, "code": code, "message": message})

    if not isinstance(record, dict):
        issue("$", "type", "Top-level record must be an object.")
        return issues
    if record.get("schema_version") != "human_object_review_v2":
        issue("schema_version", "version", "Unexpected schema version.")
    if record.get("manifest_sha256") != manifest_sha256:
        issue("manifest_sha256", "manifest_mismatch", "Image manifest hash does not match this packet.")
    status = record.get("status")
    if not oneof(status, {"pending_human_review", "complete"}):
        issue("status", "enum", "Use pending_human_review or complete.")
    complete = status == "complete"
    check_completion = complete or require_complete
    if require_complete and not complete:
        issue("status", "not_complete", "This is a draft, not a completed human review.")

    reviewer = record.get("reviewer")
    if not isinstance(reviewer, dict):
        issue("reviewer", "type", "Reviewer metadata must be an object.")
        reviewer = {}
    if not isinstance(reviewer.get("participant_id"), str):
        issue("reviewer.participant_id", "type", "Participant ID must be a string.")
    if check_completion and not nonblank(reviewer.get("participant_id")):
        issue("reviewer.participant_id", "required", "Completed review requires a participant ID.")
    if not oneof(reviewer.get("prior_exposure"), EXPOSURE):
        issue("reviewer.prior_exposure", "enum", "Record prior exposure explicitly.")
    if type(reviewer.get("human_confirmation")) is not bool:
        issue("reviewer.human_confirmation", "type", "Self-report confirmation must be boolean.")
    if check_completion and reviewer.get("human_confirmation") is not True:
        issue("reviewer.human_confirmation", "required", "Completed review requires self-reported human confirmation.")
    expected_mode = ("independent_human_review_no_reported_prior_exposure"
                     if reviewer.get("prior_exposure") == "not_seen_prior_results"
                     else "independent_human_review_with_prior_exposure")
    if record.get("review_mode") != expected_mode:
        issue("review_mode", "exposure_inconsistent", "Review mode must reflect reported prior exposure.")
    for key in ("created_at", "updated_at", "completed_at"):
        value = record.get(key)
        if value is not None and not timestamp(value):
            issue(key, "timestamp", "Use a timezone-aware ISO timestamp or null in drafts.")
        if complete and not timestamp(value):
            issue(key, "required", "Completed review requires timestamps.")
    if not complete and record.get("completed_at") is not None:
        issue("completed_at", "draft_completed_at", "Pending drafts must not carry a completion timestamp.")
    if not isinstance(record.get("audit_log"), list):
        issue("audit_log", "type", "Audit log must be a list.")

    cases = record.get("cases")
    expected = manifest["images"]
    if not isinstance(cases, list) or len(cases) != len(expected):
        issue("cases", "case_count", "The fixed four cases must be retained, in order.")
        return issues
    for index, (case, image) in enumerate(zip(cases, expected)):
        prefix = f"cases[{index}]"
        if not isinstance(case, dict):
            issue(prefix, "type", "Case must be an object.")
            continue
        if case.get("case_id") != image["case_id"]:
            issue(prefix + ".case_id", "case_mismatch", "Case ID/order mismatch.")
        if case.get("image_sha256") != image["sha256"]:
            issue(prefix + ".image_sha256", "image_mismatch", "Source image hash mismatch.")
        for name in ("reviewed", "no_localizable_candidate"):
            if type(case.get(name)) is not bool:
                issue(prefix + "." + name, "type", "Must be boolean.")
        for name in ("notes", "no_candidate_reason"):
            if not isinstance(case.get(name), str):
                issue(prefix + "." + name, "type", "Must be a string.")
        if check_completion and case.get("reviewed") is not True:
            issue(prefix + ".reviewed", "required", "Each completed frame needs a reviewer confirmation.")
        require_rows = check_completion or case.get("reviewed") is True
        candidates = case.get("candidates")
        if not isinstance(candidates, list):
            issue(prefix + ".candidates", "type", "Candidates must be a list.")
            candidates = []
        if candidates and case.get("no_localizable_candidate"):
            issue(prefix, "candidate_contradiction", "Existing candidates conflict with no-localizable-candidate declaration.")
        if require_rows and not candidates and not (case.get("no_localizable_candidate") is True and nonblank(case.get("no_candidate_reason"))):
            issue(prefix + ".candidates", "required", "Locate candidates or explicitly document why none can be localized.")
        ids = []
        for j, obj in enumerate(candidates):
            p = f"{prefix}.candidates[{j}]"
            if not isinstance(obj, dict):
                issue(p, "type", "Candidate must be an object.")
                continue
            local_id = obj.get("local_id")
            if not isinstance(local_id, str) or not re.fullmatch(r"C[1-9][0-9]*", local_id):
                issue(p + ".local_id", "candidate_id", "Use a case-local C1, C2, ... identifier.")
            elif local_id in ids:
                issue(p + ".local_id", "duplicate", "Duplicate local candidate ID.")
            else:
                ids.append(local_id)
            if not valid_box(obj.get("visible_bbox"), image):
                issue(p + ".visible_bbox", "bbox", "Visible-region rectangle must fit the original pixel bounds.")
            allowed_categories = CATEGORY if require_rows else CATEGORY | {"unanswered"}
            if not oneof(obj.get("category"), allowed_categories):
                issue(p + ".category", "enum", "Choose a visual category; unanswered is draft-only.")
            for name in ("free_label", "visible_evidence", "category_uncertainty_reason", "scope_reason"):
                if not isinstance(obj.get(name), str):
                    issue(p + "." + name, "type", "Must be a string.")
            if require_rows and not nonblank(obj.get("visible_evidence")):
                issue(p + ".visible_evidence", "required", "Candidate requires checkable visual evidence.")
            if require_rows and obj.get("category") == "uncertain" and not nonblank(obj.get("category_uncertainty_reason")):
                issue(p + ".category_uncertainty_reason", "required", "Uncertain category requires a concrete reason.")
            if not oneof(obj.get("scope_status"), SCOPE):
                issue(p + ".scope_status", "enum", "Spatial scope is a separate, explicit field.")
            if require_rows and not nonblank(obj.get("scope_reason")):
                issue(p + ".scope_reason", "required", "State scope evidence, non-applicability, or that it was not assessed.")

        targets = case.get("targets")
        if not isinstance(targets, list) or len(targets) != len(image["target_ids"]):
            issue(prefix + ".targets", "target_count", "Fixed target IDs must be retained.")
            continue
        for j, (target, wanted) in enumerate(zip(targets, image["target_ids"])):
            p = f"{prefix}.targets[{j}]"
            if not isinstance(target, dict):
                issue(p, "type", "Target must be an object.")
                continue
            if type(target.get("target_id")) is not int or target["target_id"] != wanted:
                issue(p + ".target_id", "target_mismatch", "Fixed target ID/order mismatch.")
            visibility = target.get("digit_visibility")
            binding = target.get("binding_status")
            if not oneof(visibility, VISIBILITY if require_rows else VISIBILITY | {"unanswered"}):
                issue(p + ".digit_visibility", "enum", "Choose digit visibility; unanswered is draft-only.")
            if not oneof(binding, BINDING if require_rows else BINDING | {"unanswered"}):
                issue(p + ".binding_status", "enum", "Choose binding status; unanswered is draft-only.")
            marker = target.get("marker_bbox")
            if marker is not None and not valid_box(marker, image):
                issue(p + ".marker_bbox", "bbox", "Digit rectangle is invalid.")
            for name in ("digit_evidence", "binding_evidence", "binding_uncertainty_reason"):
                if not isinstance(target.get(name), str):
                    issue(p + "." + name, "type", "Must be a string.")
            links = target.get("candidate_ids")
            if not isinstance(links, list) or any(not isinstance(x, str) or x not in ids for x in links):
                issue(p + ".candidate_ids", "reference", "Every candidate reference must exist in this same frame.")
                links = []
            if len(links) != len(set(links)):
                issue(p + ".candidate_ids", "duplicate", "Duplicate candidate reference.")
            # Constraints hold even in a draft whenever a particular decision is made.
            if visibility == "not_visible" and marker is not None:
                issue(p + ".marker_bbox", "not_visible_box", "An absent digit cannot have a digit rectangle.")
            if binding == "clear" and (visibility != "visible" or len(links) != 1):
                issue(p + ".binding_status", "unsupported_clear", "Clear binding needs a readable digit and exactly one candidate.")
            if oneof(binding, {"unestablished", "not_applicable"}) and links:
                issue(p + ".candidate_ids", "inapplicable_link", "Unestablished/inapplicable bindings must not claim candidate links.")
            if binding == "not_applicable" and visibility != "not_visible":
                issue(p + ".binding_status", "na_branch", "Not-applicable binding is reserved for a digit judged absent.")
            if require_rows:
                if visibility == "visible" and not valid_box(marker, image):
                    issue(p + ".marker_bbox", "required", "A readable digit needs a localized digit rectangle.")
                if not nonblank(target.get("digit_evidence")):
                    issue(p + ".digit_evidence", "required", "Digit visibility requires evidence.")
                if oneof(binding, {"clear", "uncertain"}) and not nonblank(target.get("binding_evidence")):
                    issue(p + ".binding_evidence", "required", "Binding/ambiguity requires checkable evidence.")
                if binding != "clear" and not nonblank(target.get("binding_uncertainty_reason")):
                    issue(p + ".binding_uncertainty_reason", "required", "Undecided/non-applicable bindings require a reason.")
                if visibility == "not_visible" and binding != "not_applicable":
                    issue(p + ".binding_status", "absent_digit_branch", "Absent digits use the not-applicable binding branch.")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--require-complete", action="store_true", help="Reject drafts and report all per-frame completion gaps without changing the record.")
    args = parser.parse_args()
    try:
        manifest_bytes = (HERE / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        image_issues = []
        for spec in manifest["images"]:
            image_file = HERE / spec["image_path"]
            if hashlib.sha256(image_file.read_bytes()).hexdigest() != spec["sha256"]:
                image_issues.append({"path": spec["image_path"], "code": "image_bytes_mismatch", "message": "Original image bytes changed."})
        record = json.loads(args.record.read_text(encoding="utf-8"))
        issues = image_issues + validate(record, manifest, hashlib.sha256(manifest_bytes).hexdigest(), require_complete=args.require_complete)
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps({"valid": False, "error": str(error)}, ensure_ascii=False, indent=2))
        return 2
    record_object = record if isinstance(record, dict) else {}
    reviewer_object = record_object.get("reviewer", {})
    reviewer_object = reviewer_object if isinstance(reviewer_object, dict) else {}
    result = {"valid": not issues, "status": record_object.get("status"),
              "completed_review": record_object.get("status") == "complete" and not issues,
              "human_identity_authenticated": False,
              "visual_truth_validated": False,
              "prior_exposure": reviewer_object.get("prior_exposure"),
              "issues": issues,
              "notice": "Schema and image integrity only. A human checkbox is self-report, not authenticated identity or visual truth."}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
