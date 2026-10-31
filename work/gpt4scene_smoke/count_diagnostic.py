#!/usr/bin/env python3
"""3 questions x 2 image sizes x 2 answer modes; max 12 fresh API attempts."""
import argparse
import copy
import fcntl
import hashlib
import json
from pathlib import Path
import random
import re
import shutil
import time

from PIL import Image, ImageDraw, ImageOps
import requests
import run
import paired_experiment as common

ROOT = run.ROOT
OUT = ROOT / "results/count_diagnostic12"
GENERATION = {"max_tokens": 4096, "temperature": 0, "enable_thinking": False}
TARGETS = [("scene0011_00", 70), ("scene0251_00", 2719), ("scene0353_00", 3424)]
CONDITIONS = {
    "C1": {"size": 256, "mode": "direct", "label": "256格·直接计数"},
    "C2": {"size": 256, "mode": "evidence", "label": "256格·枚举后合并"},
    "C3": {"size": 512, "mode": "direct", "label": "512格·直接计数"},
    "C4": {"size": 512, "mode": "evidence", "label": "512格·枚举后合并"},
}
BASE = ("The image is a grid of eight marked local views of ONE indoor scene. "
        "Each cell is labeled Frame followed by a frame number. The red object IDs refer to "
        "the same physical objects across views; IDs are labels, not counts. Use only visible "
        "evidence in these views, do not infer unseen objects or guess unreadable IDs. "
        "If the target, direction, or coverage cannot be established, preserve that uncertainty.\n")
DIRECT = "Return only a single nonnegative integer giving the number of distinct objects satisfying the question, or UNKNOWN if a complete count is not supported. Do not give object IDs or explanations."
EVIDENCE = """Return only a JSON object in this exact schema, with no final count:
{"scope":{"anchor_id":null,"reference_frame_id":null,"interpretation":"brief visible target/range/left-right reference","ambiguous":false},
 "observations":[{"object_id":null,"frame_id":"frame number","category":"chair","in_scope":"yes","evidence":"brief directly visible evidence for category and membership","unresolved":[]}],
 "coverage":{"complete":false,"unresolved":["specific remaining issue"]}}
Inspect all eight views. Each observation must describe ONE physical object in ONE frame. Include every visible plausible chair candidate, including excluded or uncertain candidates; do not merge observations across frames yourself. Use only IDs actually readable at that object in that frame, as digit strings; use null if unreadable or ambiguous. frame_id must be one of the provided frame labels. category must be chair, not_chair, or uncertain. in_scope must be yes, no, or uncertain, and must address the question's color/location/target-table restrictions if present. Provide concise visible evidence, not hidden reasoning. unresolved is an array of specific uncertainties; use [] only when none.
For scope, anchor_id is the readable ID of the target table if applicable, otherwise null; reference_frame_id is a provided frame label only if it is needed to define a direction, otherwise null. State the chosen spatial interpretation and set ambiguous=true if another plausible target or reference changes membership. For coverage, complete=true means you claim these views support a complete count of the requested objects; otherwise false and list the limitation. Do not claim complete just because you enumerated everything you noticed. Do not create observations to reach any assumed count. Python will merge observations by readable ID and count only clear, consistent included objects."""


def make_payload(question, frame_ids, image_path, mode):
    if mode not in {"direct", "evidence"}:
        raise ValueError("Unknown mode")
    prompt = BASE + "Available frame labels: " + ", ".join(frame_ids) + ".\nQuestion: " + question + "\n" + (DIRECT if mode == "direct" else EVIDENCE)
    return {"model": common.MODEL, **GENERATION, "messages": [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + run.image_base64(image_path)}}]}]}


def canonical_id(value, nullable=False):
    if value is None and nullable:
        return None
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return str(int(value))
    raise ValueError("Expected a nonnegative integer ID or null")


def string_list(value):
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise ValueError("Unresolved issues must be nonempty strings")
    return list(value)


def parse_direct(raw_text):
    text = raw_text.strip().casefold()
    if re.fullmatch(r"[0-9]+", text):
        return int(text)
    if text in run.NUMBER_WORDS:
        return run.NUMBER_WORDS.index(text)
    return None


def aggregate_evidence(raw_text, frame_ids):
    # A single complete fenced JSON block is a harmless transport wrapper.
    text = raw_text.strip()
    match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, flags=re.S)
    if match:
        text = match[1].strip()
    body = json.loads(text)
    if not isinstance(body, dict) or set(body) != {"scope", "observations", "coverage"}:
        raise ValueError("Invalid evidence root schema")
    scope, observations, coverage = body["scope"], body["observations"], body["coverage"]
    if not isinstance(scope, dict) or set(scope) != {"anchor_id", "reference_frame_id", "interpretation", "ambiguous"}:
        raise ValueError("Invalid scope schema")
    canonical_id(scope["anchor_id"], nullable=True)
    reference = canonical_id(scope["reference_frame_id"], nullable=True)
    allowed = {canonical_id(f) for f in frame_ids}
    if reference is not None and reference not in allowed:
        raise ValueError("Reference frame was not provided")
    if type(scope["ambiguous"]) is not bool or not isinstance(scope["interpretation"], str) or not scope["interpretation"].strip():
        raise ValueError("Invalid scope interpretation")
    if not isinstance(coverage, dict) or set(coverage) != {"complete", "unresolved"} or type(coverage["complete"]) is not bool:
        raise ValueError("Invalid coverage schema")
    coverage_issues = string_list(coverage["unresolved"])
    if not isinstance(observations, list) or len(observations) > 200:
        raise ValueError("Invalid observation list")
    by_id, unknown, excluded_unknown, all_normalized = {}, [], [], []
    for index, obs in enumerate(observations):
        if not isinstance(obs, dict) or set(obs) != {"object_id", "frame_id", "category", "in_scope", "evidence", "unresolved"}:
            raise ValueError("Invalid observation schema")
        oid, frame = canonical_id(obs["object_id"], True), canonical_id(obs["frame_id"])
        if frame not in allowed:
            raise ValueError("Observation frame was not provided")
        if obs["category"] not in {"chair", "not_chair", "uncertain"} or obs["in_scope"] not in {"yes", "no", "uncertain"}:
            raise ValueError("Invalid category or membership")
        if not isinstance(obs["evidence"], str):
            raise ValueError("Evidence must be text")
        issues = string_list(obs["unresolved"])
        normalized = dict(obs, object_id=oid, frame_id=frame, observation_index=index, unresolved=issues)
        all_normalized.append(normalized)
        if oid is None:
            # An unidentifiable candidate clearly outside scope does not affect the count.
            if obs["in_scope"] == "no" and obs["evidence"].strip() and not issues:
                excluded_unknown.append(normalized)
            else:
                unknown.append({"kind": "unreadable_id", "observation_indices": [index], "details": normalized})
        else:
            by_id.setdefault(oid, []).append(normalized)
    groups, confirmed, excluded, unresolved = [], [], [], list(unknown)
    seen_pairs = set()
    duplicate_count = 0
    for obs in all_normalized:
        if obs["object_id"] is not None:
            pair = (obs["object_id"], obs["frame_id"])
            duplicate_count += int(pair in seen_pairs)
            seen_pairs.add(pair)
    for oid, rows in by_id.items():
        categories = {r["category"] for r in rows}
        memberships = {r["in_scope"] for r in rows}
        reasons = []
        if len(categories) > 1 or "uncertain" in categories:
            reasons.append("category_conflict_or_uncertainty")
        if len(memberships) > 1 or "uncertain" in memberships:
            reasons.append("membership_conflict_or_uncertainty")
        if any(not r["evidence"].strip() for r in rows):
            reasons.append("missing_visible_evidence")
        if any(r["unresolved"] for r in rows):
            reasons.append("explicit_unresolved_issue")
        if memberships == {"yes"} and categories != {"chair"}:
            reasons.append("included_nonchair")
        decision = "unresolved" if reasons else "confirmed" if memberships == {"yes"} else "excluded"
        group = {"object_id": oid, "frames": sorted({r["frame_id"] for r in rows}, key=int),
                 "observation_indices": [r["observation_index"] for r in rows], "decision": decision, "reasons": reasons}
        groups.append(group)
        if decision == "confirmed":
            confirmed.append(oid)
        elif decision == "excluded":
            excluded.append(oid)
        else:
            unresolved.append({"kind": "object_conflict", **group})
    if scope["ambiguous"]:
        unresolved.append({"kind": "scope_ambiguous", "details": scope["interpretation"]})
    if not coverage["complete"] or coverage_issues:
        unresolved.append({"kind": "coverage_unresolved", "details": coverage_issues})
    confirmed.sort(key=int)
    excluded.sort(key=int)
    return {"scope": scope, "coverage": coverage, "complete_claim": coverage["complete"],
            "raw_observations": copy.deepcopy(observations), "normalized_observations": all_normalized,
            "groups": groups, "confirmed_ids": confirmed, "confirmed_count": len(confirmed),
            "excluded_ids": excluded, "excluded_unknown_observations": excluded_unknown,
            "unresolved_items": unresolved, "unresolved_count": len(unresolved),
            "raw_observation_count": len(observations), "duplicate_observation_count": duplicate_count,
            "unique_readable_ids": len(by_id),
            "resolved_total": len(confirmed) if not unresolved else None,
            "interpretation_note": "Confirmed means consistent model-supplied records, not independently verified objects. Complete coverage is a model claim. An unresolved confirmed_count is not a final total."}


def supplemental_frame_labels(raw_text, frame_ids):
    """Post-hoc syntax-only diagnostic; never replaces the frozen strict result."""
    result = {"rule": "frame_label_prefix_v1", "changes": [], "analysis_status": "invalid_evidence_schema"}
    try:
        text = raw_text.strip()
        match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, flags=re.S)
        body = json.loads(match[1].strip() if match else text)
        original = copy.deepcopy(body)
        allowed = set(frame_ids)
        def change(container, field, path):
            if not isinstance(container, dict):
                return
            value = container.get(field)
            matched = re.fullmatch(r"Frame ([0-9]+)", value) if isinstance(value, str) else None
            if matched and matched[1] in allowed:
                result["changes"].append({"path": path, "before": value, "after": matched[1]})
                container[field] = matched[1]
        if isinstance(body, dict):
            change(body.get("scope"), "reference_frame_id", "scope.reference_frame_id")
            if isinstance(body.get("observations"), list):
                for index, obs in enumerate(body["observations"]):
                    change(obs, "frame_id", f"observations[{index}].frame_id")
        aggregation = aggregate_evidence(json.dumps(body), frame_ids)
        aggregation["raw_observations"] = original["observations"]
        result.update(analysis_status="unresolved" if aggregation["unresolved_items"] else "resolved", aggregation=aggregation)
    except (ValueError, TypeError, KeyError, IndexError) as error:
        result["schema_error"] = str(error)[:250]
    return result


def prepare_assets():
    assets = {}
    for scene, qid in TARGETS:
        directory = ROOT / "results/scanqa_scene0011_00_q0" if scene == "scene0011_00" else ROOT / "results/paired10/scenes" / scene
        prepared = run.read_json(directory / "prepared.json")
        frame_paths = [(ROOT / p).resolve() for p in prepared["selected_original_paths"] if "/images_2D/" in p]
        if len(frame_paths) != 8:
            raise ValueError("Expected identical eight original frames")
        original_hashes = {Path(info["path"]).resolve(): info["sha256"] for info in prepared["original_images"]}
        for path in frame_paths:
            if path not in original_hashes or hashlib.sha256(path.read_bytes()).hexdigest() != original_hashes[path]:
                raise ValueError("Original image changed")
        dest = OUT / "images" / scene
        dest.mkdir(parents=True, exist_ok=True)
        low = dest / "frames_256.jpg"
        shutil.copyfile(prepared["api_images"]["frames"]["path"], low)
        if run.file_info(low)["sha256"] != prepared["api_images"]["frames"]["sha256"]:
            raise ValueError("Low-resolution input differs from previous montage")
        # High-resolution photo pixels are resampled from ORIGINAL frames, never the old montage.
        # Header geometry and labels scale 2x, preserving the exact 4x2 layout and aspect ratio.
        cell, header, scale = 512, 44, 2
        high_image = Image.new("RGB", (4 * cell, 2 * (cell + header)), "white")
        for i, path in enumerate(frame_paths):
            with Image.open(path) as original:
                fitted = ImageOps.contain(original.convert("RGB"), (cell, cell), Image.Resampling.LANCZOS)
            x, y = (i % 4) * cell, (i // 4) * (cell + header)
            label = Image.new("RGB", (256, 22), "white")
            ImageDraw.Draw(label).text((5, 4), f"Frame {path.stem}", fill="black")
            high_image.paste(label.resize((cell, header), Image.Resampling.NEAREST), (x, y))
            high_image.paste(fitted, (x + (cell - fitted.width) // 2, y + header + (cell - fitted.height) // 2))
        high = dest / "frames_512.jpg"
        high_image.save(high, quality=95)
        assets[scene] = {"frame_ids": [p.stem for p in frame_paths],
                         "originals": [run.file_info(p) for p in frame_paths],
                         "256": run.file_info(low), "512": run.file_info(high),
                         "layout": "4 columns x 2 rows; same frame sequence and labels; headers scale 22->44; JPEG95",
                         "high_source": "original marked frames, not enlargement of low montage"}
    return assets


def request_bytes(plan, cell):
    case = next(c for c in plan["cases"] if c["qid"] == cell["qid"])
    asset = plan["assets"][case["scene_id"]]
    payload = make_payload(case["question"], asset["frame_ids"], asset[str(cell["size"])]["path"], cell["mode"])
    return common.canonical(payload)


def freeze():
    if (OUT / "plan.json").exists():
        print("Existing frozen plan unchanged.")
        return
    audits = []
    for scene, _ in TARGETS:
        path = OUT / f"offline_{scene}.json"
        audit = run.read_json(path)
        if audit.get("scene_id") != scene or not audit.get("observations"):
            raise ValueError("Complete the offline evidence audit before freezing")
        audits.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    assets = prepare_assets()
    annotations = run.read_json(ROOT / "data/annotation/scanqa_val.json")
    cases = []
    suffix = " Answer the question using a single word or phrase."
    for scene, qid in TARGETS:
        original = next(c for c in annotations if c["scene_id"] == scene and c["qid"] == qid)
        question = original["prompt"].removesuffix(suffix)
        refs = original["ref_captions"]
        ref_counts = {int(re.fullmatch(r"([0-9]+)(?: chairs?)?", ref)[1]) for ref in refs}
        if len(ref_counts) != 1:
            raise ValueError("Reference counts disagree")
        cases.append({"scene_id": scene, "qid": qid, "question": question,
                      "references": refs, "reference_count": ref_counts.pop()})
    plan = {"experiment": "count_diagnostic12", "frozen_at": common.now(), "client_date": "2026-10-19",
            "endpoint": common.ENDPOINT, "model": common.MODEL, "generation": GENERATION,
            "conditions": CONDITIONS, "max_api_attempts": 12, "historical_reuse": False,
            "selection": "Three previously failed development questions, not a held-out evaluation. No BEV; same eight frames in all four conditions.",
            "protocol": "Offline visual audits completed before freezing and never sent to API. Two factors: source-generated 256/512-cell montages and direct/evidence response protocol. Enumeration changes prompt and output length; its effect is not attributed solely to Python deduplication. All 12 cells are fresh in one batch, no retries.",
            "scoring": "Direct accepts only whole nonnegative integers or 0-20 number words. Evidence resolved_total is available only with clear nonconflicting included IDs, unambiguous scope and complete model-claimed coverage. Report confirmed_count separately when unresolved; do not present it as final count. Reference scoring happens only after API responses.",
            "pricing": {"currency": "CNY", "input_per_million": 1, "output_per_million": 10,
                        "source": "https://help.aliyun.com/zh/model-studio/model-pricing", "checked_date": "2026-10-19",
                        "assumption": "Beijing qwen3-vl-plus input<=32K; uncached list-price estimate, not actual bill; free quotas/discounts unknown."},
            "offline_audits": audits, "assets": assets, "cases": cases, "cells": []}
    for case in cases:
        for condition, settings in CONDITIONS.items():
            cell = {"cell_id": f'Q{case["qid"]}_{condition}', "qid": case["qid"], "scene_id": case["scene_id"],
                    "condition": condition, **settings}
            data = request_bytes(plan, cell)
            if len(data) > 18 * 1024 * 1024:
                raise ValueError("Request too large")
            cell.update(payload_sha256=hashlib.sha256(data).hexdigest(), request_bytes=len(data))
            plan["cells"].append(cell)
    random.Random(20261019).shuffle(plan["cells"])
    common.atomic_json(OUT / "plan.json", plan)
    print(json.dumps({"frozen": True, "questions": 3, "conditions": 4, "max_calls": 12,
                      "order": [c["cell_id"] for c in plan["cells"]]}))


def validate(plan):
    if plan["endpoint"] != common.ENDPOINT or plan["generation"] != GENERATION or plan["model"] != common.MODEL:
        raise ValueError("Frozen endpoint/model/generation changed")
    expected = {f"Q{qid}_{c}" for _, qid in TARGETS for c in CONDITIONS}
    if len(plan["cells"]) != 12 or {c["cell_id"] for c in plan["cells"]} != expected:
        raise ValueError("Frozen 3x4 design changed")
    for audit in plan.get("offline_audits", []):
        if hashlib.sha256(Path(audit["path"]).read_bytes()).hexdigest() != audit["sha256"]:
            raise ValueError("Frozen offline audit changed")
    for asset in plan["assets"].values():
        for info in [asset["256"], asset["512"], *asset["originals"]]:
            if hashlib.sha256(Path(info["path"]).read_bytes()).hexdigest() != info["sha256"]:
                raise ValueError("Frozen image changed")
    bodies = {}
    for cell in plan["cells"]:
        body = request_bytes(plan, cell)
        if hashlib.sha256(body).hexdigest() != cell["payload_sha256"]:
            raise ValueError("Frozen request changed")
        bodies[cell["cell_id"]] = body
    return bodies


def new_ledger(plan):
    return {"plan_sha256": common.digest(plan), "created_at": common.now(),
            "records": {c["cell_id"]: dict(c, status="pending", api_attempted=False) for c in plan["cells"]}}


def send_cell(ledger, cell_id, serialized, key, save, post=requests.post, max_calls=12):
    record = ledger["records"][cell_id]
    if record["status"] != "pending":
        return record
    if sum(bool(r["api_attempted"]) for r in ledger["records"].values()) >= max_calls:
        raise RuntimeError("12-attempt budget exhausted")
    record.update(status="attempt_started", api_attempted=True, started_at=common.now())
    save(ledger)
    started = time.monotonic()
    try:
        response = post(common.ENDPOINT, headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                        data=serialized, timeout=(15, 60), allow_redirects=False)
        record.update(http_status=response.status_code,
                      request_id=response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id"))
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200:
            record["status"] = "http_error"
            error = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(error, dict):
                record["api_error"] = {name: str(error[name]).replace(key, "[REDACTED]")[:600]
                                       for name in ("code", "type", "message") if error.get(name) is not None}
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            pred, usage, response_id, finish = run.parse_response("qwen", body)
            record.update(status="ok" if isinstance(pred, str) and pred.strip() and finish == "stop" else "invalid_or_truncated_response",
                          raw_answer=pred, usage=usage, response_id=response_id, returned_model=body.get("model"), finish_reason=finish)
    except requests.RequestException as error:
        record.update(status="transport_error", exception_class=type(error).__name__)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        record.update(status="response_parse_error", exception_class=type(error).__name__)
    finally:
        record.update(finished_at=common.now(), elapsed_seconds=round(time.monotonic() - started, 3))
        save(ledger)
    return record


def execute(env_file):
    plan = run.read_json(OUT / "plan.json")
    bodies = validate(plan)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != common.MODEL or config.get("VLM_API_URL") != common.ENDPOINT:
        raise ValueError("Local configuration does not match frozen Beijing model")
    key = config.get("VLM_API_KEY") or config.get("DASHSCOPE_API_KEY")
    if not key or key.startswith(("YOUR_", "<")):
        raise ValueError("Missing local key")
    ledger_path = OUT / "ledger.json"
    with (OUT / ".experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = run.read_json(ledger_path) if ledger_path.exists() else new_ledger(plan)
        if ledger["plan_sha256"] != common.digest(plan):
            raise ValueError("Frozen plan differs from ledger")
        save = lambda value: common.atomic_json(ledger_path, value)
        save(ledger)
        for cell in plan["cells"]:
            result = send_cell(ledger, cell["cell_id"], bodies[cell["cell_id"]], key, save, max_calls=12)
            print(json.dumps({k: result.get(k) for k in ("cell_id", "status", "elapsed_seconds", "usage", "finish_reason")}), flush=True)


def summarize():
    plan, ledger = run.read_json(OUT / "plan.json"), run.read_json(OUT / "ledger.json")
    validate(plan)
    if ledger["plan_sha256"] != common.digest(plan):
        raise ValueError("Frozen plan differs from ledger")
    rows = []
    for case in plan["cases"]:
        frame_ids = plan["assets"][case["scene_id"]]["frame_ids"]
        for condition in CONDITIONS:
            record = copy.deepcopy(ledger["records"][f'Q{case["qid"]}_{condition}'])
            row = dict(record, question=case["question"], reference_count=case["reference_count"],
                       prediction=None, confirmed_count=None, exact_match=None, absolute_error=None,
                       analysis_status="api_failure", unresolved=None)
            if record["status"] == "ok":
                if record["mode"] == "direct":
                    row["prediction"] = parse_direct(record["raw_answer"])
                    row["analysis_status"] = "resolved" if row["prediction"] is not None else "abstained_or_invalid_count"
                    row["unresolved"] = row["prediction"] is None
                else:
                    try:
                        aggregation = aggregate_evidence(record["raw_answer"], frame_ids)
                        row.update(aggregation=aggregation, prediction=aggregation["resolved_total"],
                                   confirmed_count=aggregation["confirmed_count"], unresolved=bool(aggregation["unresolved_items"]),
                                   analysis_status="unresolved" if aggregation["unresolved_items"] else "resolved")
                        row["confirmed_count_match"] = int(row["confirmed_count"] == case["reference_count"])
                        row["confirmed_count_absolute_error"] = abs(row["confirmed_count"] - case["reference_count"])
                        common.atomic_json(OUT / "aggregations" / f'{row["cell_id"]}.json', aggregation)
                    except (ValueError, TypeError, KeyError, IndexError) as error:
                        row.update(analysis_status="invalid_evidence_schema", schema_error=str(error)[:250], unresolved=True)
                    # Uniform supplemental analysis for all six evidence outputs. Strict scores above remain unchanged.
                    row["supplemental"] = supplemental_frame_labels(record["raw_answer"], frame_ids)
                    sup = row["supplemental"].get("aggregation")
                    if sup:
                        sup_prediction = sup["resolved_total"]
                        row["supplemental"].update(prediction=sup_prediction,
                            exact_match=int(sup_prediction == case["reference_count"]) if sup_prediction is not None else None,
                            absolute_error=abs(sup_prediction - case["reference_count"]) if sup_prediction is not None else None)
                    common.atomic_json(OUT / "aggregations" / f'{row["cell_id"]}_supplemental.json', row["supplemental"])
                if row["prediction"] is not None:
                    row.update(exact_match=int(row["prediction"] == case["reference_count"]),
                               absolute_error=abs(row["prediction"] - case["reference_count"]))
            usage = record.get("usage") or {}
            details = usage.get("prompt_tokens_details") or {}
            row.update(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                       total_tokens=usage.get("total_tokens"), image_tokens=details.get("image_tokens"),
                       text_tokens=details.get("text_tokens"), cached_tokens=details.get("cached_tokens"))
            row["estimated_cny"] = ((row["input_tokens"] + 10 * row["output_tokens"]) / 1e6
                                    if row["input_tokens"] is not None and row["output_tokens"] is not None else None)
            rows.append(row)
    summary = {}
    for condition in CONDITIONS:
        subset = [r for r in rows if r["condition"] == condition]
        resolved = [r for r in subset if r["prediction"] is not None]
        summary[condition] = {"label": CONDITIONS[condition]["label"], "n": len(subset),
                              "api_ok": sum(r["status"] == "ok" for r in subset), "resolved": len(resolved),
                              "correct": sum(r["exact_match"] == 1 for r in subset),
                              "correct_over_all": sum(r["exact_match"] == 1 for r in subset) / len(subset),
                              "unresolved_or_invalid": sum(r["unresolved"] is True for r in subset),
                              "mae_resolved_only": sum(r["absolute_error"] for r in resolved) / len(resolved) if resolved else None,
                              "estimated_cny": sum(r["estimated_cny"] or 0 for r in subset),
                              "input_tokens": sum(r["input_tokens"] or 0 for r in subset),
                              "output_tokens": sum(r["output_tokens"] or 0 for r in subset),
                              "image_tokens": sum(r["image_tokens"] or 0 for r in subset)}
    audits = [run.read_json(a["path"]) for a in plan["offline_audits"]]
    supplemental_summary = {}
    for condition in ("C2", "C4"):
        subset = [r for r in rows if r["condition"] == condition]
        supplements = [r.get("supplemental", {}) for r in subset]
        resolved = [s for s in supplements if s.get("prediction") is not None]
        supplemental_summary[condition] = {"n": len(subset), "parsed": sum("aggregation" in s for s in supplements),
            "format_normalized": sum(bool(s.get("changes")) for s in supplements),
            "resolved": len(resolved), "correct": sum(s.get("exact_match") == 1 for s in supplements),
            "unresolved_or_invalid": len(subset) - len(resolved),
            "mae_resolved_only": sum(s["absolute_error"] for s in resolved) / len(resolved) if resolved else None}
    result = {"generated_at": common.now(), "plan_sha256": common.digest(plan), "model": plan["model"],
              "generation": plan["generation"], "pricing": plan["pricing"], "protocol": plan["protocol"],
              "scoring": plan["scoring"], "selection": plan["selection"], "conditions": CONDITIONS,
              "rows": rows, "summary": summary, "offline_audits": audits,
              "supplemental_summary": supplemental_summary,
              "protocol_deviation": run.read_json(OUT / "protocol_deviation.json") if (OUT / "protocol_deviation.json").exists() else None,
              "api_attempts": sum(r["api_attempted"] for r in rows),
              "total_estimated_cny": sum(r["estimated_cny"] or 0 for r in rows),
              "missing_usage": sum(r["estimated_cny"] is None for r in rows)}
    common.atomic_json(OUT / "comparison.json", result)
    print(json.dumps({"summary": summary, "api_attempts": result["api_attempts"],
                      "total_estimated_cny": result["total_estimated_cny"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "freeze", "run", "summarize"])
    parser.add_argument("--env-file", default=str(ROOT / ".env.mainland"))
    args = parser.parse_args()
    {"prepare": lambda: common.atomic_json(OUT / "assets_preview.json", prepare_assets()),
     "freeze": freeze, "run": lambda: execute(args.env_file), "summarize": summarize}[args.command]()
