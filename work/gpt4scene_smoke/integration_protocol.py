"""Compact global-evidence review protocol; offline parsing and policy audit only.

The audit checks declared fields, not whether a visual explanation is true. It
never replaces a returned answer with the initial answer. No images, reference
answers, credentials, network calls, or files are read by this module.
"""

import json
import re


VERSION = "global_evidence_review_v1"
MAX_CHANGES = 3
EXPECTED_FIELDS = {"answer", "unit", "anchor", "scope", "changed", "changes",
                   "global_frames", "global_note"}
CHANGE_FIELDS = {"op", "subject", "reason", "frames", "evidence"}
OPERATIONS = {"add", "exclude", "merge", "reinterpret"}
REASONS = {"new_visible", "duplicate", "category_mismatch", "relation_mismatch",
           "scope_correction", "partial_visibility", "not_seen", "uncertain"}
REMOVAL_REASONS = {"duplicate", "category_mismatch", "relation_mismatch", "scope_correction"}
REMOVAL_OPERATIONS = {"exclude", "merge", "reinterpret"}

INTEGRATION_INSTRUCTION = """Review a counting answer about ONE indoor scene.
The first image is the original eight-frame montage. Extra images are clearer
originals of labelled montage frames, NOT new viewpoints. Reconcile ALL views.
State the count unit, reference object (anchor), and scope. The previous answer
AND its interpretation are hypotheses; revise either when evidence supports it.
An object missing or cropped in ONE clearer frame is NOT evidence to remove it
from the global count. Before decreasing, compare at least TWO montage frames
and explain duplication, wrong category, wrong relation, or corrected scope.
Decreases remain allowed. Object numbers are optional cues, not ground truth.
Check the inspection target. Keep or change the answer on evidence, or UNKNOWN.
Return ONLY compact JSON with these exact fields:
{"answer":"N or UNKNOWN","unit":"short phrase","anchor":"short phrase or none",
"scope":"short phrase","changed":false,"changes":[],"global_frames":["frame ID"],
"global_note":"short observation across views"}.
changed means final answer differs from previous answer. If changing, include
1-3 changes: {"op":"add|exclude|merge|reinterpret","subject":"short phrase",
"reason":"new_visible|duplicate|category_mismatch|relation_mismatch|scope_correction|partial_visibility|not_seen|uncertain",
"frames":["allowed frame IDs"],"evidence":"short visible observation"}.
Use allowed frame IDs only. For a decrease, cite at least TWO frames in
global_frames AND in a supported removal change. Unchanged answers may use
changes:[]; global_frames must still cite at least one reviewed frame.
Keep every phrase under 8 words and the entire JSON brief. No chain of thought;
report short observations only, not a step-by-step reasoning trace."""


def count_answer(value):
    """Canonical count contract shared with the initial pilot, without imports."""
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str):
        value = value.strip()
        if value == "UNKNOWN":
            return value
        if re.fullmatch(r"[0-9]{1,9}", value):
            return str(int(value))
    raise ValueError("answer_must_be_nonnegative_integer_or_UNKNOWN")


def _frame_id(value):
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return str(int(value))
    return None


def _frame_list(value, allowed, path, issues):
    if not isinstance(value, list):
        issues.append(path + ":expected_frame_list")
        return []
    normalized = [_frame_id(item) for item in value]
    if any(item is None for item in normalized):
        issues.append(path + ":invalid_frame_id_type")
    valid = [item for item in normalized if item is not None]
    if len(valid) != len(set(valid)):
        issues.append(path + ":duplicate_frame_ids")
    if not set(valid) <= allowed:
        issues.append(path + ":frame_id_not_in_montage")
    # Invalid IDs cannot satisfy a policy requirement by inflating view count.
    return list(dict.fromkeys(item for item in valid if item in allowed))


def _phrase(value, path, issues):
    if not isinstance(value, str) or not value.strip():
        issues.append(path + ":nonempty_phrase_required")
        return ""
    value = value.strip()
    # The prompt requests short phrases. This generous hard limit prevents a
    # verbosity preference from silently changing the accuracy denominator.
    if len(value) > 240:
        issues.append(path + ":phrase_exceeds_240_characters")
    return value


def audit_review(obj, initial_answer, allowed_ids):
    """Extract a valid final answer and independently audit its declarations.

    Invalid/non-JSON answer is an invalid output (ValueError). A valid count is
    retained even if metadata is incomplete or the declared change violates
    policy. ``metadata_valid`` and ``policy_valid`` are separate diagnostics;
    neither is visual verification, answer correctness, or an acceptance gate.
    """
    if not isinstance(obj, dict) or "answer" not in obj:
        raise ValueError("json_object_with_answer_required")
    answer = count_answer(obj["answer"])
    initial = count_answer(initial_answer)
    normalized_allowed = [_frame_id(value) for value in allowed_ids]
    if any(value is None for value in normalized_allowed) or not normalized_allowed:
        raise ValueError("allowed_ids_must_be_nonempty_numeric_frame_ids")
    allowed = set(normalized_allowed)
    issues = []
    violations = []
    missing, extra = EXPECTED_FIELDS - set(obj), set(obj) - EXPECTED_FIELDS
    if missing:
        issues.append("missing_fields:" + ",".join(sorted(missing)))
    if extra:
        issues.append("unexpected_fields:" + ",".join(sorted(extra)))
    fields = {"answer": answer}
    for name in ("unit", "anchor", "scope", "global_note"):
        fields[name] = _phrase(obj.get(name), name, issues)
    changed = answer != initial
    fields["changed"] = obj.get("changed")
    if type(obj.get("changed")) is not bool:
        issues.append("changed:explicit_boolean_required")
    elif obj["changed"] != changed:
        issues.append("changed:does_not_match_answer_comparison")
    fields["global_frames"] = _frame_list(obj.get("global_frames"), allowed,
                                           "global_frames", issues)
    if not fields["global_frames"]:
        issues.append("global_frames:at_least_one_valid_frame_required")

    raw_changes = obj.get("changes")
    if not isinstance(raw_changes, list):
        issues.append("changes:expected_list")
        raw_changes = []
    if len(raw_changes) > MAX_CHANGES:
        issues.append("changes:more_than_three")
    if changed and not raw_changes:
        issues.append("changes:changed_answer_requires_change_record")
    fields["changes"] = []
    supported_removals = []
    for index, change in enumerate(raw_changes):
        path = f"changes[{index}]"
        if not isinstance(change, dict):
            issues.append(path + ":expected_object")
            continue
        if set(change) != CHANGE_FIELDS:
            issues.append(path + ":unexpected_or_missing_fields")
        op, reason = change.get("op"), change.get("reason")
        if not isinstance(op, str) or op not in OPERATIONS:
            issues.append(path + ".op:invalid_operation")
        if not isinstance(reason, str) or reason not in REASONS:
            issues.append(path + ".reason:invalid_reason")
        subject = _phrase(change.get("subject"), path + ".subject", issues)
        evidence = _phrase(change.get("evidence"), path + ".evidence", issues)
        frames = _frame_list(change.get("frames"), allowed, path + ".frames", issues)
        if not frames:
            issues.append(path + ".frames:at_least_one_valid_frame_required")
        normalized = {"op": op, "subject": subject, "reason": reason,
                      "frames": frames, "evidence": evidence}
        fields["changes"].append(normalized)
        if isinstance(op, str) and op in REMOVAL_OPERATIONS:
            if reason in ("not_seen", "partial_visibility"):
                violations.append(path + ":absence_or_crop_is_not_global_removal_evidence")
            if isinstance(reason, str) and reason in REMOVAL_REASONS and subject and evidence:
                supported_removals.append(normalized)

    numeric_decrease = initial != "UNKNOWN" and answer != "UNKNOWN" and int(answer) < int(initial)
    if numeric_decrease:
        if len(fields["global_frames"]) < 2:
            violations.append("decrease:requires_two_global_frames")
        if not any(len(change["frames"]) >= 2 for change in supported_removals):
            violations.append("decrease:requires_cross_view_supported_removal")
        if not fields["global_note"]:
            violations.append("decrease:requires_global_observation")
    return {"answer": answer, "fields": fields, "answer_changed": changed,
            "numeric_decrease": numeric_decrease,
            "metadata_valid": not issues, "metadata_issues": issues,
            "policy_valid": not violations, "policy_violations": violations,
            "visual_truth_verified": False, "fallback_applied": False,
            "protocol_version": VERSION}


def parse_review(text, initial_answer, allowed_ids):
    """Parse the service text; tolerate one JSON code fence like the old arm."""
    if not isinstance(text, str):
        raise ValueError("response_text_required")
    text = text.strip()
    wrapped = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    try:
        obj = json.loads(wrapped[1].strip() if wrapped else text)
    except json.JSONDecodeError as exc:
        raise ValueError("response_must_be_json") from exc
    return audit_review(obj, initial_answer, allowed_ids)
