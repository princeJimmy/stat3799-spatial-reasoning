"""Instance-ledger recount protocol (arm E); offline parsing and audit only.

Direction 3 of the fresh validation: instead of a free-text change log (D), the
model must enumerate every distinct physical instance it counts, with the frames
where each instance is visible, and list rejected candidates (duplicates,
category/relation mismatches). The final count is DERIVED BY CODE from the
ledger (number of listed instances), so the model cannot state one number and
justify another. This module reads no images, references, credentials or files.

Nothing here verifies that a listed instance is real or that two frames show
the same object. Audits test declarations only (visual_truth_verified=False).
"""

import json
import re


VERSION = "instance_ledger_recount_v1"
MAX_INSTANCES = 30
MAX_REJECTED = 6
EXPECTED_FIELDS = {"target", "instances", "rejected", "answer"}
INSTANCE_FIELDS = {"id", "desc", "frames"}
REJECTED_FIELDS = {"desc", "why", "frames"}
WHY = {"category_mismatch", "relation_mismatch", "out_of_scope", "uncertain"}
DUPLICATE = re.compile(r"duplicate_of:(I[0-9]{1,2})")
INSTANCE_ID = re.compile(r"I[0-9]{1,2}")

LEDGER_INSTRUCTION = """Recount a counting question about ONE indoor scene by building an instance ledger.
The first image is the original eight-frame montage. Extra images are clearer
originals of labelled montage frames, NOT new viewpoints. Use ALL eight views.
The previous answer is only a hypothesis; do not assume it is right or wrong.
First fix the target: which category, relation and scope the question asks about.
Then list EVERY distinct physical instance that satisfies the target, ONCE each.
If the question counts parts or levels (legs, shelves, doors, tiers), each part is an instance.
The same physical object seen in several frames is ONE instance: list it once and
cite all frames where it is visible. Use position cues (walls, furniture, windows)
to decide whether two sightings are the same object. An object cropped or hidden
in one frame still counts if another frame shows it.
Put candidates you did NOT count in "rejected": a repeat sighting of a listed
instance (why "duplicate_of:I<n>"), wrong category, wrong relation, outside the
asked scope, or too uncertain. Object numbers are optional cues, not ground truth.
Return ONLY compact JSON with these exact fields:
{"target":"short phrase","instances":[{"id":"I1","desc":"object + location cue","frames":["frame ID"]}],
"rejected":[{"desc":"short phrase","why":"duplicate_of:I1|category_mismatch|relation_mismatch|out_of_scope|uncertain","frames":["frame ID"]}],
"answer":"number of instances, or UNKNOWN"}
answer MUST equal the number of instances listed. Use UNKNOWN only if the target
cannot be counted from these views. Use allowed frame IDs only. At most 30
instances and 6 rejected. Keep every phrase under 10 words. No chain of thought."""


def count_answer(value):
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
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return str(int(value))
    return None


def _frames(value, allowed, path, issues):
    if not isinstance(value, list) or not value:
        issues.append(path + ":nonempty_frame_list_required")
        return []
    ids = [_frame_id(item) for item in value]
    if any(item is None for item in ids):
        issues.append(path + ":invalid_frame_id_type")
    ids = [item for item in ids if item is not None]
    if not set(ids) <= allowed:
        issues.append(path + ":frame_id_not_in_montage")
    return list(dict.fromkeys(item for item in ids if item in allowed))


def _phrase(value, path, issues):
    if not isinstance(value, str) or not value.strip():
        issues.append(path + ":nonempty_phrase_required")
        return ""
    if len(value) > 240:
        issues.append(path + ":phrase_exceeds_240_characters")
    return value.strip()


def audit_ledger(obj, initial_answer, allowed_ids):
    """Derive the final count from the ledger and audit its declarations.

    Pre-registered final-answer rule (frozen before any E output exists):
      * declared answer UNKNOWN -> final UNKNOWN;
      * otherwise final = number of instance entries with a unique, well-formed
        id (exact repeated ids are counted once). A mismatch between the
        declared number and the ledger is recorded, never resolved toward A.
    Non-JSON, a missing answer, or a non-list ``instances`` is invalid output.
    """
    if not isinstance(obj, dict) or "answer" not in obj:
        raise ValueError("json_object_with_answer_required")
    declared = count_answer(obj["answer"])
    initial = count_answer(initial_answer)
    if not isinstance(obj.get("instances"), list):
        raise ValueError("instances_list_required")
    allowed = {_frame_id(value) for value in allowed_ids}
    if None in allowed or not allowed:
        raise ValueError("allowed_ids_must_be_nonempty_numeric_frame_ids")
    issues = []
    missing, extra = EXPECTED_FIELDS - set(obj), set(obj) - EXPECTED_FIELDS
    if missing:
        issues.append("missing_fields:" + ",".join(sorted(missing)))
    if extra:
        issues.append("unexpected_fields:" + ",".join(sorted(extra)))
    target = _phrase(obj.get("target"), "target", issues)

    raw_instances = obj["instances"]
    if len(raw_instances) > MAX_INSTANCES:
        issues.append("instances:more_than_30")
    instances, seen = [], set()
    for index, item in enumerate(raw_instances[:MAX_INSTANCES]):
        path = f"instances[{index}]"
        if not isinstance(item, dict):
            issues.append(path + ":expected_object")
            continue
        if set(item) != INSTANCE_FIELDS:
            issues.append(path + ":unexpected_or_missing_fields")
        iid = item.get("id")
        if not isinstance(iid, str) or not INSTANCE_ID.fullmatch(iid.strip()):
            issues.append(path + ".id:invalid_instance_id")
            continue
        iid = iid.strip()
        if iid in seen:
            issues.append(path + ".id:repeated_instance_id")
            continue
        seen.add(iid)
        instances.append({"id": iid, "desc": _phrase(item.get("desc"), path + ".desc", issues),
                          "frames": _frames(item.get("frames"), allowed, path + ".frames", issues)})

    raw_rejected = obj.get("rejected", [])
    if not isinstance(raw_rejected, list):
        issues.append("rejected:expected_list")
        raw_rejected = []
    if len(raw_rejected) > MAX_REJECTED:
        issues.append("rejected:more_than_6")
    rejected = []
    for index, item in enumerate(raw_rejected[:MAX_REJECTED]):
        path = f"rejected[{index}]"
        if not isinstance(item, dict):
            issues.append(path + ":expected_object")
            continue
        if set(item) != REJECTED_FIELDS:
            issues.append(path + ":unexpected_or_missing_fields")
        why = item.get("why")
        why = why.strip() if isinstance(why, str) else why
        duplicate = DUPLICATE.fullmatch(why) if isinstance(why, str) else None
        if duplicate:
            kind = "duplicate"
            if duplicate[1] not in seen:
                issues.append(path + ".why:duplicate_of_unknown_instance")
        elif isinstance(why, str) and why in WHY:
            kind = why
        else:
            kind = "invalid"
            issues.append(path + ".why:invalid_reason")
        rejected.append({"desc": _phrase(item.get("desc"), path + ".desc", issues), "why": why,
                         "kind": kind, "frames": _frames(item.get("frames"), allowed, path + ".frames", issues)})

    ledger_count = len(instances)
    final = "UNKNOWN" if declared == "UNKNOWN" else str(ledger_count)
    mismatch = declared != "UNKNOWN" and int(declared) != ledger_count
    if mismatch:
        issues.append("answer:declared_count_differs_from_ledger")
    frames_used = sorted({f for row in instances for f in row["frames"]}, key=int)
    multi_frame = sum(len(row["frames"]) >= 2 for row in instances)
    return {
        "answer": final, "declared_answer": declared, "ledger_count": ledger_count,
        "declared_ledger_mismatch": mismatch, "target": target,
        "instances": instances, "rejected": rejected,
        "duplicate_rejections": sum(row["kind"] == "duplicate" for row in rejected),
        "multi_frame_instances": multi_frame, "frames_cited": frames_used,
        "answer_changed": final != initial,
        "numeric_direction": _direction(initial, final),
        "metadata_valid": not issues, "metadata_issues": issues,
        "visual_truth_verified": False, "fallback_applied": False,
        "protocol_version": VERSION,
    }


def _direction(initial, final):
    if initial == "UNKNOWN" or final == "UNKNOWN":
        return "unchanged" if initial == final else ("from_unknown" if initial == "UNKNOWN" else "to_unknown")
    a, e = int(initial), int(final)
    return "increase" if e > a else "decrease" if e < a else "unchanged"


def parse_ledger(text, initial_answer, allowed_ids):
    if not isinstance(text, str):
        raise ValueError("response_text_required")
    text = text.strip()
    wrapped = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    try:
        obj = json.loads(wrapped[1].strip() if wrapped else text)
    except json.JSONDecodeError as exc:
        raise ValueError("response_must_be_json") from exc
    return audit_ledger(obj, initial_answer, allowed_ids)
