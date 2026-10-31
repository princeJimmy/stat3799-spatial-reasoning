#!/usr/bin/env python3
"""Object-level audit analysis; references frozen separately before API inference."""
import argparse
from collections import Counter
import copy
import json
import re

import object_verify as exp
import paired_experiment as common
import run

OUT = exp.OUT
STAGES = ("id_visibility", "association", "category", "scope")


def freeze_reference():
    path = OUT / "reference_frozen.json"
    if path.exists():
        print("Blind reference already frozen; unchanged.")
        return
    if (OUT / "ledger.json").exists():
        raise ValueError("Cannot freeze reference after API ledger exists")
    reviewers = [run.read_json(OUT / (name + ".json")) for name in ("blind_a", "blind_b")]
    by_id = [{r["observation_id"]: r for r in reviewer["observations"]} for reviewer in reviewers]
    expected = {t[0] for t in exp.TARGETS}
    if any(set(rows) != expected for rows in by_id):
        raise ValueError("Blind reference targets differ")
    rows = []
    for oid, scene, frame, target, stratum in exp.TARGETS:
        a, b = by_id[0][oid], by_id[1][oid]
        stages = {key: a[key] if a[key] == b[key] else "disagreement" for key in STAGES}
        av, bv = exp.binding_verdict(a), exp.binding_verdict(b)
        rows.append({"cell_id": oid, "review_a": a, "review_b": b, "stage_consensus": stages,
                     "binding_reference": av if av == bv else "disagreement"})
    reference = {"frozen_at": common.now(), "human_confirmed": False,
                 "note": "Two independent fresh-context assistant reviews, not human annotations; common model biases may persist. No old classifications or VLM outputs supplied. Inventory reviewers also saw the target ID checklist; the API inventory is separately unprimed.",
                 "source_hashes": {name: common.digest(reviewer) for name, reviewer in zip(("blind_a", "blind_b"), reviewers)},
                 "rows": rows, "inventories_a": reviewers[0]["inventories"], "inventories_b": reviewers[1]["inventories"]}
    common.atomic_json(path, reference)
    print(json.dumps({"frozen_reference_rows": len(rows), "hash": common.digest(reference)}))


def old_matches(baseline, cell):
    return [{"old_cell": row["cell_id"], "observation_index": obs["observation_index"], **obs}
            for row in baseline if row["scene_id"] == cell["scene_id"] for obs in row["observations"]
            if obs["frame_id"] == cell["frame_id"] and obs["object_id"] == cell["target_id"]]


def inventory_comparison(cell, parsed, baseline, reference):
    previous = [r for r in baseline if r["scene_id"] == cell["scene_id"]]
    ra = next(i for i in reference["inventories_a"] if i["inventory_id"] == cell["cell_id"])
    rb = next(i for i in reference["inventories_b"] if i["inventory_id"] == cell["cell_id"])
    rows = []
    api_id_counts = Counter(c["object_id"] for c in parsed["candidates"] if c["object_id"] is not None)
    for index, cand in enumerate(parsed["candidates"]):
        oid = cand["object_id"]
        matches = []
        for source in (ra, rb):
            hits = [c for c in source["candidates"] if oid is not None and c["object_id"] == oid]
            matches.append(hits[0] if len(hits) == 1 else None)
        supported = api_id_counts.get(oid) == 1 and all(m is not None and m["association"] == "clear" and m["category"] == "chair" for m in matches)
        scope_supported = supported and all(m["scope"] == "yes" for m in matches)
        row = {"inventory_id": cell["cell_id"], "scene_id": cell["scene_id"], "frame_id": cell["frame_id"],
               "candidate_index": index, **copy.deepcopy(cand),
               "blind_id_matches": matches, "blind_both_clear_chair": supported,
               "blind_both_in_scope": scope_supported, "comparisons": []}
        row["duplicate_api_id"] = oid is not None and api_id_counts[oid] > 1
        # Raw blind uncertainties are untyped; conservatively do not claim a
        # resolved in-scope addition when either reviewer lists any issue.
        resolved_scope = scope_supported and not any(m["uncertainties"] for m in matches) and not any(u["kind"] == "concrete_count_relevant" for u in cand["uncertainties"])
        for old in previous:
            same_frame = [o for o in old["observations"] if o["frame_id"] == cell["frame_id"] and oid is not None and o["object_id"] == oid]
            same_scene = [o for o in old["observations"] if oid is not None and o["object_id"] == oid]
            novel = oid is not None and not same_frame
            row["comparisons"].append({"old_cell": old["cell_id"], "same_frame_rows": same_frame,
                "known_id_elsewhere": any(o["frame_id"] != cell["frame_id"] for o in same_scene),
                "known_id_in_scene_table": bool(same_scene),
                "new_readable_id_to_previous_table": oid is not None and not same_scene,
                "id_mentioned_in_old_text": bool(re.search(r"(?<![0-9])" + re.escape(oid) + r"(?![0-9])", old["raw_answer"])) if oid is not None else False,
                "candidate_table_gap": novel,
                "provisional_added_chair_evidence": novel and supported and cand["association"] == "clear" and cand["category"] == "chair",
                "provisional_added_in_scope_evidence": novel and resolved_scope and cand["association"] == "clear" and cand["category"] == "chair" and cand["scope"] == "yes",
                "matching_limit": "ID match plus independent visible-class/association agreement; projected IDs are not segmentation-grounded. Null IDs are not automatically matched or scored."})
        rows.append(row)
    # Report IDs in provisional clear-chair references omitted from current scan too.
    consensus_clear = {c["object_id"] for c in ra["candidates"] if c["object_id"] is not None and c["association"] == "clear" and c["category"] == "chair"} & {
        c["object_id"] for c in rb["candidates"] if c["object_id"] is not None and c["association"] == "clear" and c["category"] == "chair"}
    returned_clear = {c["object_id"] for c in parsed["candidates"] if c["object_id"] is not None and api_id_counts[c["object_id"]] == 1 and c["association"] == "clear" and c["category"] == "chair"}
    return rows, {"inventory_id": cell["cell_id"], "reference_clear_chair_ids": sorted(consensus_clear),
                  "returned_clear_chair_ids": sorted(returned_clear), "reference_ids_not_returned_as_clear_chairs": sorted(consensus_clear - returned_clear),
                  "limit": "Small provisional visible-ID reference; no claim of exhaustive physical-object coverage."}


def raw_inventory_diagnostics(cell, call, baseline):
    """Display invalid inventory evidence without changing any formal score.

    Whole-request and row validity are separate. Even locally valid rows here
    are NOT rescued into the frozen experiment's success metrics.
    """
    result = {"inventory_id": cell["cell_id"], "formal_schema_status": call["schema_status"],
              "not_scored": True, "note": "Post-run diagnostic display only. No repair, normalization or promotion of an invalid inventory into scored results.", "candidates": []}
    try:
        raw = exp.parse_json(call["raw_answer"])
        if not isinstance(raw.get("candidates"), list):
            return result
        for index, cand in enumerate(raw["candidates"]):
            if not isinstance(cand, dict):
                continue
            row = {"index": index, "raw_candidate": cand, "comparisons": [], "violations": []}
            if cand.get("object_id") is not None and cand.get("association") != "clear":
                row["violations"].append("ID supplied despite ambiguous/unestablished association")
            if cand.get("scope") == "yes" and cand.get("category") != "chair":
                row["violations"].append("Affirmative membership for nonchair/uncertain category")
            try:
                exp.parse_inventory(json.dumps({"candidates": [cand]}))
                row["row_schema_status"] = "valid_but_not_rescored"
            except (ValueError, TypeError, KeyError) as error:
                row.update(row_schema_status="invalid", row_error=str(error))
            try:
                oid = exp.canonical_id(cand.get("object_id"))
            except ValueError:
                oid = None
            for old in baseline:
                if old["scene_id"] != cell["scene_id"]:
                    continue
                rows = [r for r in old["observations"] if oid is not None and r["object_id"] == oid]
                row["comparisons"].append({"old_cell": old["cell_id"],
                    "same_frame_row_present": any(r["frame_id"] == cell["frame_id"] for r in rows),
                    "known_id_elsewhere": any(r["frame_id"] != cell["frame_id"] for r in rows),
                    "id_mentioned_in_old_text": bool(re.search(r"(?<![0-9])" + re.escape(oid) + r"(?![0-9])", old["raw_answer"])) if oid is not None else False,
                    "not_scored": True})
            result["candidates"].append(row)
    except (ValueError, TypeError, KeyError):
        result["raw_json_error"] = True
    return result


def summarize():
    plan = run.read_json(OUT / "plan.json")
    exp.validate(plan)
    ledger = run.read_json(OUT / "ledger.json")
    reference = run.read_json(OUT / "reference_frozen.json")
    if ledger["plan_sha256"] != common.digest(plan):
        raise ValueError("Plan mismatch")
    if common.digest(reference) != plan["reference_sha256"]:
        raise ValueError("Reference changed after freeze")
    baseline = run.read_json(OUT / "baseline_private.json")
    ref_by_id = {r["cell_id"]: r for r in reference["rows"]}
    observations, inventories, calls, omissions, coverage, raw_diagnostics = [], [], [], [], [], []
    for cell in plan["cells"]:
        rec = ledger["records"][cell["cell_id"]]
        usage = rec.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        it, ot = usage.get("prompt_tokens"), usage.get("completion_tokens")
        cost = (it + 10 * ot) / 1e6 if it is not None and ot is not None and it <= 32000 else None
        call = {**copy.deepcopy(rec), "kind": cell["kind"], "input_tokens": it, "output_tokens": ot,
                "image_tokens": details.get("image_tokens"), "cached_tokens": details.get("cached_tokens"),
                "estimated_cny_uncached": cost, "schema_status": "not_parsed"}
        parsed = None
        if rec["status"] == "ok":
            try:
                parsed = (exp.parse_verification if cell["kind"] == "verify" else exp.parse_inventory)(rec["raw_answer"])
                call["schema_status"] = "valid"
            except (ValueError, TypeError, KeyError) as err:
                call.update(schema_status="invalid", schema_error=str(err))
        calls.append(call)
        if cell["kind"] == "verify":
            ref = ref_by_id[cell["cell_id"]]
            previous = old_matches(baseline, cell)
            row = {**copy.deepcopy(cell), "reference": ref, "old_observations": previous,
                   "api": parsed, "binding_decision": exp.binding_verdict(parsed) if parsed else "invalid_or_failed",
                   "count_eligibility": exp.eligibility(parsed) if parsed else "pending",
                   "binding_reference": ref["binding_reference"], "stage_agreement": {},
                   "historic_chair_claim": any(o["category"] == "chair" for o in previous), "call": call}
            for stage in STAGES:
                label = ref["stage_consensus"][stage]
                row["stage_agreement"][stage] = parsed[stage] == label if parsed and label != "disagreement" else None
            observations.append(row)
        else:
            row = {**copy.deepcopy(cell), "api": parsed, "call": call}
            inventories.append(row)
            if rec["status"] == "ok":
                raw_diagnostics.append(raw_inventory_diagnostics(cell, call, baseline))
            if parsed:
                extra, cov = inventory_comparison(cell, parsed, baseline, reference)
                omissions.extend(extra)
                coverage.append(cov)
    cross = Counter((r["binding_reference"], r["binding_decision"]) for r in observations)
    historic_errors = [r for r in observations if r["historic_chair_claim"] and r["binding_reference"] == "rejected"]
    clear = [r for r in observations if r["cell_id"] in {"V01", "V02", "V03", "V04"}]
    positives = [r for r in observations if r["binding_reference"] == "retained"]
    unresolved = [r for r in observations if r["binding_reference"] == "unresolved"]
    added_chair = {(r["inventory_id"], r["object_id"]) for r in omissions if any(c["provisional_added_chair_evidence"] for c in r["comparisons"])}
    added_scope = {(r["inventory_id"], r["object_id"]) for r in omissions if any(c["provisional_added_in_scope_evidence"] for c in r["comparisons"])}
    summary = {"verification_n": 12, "inventory_n": 3, "api_attempts": sum(r["api_attempted"] for r in calls),
               "api_ok": sum(r["status"] == "ok" for r in calls), "schema_valid": sum(r["schema_status"] == "valid" for r in calls),
               "verification_schema_valid": sum(r["kind"] == "verify" and r["schema_status"] == "valid" for r in calls),
               "inventory_schema_valid": sum(r["kind"] == "inventory" and r["schema_status"] == "valid" for r in calls),
               "omission_acceptance_status": "all_inventories_valid" if all(r["call"]["schema_status"] == "valid" for r in inventories) else "incomplete_due_to_invalid_or_failed_inventory_not_zero_omissions",
               "verification_decisions": dict(Counter(r["binding_decision"] for r in observations)),
               "reference_decisions": dict(Counter(r["binding_reference"] for r in observations)),
               "decision_cross_tab": [{"reference": a, "api": b, "n": n} for (a, b), n in sorted(cross.items())],
               "clear_cohort_retained": sum(r["binding_decision"] == "retained" for r in clear), "clear_cohort_n": len(clear),
               "consensus_chairs_retained": sum(r["binding_decision"] == "retained" for r in positives), "consensus_chair_n": len(positives),
               "historic_consensus_errors_rejected": sum(r["binding_decision"] == "rejected" for r in historic_errors),
               "historic_consensus_error_n": len(historic_errors), "historic_consensus_error_ids": [r["cell_id"] for r in historic_errors],
               "unresolved_reference_preserved": sum(r["binding_decision"] == "unresolved" for r in unresolved),
               "unresolved_reference_n": len(unresolved),
               "unresolved_reference_promoted_to_chair": [r["cell_id"] for r in unresolved if r["binding_decision"] == "retained"],
               "unresolved_reference_rejected": [r["cell_id"] for r in unresolved if r["binding_decision"] == "rejected"],
               "added_provisional_chair_rows_unique": sorted(added_chair), "added_provisional_in_scope_rows_unique": sorted(added_scope),
               "input_tokens": sum(r["input_tokens"] or 0 for r in calls), "output_tokens": sum(r["output_tokens"] or 0 for r in calls),
               "image_tokens": sum(r["image_tokens"] or 0 for r in calls), "cached_tokens": sum(r["cached_tokens"] or 0 for r in calls),
               "total_estimated_cny_uncached": sum(r["estimated_cny_uncached"] or 0 for r in calls),
               "verification_cost": sum(r["estimated_cny_uncached"] or 0 for r in calls if r["kind"] == "verify"),
               "inventory_cost": sum(r["estimated_cny_uncached"] or 0 for r in calls if r["kind"] == "inventory"),
               "missing_usage_n": sum(r["estimated_cny_uncached"] is None for r in calls),
               "summed_latency_seconds": round(sum(r.get("elapsed_seconds", 0) for r in calls), 3)}
    result = {"generated_at": common.now(), "plan_sha256": common.digest(plan), "human_confirmed": False,
              "reference_note": reference["note"], "rules": plan["rules"], "pricing": plan["pricing"],
              "summary": summary, "observations": observations, "inventories": inventories,
              "omission_comparison": omissions, "scan_reference_coverage": coverage, "calls": calls}
    result["inventory_raw_diagnostics"] = raw_diagnostics
    common.atomic_json(OUT / "analysis.json", result)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["freeze-reference", "summarize"])
    args = p.parse_args()
    freeze_reference() if args.command == "freeze-reference" else summarize()
