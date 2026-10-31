#!/usr/bin/env python3
"""Offline object evidence contract. Does not import an API client or count objects.

The registry is a separately curated input, never part of a VLM response. Passing
validation means an inspectable evidence record, not a certified physical truth.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re

VERSION = "object_evidence_v2.0"
STATES = {"accepted_evidence_record", "rejected", "undetermined", "invalid_row"}


class ContractError(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise ContractError(reason)


def keys(obj, expected):
    require(isinstance(obj, dict) and set(obj) == set(expected), "unexpected_or_missing_fields")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def ident(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", value))


def digits(value):
    return isinstance(value, str) and bool(re.fullmatch(r"0|[1-9][0-9]*", value))


def bbox(value):
    require(isinstance(value, list) and len(value) == 4 and all(
        type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in value), "invalid_normalized_bbox")
    require(value[0] < value[2] and value[1] < value[3], "empty_or_reversed_bbox")


def sha(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def check_marker(m):
    keys(m, {"marker_key", "requested_digits", "visibility", "read_digits", "bbox", "evidence"})
    require(ident(m["marker_key"]) and digits(m["requested_digits"]), "invalid_marker_identity")
    require(m["visibility"] in {"visible", "absent", "unclear"}, "invalid_visibility")
    require(text(m["evidence"]), "missing_marker_evidence")
    if m["visibility"] == "visible":
        require(digits(m["read_digits"]) and m["read_digits"] == m["requested_digits"], "visible_digits_must_match_requested_id")
        bbox(m["bbox"])
    else:
        require(m["read_digits"] is None, "unreadable_or_absent_digits_must_be_null")
        if m["visibility"] == "absent":
            require(m["bbox"] is None, "absent_marker_has_no_bbox")
        elif m["bbox"] is not None:
            bbox(m["bbox"])


def check_candidate(c):
    keys(c, {"candidate_key", "bbox", "visible_parts", "category", "category_evidence"})
    require(ident(c["candidate_key"]), "invalid_candidate_key")
    bbox(c["bbox"])
    require(isinstance(c["visible_parts"], list) and len(c["visible_parts"]) > 0 and all(text(p) for p in c["visible_parts"]), "missing_visible_parts")
    require(c["category"] in {"chair", "not_chair", "unknown"}, "invalid_candidate_category")
    require(text(c["category_evidence"]), "missing_category_evidence")


def indexed(items, field, check):
    """One bad shared record only poisons rows referring to that record."""
    found, errors = {}, {}
    for i, obj in enumerate(items):
        key = obj.get(field) if isinstance(obj, dict) else None
        if not ident(key):
            errors[f"@index:{i}"] = "missing_or_invalid_shared_key"
            continue
        if key in found or key in errors:
            errors[key] = "duplicate_shared_key"
            found.pop(key, None)
            continue
        try:
            check(obj)
            found[key] = obj
        except (ContractError, TypeError, ValueError, OSError) as exc:
            errors[key] = str(exc)
    return found, errors


def check_scope(s, candidate):
    keys(s, {"status", "evidence", "anchor_candidate", "reference_frame"})
    require(s["status"] in {"in_scope", "out_of_scope", "unknown", "not_applicable"}, "invalid_scope_status")
    require(s["anchor_candidate"] is None or ident(s["anchor_candidate"]), "invalid_scope_anchor")
    require(s["reference_frame"] is None or text(s["reference_frame"]), "invalid_scope_reference")
    if candidate is None or candidate["category"] == "not_chair":
        require(s["status"] == "not_applicable" and s["evidence"] is None and s["anchor_candidate"] is None and s["reference_frame"] is None,
                "scope_not_applicable_required_without_target_candidate")
    else:
        require(s["status"] != "not_applicable" and text(s["evidence"]), "scope_evidence_required_for_possible_target")
        if candidate["category"] == "unknown":
            require(s["status"] == "unknown", "unknown_category_requires_unknown_scope")


def check_uncertainties(items):
    require(isinstance(items, list), "uncertainties_must_be_array")
    for u in items:
        keys(u, {"kind", "stage", "detail"})
        require(u["kind"] in {"concrete_relevant", "out_of_scope", "unsupported_offscreen"}, "invalid_uncertainty_kind")
        require(u["stage"] in {"marker", "binding", "category", "scope", "coverage"}, "invalid_uncertainty_stage")
        require(text(u["detail"]), "missing_uncertainty_detail")
        if u["kind"] == "unsupported_offscreen":
            require(u["stage"] == "coverage", "generic_offscreen_is_coverage_only")


def check_registry(registry, allow_synthetic=False):
    """Registry provenance is checked; human authorship itself is an external trust boundary."""
    keys(registry, {"registry_version", "entries"})
    require(registry["registry_version"] == VERSION and isinstance(registry["entries"], list), "invalid_registry_envelope")
    def check(entry):
        keys(entry, {"support_id", "kind", "image_sha256", "marker_digits", "candidate_bbox", "binding_result", "capabilities",
                     "method", "source_path", "source_sha256", "curator_confirmed", "human_confirmed", "synthetic"})
        require(ident(entry["support_id"]) and sha(entry["image_sha256"]) and digits(entry["marker_digits"]), "invalid_support_identity")
        bbox(entry["candidate_bbox"])
        require(entry["binding_result"] in {"supported", "unsupported", "unknown"}, "invalid_support_binding")
        require(entry["capabilities"] == ["binding"], "registry_only_attests_binding_not_category_scope_or_coverage")
        require(entry["kind"] in {"human_full_frame_region_review", "author_instance_projection", "synthetic_fixture"}, "unsupported_provenance_kind")
        require(text(entry["method"]) and type(entry["human_confirmed"]) is bool and type(entry["synthetic"]) is bool,
                "missing_provenance_details")
        require(entry["curator_confirmed"] is True, "support_not_curator_confirmed")
        if entry["synthetic"]:
            require(allow_synthetic and entry["kind"] == "synthetic_fixture" and entry["human_confirmed"] is False,
                    "synthetic_support_forbidden_in_real_validation")
            require(entry["source_path"] is None and entry["source_sha256"] is None, "synthetic_support_has_no_real_source")
        else:
            require(entry["kind"] != "synthetic_fixture", "synthetic_kind_requires_synthetic_flag")
            require(entry["human_confirmed"] is (entry["kind"] == "human_full_frame_region_review"), "human_provenance_flag_mismatch")
            require(text(entry["source_path"]) and sha(entry["source_sha256"]), "missing_source_artifact")
            path = Path(entry["source_path"])
            require(path.is_file(), "source_artifact_unavailable")
            require(hashlib.sha256(path.read_bytes()).hexdigest() == entry["source_sha256"], "source_artifact_hash_mismatch")
            if entry["kind"] == "author_instance_projection":
                # An author-provided numeric centroid does not establish which
                # visible surface owns it. A curator must inspect this chain.
                try:
                    source = json.loads(path.read_text())
                except (ValueError, UnicodeError):
                    raise ContractError("author_support_requires_auditable_region_chain_json")
                require(isinstance(source, dict) and source.get("evidence_kind") == "projected_instance_region",
                        "centroid_or_text_label_is_not_instance_region_support")
                require(source.get("image_sha256") == entry["image_sha256"] and source.get("marker_digits") == entry["marker_digits"] and
                        source.get("candidate_bbox") == entry["candidate_bbox"], "author_region_chain_identity_mismatch")
                require(all(source.get(k) is True for k in ("id_mapping_verified", "camera_alignment_verified", "occlusion_checked")),
                        "author_region_chain_incomplete")
                require(text(source.get("instance_region_path")) and sha(source.get("instance_region_sha256")), "author_instance_region_artifact_missing")
                region = Path(source["instance_region_path"])
                require(region.is_file() and hashlib.sha256(region.read_bytes()).hexdigest() == source["instance_region_sha256"],
                        "author_instance_region_hash_mismatch")
    return indexed(registry["entries"], "support_id", check)


def result(row, index):
    return {"row_index": index, "row_key": row.get("row_key") if isinstance(row, dict) else None,
            "decision": "invalid_row", "claim": "none", "marker_status": "unvalidated", "binding_status": "unvalidated",
            "category_status": "unvalidated", "scope_status": "unvalidated", "id_merge_allowed": False, "id_link_record_eligible": False,
            "reasons": [], "warnings": [], "accepted_support_ids": []}


def validate_document(doc, registry=None, *, allow_synthetic=False):
    """Validate isolated rows, then conservatively quarantine identity conflicts.

    No global count or question refusal is produced. Unknown scope does not erase
    a checked binding/category; absent ID rejects only the ID-in-frame assertion.
    """
    envelope = {"protocol_version": VERSION, "document_status": "invalid_document", "global_errors": [],
                "shared_errors": {}, "rows": [], "semantics": "protocol_admissibility_not_physical_truth",
                "scene_count": None, "human_ground_truth": False}
    try:
        keys(doc, {"protocol_version", "synthetic", "frame", "question_scope", "markers", "candidates", "observations"})
        require(doc["protocol_version"] == VERSION and type(doc["synthetic"]) is bool, "invalid_protocol_version_or_synthetic_flag")
        require(not doc["synthetic"] or allow_synthetic, "synthetic_document_requires_explicit_test_mode")
        keys(doc["frame"], {"frame_id", "image_sha256", "width", "height"})
        require(text(doc["frame"]["frame_id"]) and sha(doc["frame"]["image_sha256"]), "invalid_frame_identity")
        require(all(type(doc["frame"][k]) is int and doc["frame"][k] > 0 for k in ("width", "height")), "invalid_frame_dimensions")
        require(doc["question_scope"] in {"visible_in_frame", "relation_to_anchor"}, "invalid_question_scope")
        for k in ("markers", "candidates", "observations"):
            require(isinstance(doc[k], list), k + "_must_be_array")
        supports, support_errors = check_registry(registry if registry is not None else {"registry_version": VERSION, "entries": []}, allow_synthetic and doc["synthetic"])
    except (ContractError, OSError, TypeError) as exc:
        envelope["global_errors"].append(str(exc))
        return envelope
    markers, marker_errors = indexed(doc["markers"], "marker_key", check_marker)
    candidates, candidate_errors = indexed(doc["candidates"], "candidate_key", check_candidate)
    envelope["shared_errors"] = {"markers": marker_errors, "candidates": candidate_errors, "support_registry": support_errors}
    rows = envelope["rows"]
    valid_context = {}
    row_keys = {}
    for i, row in enumerate(doc["observations"]):
        out = result(row, i)
        rows.append(out)
        try:
            keys(row, {"row_key", "kind", "target_id", "marker_ref", "candidate_ref", "binding", "scope", "uncertainties"})
            require(ident(row["row_key"]), "invalid_row_key")
            row_keys.setdefault(row["row_key"], []).append(i)
            require(row["kind"] in {"id_assertion", "candidate_inventory"}, "invalid_row_kind")
            marker = None
            if row["kind"] == "id_assertion":
                require(digits(row["target_id"]) and ident(row["marker_ref"]), "id_assertion_requires_target_and_marker")
                require(row["marker_ref"] in markers, "missing_or_invalid_marker_dependency")
                marker = markers[row["marker_ref"]]
                require(marker["requested_digits"] == row["target_id"], "target_marker_mismatch")
            else:
                require(row["target_id"] is None and row["marker_ref"] is None, "inventory_identity_fields_must_be_null")
            candidate = None
            if row["candidate_ref"] is not None:
                require(ident(row["candidate_ref"]) and row["candidate_ref"] in candidates, "missing_or_invalid_candidate_dependency")
                candidate = candidates[row["candidate_ref"]]
            require(row["kind"] != "candidate_inventory" or candidate is not None, "inventory_requires_physical_candidate")
            binding = row["binding"]
            keys(binding, {"status", "reason", "support_refs"})
            require(binding["status"] in {"supported", "unsupported", "unknown", "not_applicable"}, "invalid_binding_status")
            require(isinstance(binding["support_refs"], list) and all(ident(s) for s in binding["support_refs"]) and
                    len(set(binding["support_refs"])) == len(binding["support_refs"]), "invalid_support_references")
            absent_or_inventory = marker is None or marker["visibility"] == "absent"
            if absent_or_inventory:
                require(binding["status"] == "not_applicable" and binding["reason"] is None and not binding["support_refs"],
                        "binding_not_applicable_requires_null_reason_and_no_support")
                if marker is not None:
                    require(candidate is None, "absent_target_cannot_have_associated_candidate")
            else:
                require(binding["status"] != "not_applicable" and text(binding["reason"]), "binding_reason_required")
                if marker["visibility"] == "unclear" or candidate is None:
                    require(binding["status"] == "unknown" and not binding["support_refs"], "unreadable_or_missing_candidate_binding_must_be_unknown")
            check_scope(row["scope"], candidate)
            if row["scope"]["anchor_candidate"] is not None:
                require(row["scope"]["anchor_candidate"] in candidates, "missing_or_invalid_anchor_dependency")
            if doc["question_scope"] == "relation_to_anchor" and row["scope"]["status"] in {"in_scope", "out_of_scope"}:
                require(row["scope"]["anchor_candidate"] is not None and text(row["scope"]["reference_frame"]), "relation_scope_requires_anchor_and_reference")
                require(row["scope"]["anchor_candidate"] != row["candidate_ref"], "scope_anchor_cannot_be_target_itself")
            check_uncertainties(row["uncertainties"])
            external_results = set()
            for sid in binding["support_refs"]:
                require(sid in supports, "missing_or_invalid_support_dependency")
                s = supports[sid]
                require(marker is not None and candidate is not None, "support_requires_marker_and_candidate")
                require(s["image_sha256"] == doc["frame"]["image_sha256"] and s["marker_digits"] == marker["requested_digits"] and
                        s["candidate_bbox"] == candidate["bbox"], "support_does_not_match_frame_marker_candidate")
                external_results.add(s["binding_result"])
                out["accepted_support_ids"].append(sid)
            out["marker_status"] = marker["visibility"] if marker else "not_applicable"
            out["category_status"] = candidate["category"] if candidate else "not_applicable"
            out["scope_status"] = row["scope"]["status"]
            out["binding_status"] = binding["status"]
            out["decision"] = "undetermined"
            out["claim"] = "id_bound_chair_in_scope" if marker else "physical_chair_candidate_in_scope"
            if marker and marker["visibility"] == "absent":
                out.update(decision="rejected", claim="target_id_visible_in_this_frame")
                out["reasons"].append("target_id_reported_absent_not_no_chairs")
            elif marker and marker["visibility"] == "unclear":
                out["reasons"].append("target_digits_unreadable")
            elif candidate is None:
                out["reasons"].append("no_localized_physical_candidate")
            else:
                if marker:
                    if len(external_results) > 1:
                        out["binding_status"] = "unknown"
                        out["reasons"].append("conflicting_external_binding_support")
                    elif external_results == {"unsupported"}:
                        out["binding_status"] = "unsupported"
                        out["decision"] = "rejected"
                        out["reasons"].append("external_support_rejects_this_binding_not_candidate_class")
                    elif external_results == {"supported"} and binding["status"] == "supported":
                        out["binding_status"] = "supported"
                    else:
                        out["binding_status"] = "unknown"
                        out["reasons"].append("binding_lacks_concordant_external_support")
                identity_ok = marker is None or out["binding_status"] == "supported"
                if identity_ok:
                    if candidate["category"] == "not_chair":
                        out["decision"] = "rejected"
                        out["reasons"].append("localized_candidate_visually_described_as_not_chair")
                    elif candidate["category"] == "unknown":
                        out["reasons"].append("candidate_category_unresolved")
                    elif row["scope"]["status"] == "out_of_scope":
                        out["decision"] = "rejected"
                        out["reasons"].append("chair_evidence_preserved_but_scope_excluded")
                    elif row["scope"]["status"] == "unknown":
                        out["reasons"].append("scope_unresolved_binding_and_category_preserved")
                    else:
                        out["decision"] = "accepted_evidence_record"
                        out["reasons"].append("traceable_record_admitted_not_ground_truth")
                relevant = [u for u in row["uncertainties"] if u["kind"] == "concrete_relevant"]
                if relevant and out["decision"] == "accepted_evidence_record":
                    out["decision"] = "undetermined"
                    out["reasons"].append("concrete_relevant_issue_requires_resolution")
                if any(u["kind"] == "unsupported_offscreen" for u in row["uncertainties"]):
                    out["warnings"].append("generic_offscreen_concern_does_not_block_visible_record_or_prove_scene_completeness")
                if any(u["kind"] == "out_of_scope" for u in row["uncertainties"]):
                    out["warnings"].append("declared_out_of_scope_uncertainty_is_nonblocking_and_requires_review")
            # Even an accepted local link does not validate ID consistency across
            # frames. Cross-frame merge/count stays disabled in this revision.
            out["id_link_record_eligible"] = bool(marker and out["decision"] == "accepted_evidence_record")
            valid_context[i] = (row, marker, candidate)
        except (ContractError, TypeError) as exc:
            out["decision"] = "invalid_row"
            out["id_merge_allowed"] = False
            out["id_link_record_eligible"] = False
            out["reasons"] = [str(exc)]

    # Duplicate keys are invalid only for those rows. Ambiguous physical identity
    # is never resolved by majority vote, proximity, or automatic deduplication.
    for indices in row_keys.values():
        if len(indices) > 1:
            for i in indices:
                rows[i].update(decision="invalid_row", id_merge_allowed=False, id_link_record_eligible=False)
                rows[i]["reasons"].append("duplicate_row_key")
                valid_context.pop(i, None)
    same_target, same_candidate, same_pair = {}, {}, {}
    for i, (row, marker, candidate) in valid_context.items():
        if not marker:
            continue
        same_target.setdefault(marker["requested_digits"], []).append(i)
        if candidate and marker["visibility"] == "visible":
            same_pair.setdefault((marker["requested_digits"], candidate["candidate_key"]), []).append(i)
            if row["binding"]["status"] in {"supported", "unknown"}:
                # Exact duplicate regions under different local names are also
                # quarantined; overlapping boxes alone do not establish identity.
                same_candidate.setdefault(tuple(candidate["bbox"]), []).append(i)
    def quarantine(indices, reason):
        for i in indices:
            if rows[i]["decision"] != "invalid_row":
                rows[i].update(decision="undetermined", id_merge_allowed=False, id_link_record_eligible=False)
                rows[i]["reasons"].append(reason)
    for indices in same_target.values():
        visibility = {valid_context[i][1]["visibility"] for i in indices}
        candidates_for_id = {valid_context[i][2]["candidate_key"] for i in indices if valid_context[i][2] is not None and
                             valid_context[i][0]["binding"]["status"] in {"supported", "unknown"}}
        if "absent" in visibility and "visible" in visibility:
            quarantine(indices, "conflicting_visibility_for_same_id")
        if len(candidates_for_id) > 1:
            quarantine(indices, "one_id_multiple_physical_candidates")
    for indices in same_candidate.values():
        if len({valid_context[i][1]["requested_digits"] for i in indices}) > 1:
            quarantine(indices, "multiple_ids_one_physical_candidate")
    for indices in same_pair.values():
        if len(indices) > 1:
            signatures = {(valid_context[i][0]["binding"]["status"], valid_context[i][0]["scope"]["status"]) for i in indices}
            if len(signatures) > 1:
                quarantine(indices, "conflicting_duplicate_assertions")
            else:
                for i in indices:
                    rows[i]["warnings"].append("duplicate_assertion_not_an_additional_object")
    envelope["document_status"] = "validated_with_row_results"
    envelope["summary"] = {state: sum(r["decision"] == state for r in rows) for state in sorted(STATES)}
    return envelope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--allow-synthetic", action="store_true", help="Fixed offline synthetic fixtures only")
    args = parser.parse_args()
    document = json.loads(args.input.read_text())
    registry = json.loads(args.registry.read_text()) if args.registry else None
    output = validate_document(document, registry, allow_synthetic=args.allow_synthetic)
    rendered = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
    else:
        print(rendered, end="")
    return 0 if output["document_status"] == "validated_with_row_results" else 2


if __name__ == "__main__":
    raise SystemExit(main())
