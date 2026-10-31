#!/usr/bin/env python3
"""Frozen object-level pilot: 12 isolated checks + 3 unprimed inventories."""
import argparse
import copy
import fcntl
import hashlib
import json
from pathlib import Path
import re

import run
import paired_experiment as common
from count_diagnostic import send_cell

ROOT = run.ROOT
OUT = ROOT / "results/object_verify15"
GENERATION = {"max_tokens": 4096, "temperature": 0, "enable_thinking": False}
QUESTIONS = {
    "scene0353_00": "How many chairs are in the room?",
    "scene0251_00": "How many chairs surround the table?",
    "scene0011_00": "How many brown chairs are on the left of the brown table?",
}
# Strata describe sampling intent, NOT ground-truth labels. Not sent to the model.
TARGETS = [
    ("V01", "scene0353_00", "2081", "2", "clear_candidate"),
    ("V02", "scene0353_00", "2554", "59", "clear_candidate"),
    ("V03", "scene0251_00", "880", "3", "clear_candidate"),
    ("V04", "scene0251_00", "1076", "4", "clear_candidate"),
    ("V05", "scene0353_00", "2932", "8", "suspected_wrong_binding"),
    ("V06", "scene0353_00", "2081", "26", "extra_visible_id_probe"),
    ("V07", "scene0353_00", "2932", "27", "occlusion_and_candidate_table_omission"),
    ("V08", "scene0353_00", "2932", "7", "cropped_uncertain"),
    ("V09", "scene0011_00", "1356", "9", "suspected_wrong_frame"),
    ("V10", "scene0353_00", "2932", "26", "suspected_wrong_frame"),
    ("V11", "scene0251_00", "1516", "27", "nonchair_control"),
    ("V12", "scene0011_00", "1657", "23", "suspected_projection_binding"),
]
INVENTORIES = [("I01", "scene0353_00", "2932"), ("I02", "scene0251_00", "880"),
               ("I03", "scene0011_00", "2033")]
BASE = """Inspect the supplied full original marked frame. Red numbers are projected object identifiers, not counts. A readable number near or on an object does NOT by itself prove that the number belongs to that object: projection, clutter and occlusion can make association ambiguous. Use the entire image, object boundaries, shape and spatial context. Do not assume any candidate's class. Describe only short visible evidence, not a reasoning transcript. The question below defines the target class and scope; do NOT answer it with a count. No previous answers or reference counts are supplied.
Question: {question}
Class vocabulary: chair = visually supported chair; not_chair = visually supported other class; uncertain = insufficient visible support. A sofa is not a chair. Scope must independently address the question's color, anchor table and direction, where applicable. Do not silently choose a table or viewpoint if alternatives could change membership.
Uncertainties must use one of: concrete_count_relevant (specific visible candidate/association/occlusion/anchor/direction issue that could change membership), irrelevant_to_scope (uncertainty demonstrably outside the requested scope), unsupported_offscreen (generic possibility of unseen objects, without a concrete visual indication). Briefly specify the evidence. Do not invent offscreen candidates. [] means no uncertainty. These single frames do not establish full-scene completeness.
Return only JSON; no Markdown or final count.
"""
VERIFY = """Target ID: {target_id}. Independently check these stages in order: (1) is this exact ID readable in this frame? (2) can it be reliably associated with one physical object? (3) what class does that object's visible structure support? (4) does it satisfy the question's scope?
Use exactly this schema:
{{"id_visibility":"visible|absent|unclear","association":"clear|ambiguous|unestablished","category_label":"free object class or unknown","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","evidence":{{"id":"brief visible evidence","association":"brief visible evidence beyond number proximity","category":"brief visual evidence","scope":"brief scope evidence"}},"uncertainties":[{{"kind":"one allowed kind","detail":"specific short issue"}}]}}
If the ID is absent, use association=unestablished, category=uncertain, category_label=unknown, scope=uncertain. If ID/object association cannot be established, preserve ambiguity instead of assigning a confident ID-specific class from a nearby object. scope=yes requires a clear readable association and category=chair.
"""
INVENTORY = """Scan the ENTIRE frame for all visible plausible chair candidates, including partial, occluded and excluded candidates. No target ID or prior candidate list is provided. Give one record per physical object in this frame. Inspect image edges and occluded seating; do not invent unseen objects or merge different objects merely because IDs seem similar. If an ID is unreadable, use null. If a readable ID cannot be reliably bound to a candidate, use null and describe the ambiguity. Include uncertain candidates with uncertainty instead of omitting them. Provide no count or coverage guarantee.
Use exactly this schema:
{"candidates":[{"object_id":"digits or null","association":"clear|ambiguous|unestablished","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","location":"brief position/appearance to identify this physical candidate","evidence":"brief visible structural and scope evidence","uncertainties":[{"kind":"one allowed kind","detail":"specific short issue"}]}]}
"""
RULES = {
    "blind_input": "Only the full original single frame, target ID (verification only), original question, and generic rubric. No previous classification/explanation, reference count, stratum, or other observations.",
    "independent_inventory": "Three separate fresh API requests with no target ID or previous candidate list. Compare to frozen previous C2/C4 observation tables after inference.",
    "reference": "Two fresh-context assistant visual reviews, blind to previous answers and API outputs; not human ground truth. Agreeing stage labels form provisional consensus; disagreements remain unadjudicated. No resolved-only accuracy presented as overall accuracy.",
    "binding_verdict": "rejected if ID absent, or visible+clear association+not_chair. retained only if visible+clear+chair. Otherwise unresolved. Unreadable/ambiguous is NOT a confirmed rejection.",
    "count_eligibility": "Rejected bindings are excluded; retained chairs with scope=no are excluded. Otherwise only retained+scope=yes and no concrete_count_relevant issue are eligible. Other observations remain pending. Irrelevant-to-scope and unsupported-offscreen uncertainty alone do not block an eligible observation.",
    "scope_limit": "This is an observation-level gate, not a whole-question refusal rule or complete-scene coverage proof. Concrete scope ambiguity remains pending. No new scene count, no original-count EM, and no reinterpretation as visible-only ground truth.",
    "omission": "Missing ID/frame row is a candidate-table gap, not automatically a new true chair. Distinguish narrative mentions and known IDs in other frames. Validate chair and ID association separately against provisional blind inventory; null/ambiguous IDs require manual matching and are not auto-counted as discoveries.",
    "parser": "Complete JSON object or one complete JSON code fence accepted; numeric IDs may be nonnegative integer or digit string, normalized to digits. No semantic correction, no frame-label fields needed, no retries for schema failures.",
    "selection": "Purposefully selected development examples, including one extra ID26/frame2081 probe and one nonchair control. No population accuracy or generalization claim.",
    "metrics": "Report all 12 API/schema outcomes and all 12 binding decisions. Per-stage provisional reference exists only when both blind reviewers agree; otherwise mark disagreement, never adjudicate using API output. Binding reference is shared reviewer verdict or disagreement. Report a full reference/API decision cross-tab, including unresolved and disagreement. Clear-candidate V01-V04 retention is a prespecified four-item diagnostic, not dataset recall. Historic error rejection is restricted to exact previous ID/frame chair claims with consensus-rejected binding; unresolved does not count as rejected. Extra probe V06 and control V11 are separate. Inventory missing-row comparisons use each old C2/C4 table separately; no inferred unseen recall denominator.",
    "budget": "15 reserved HTTP attempts maximum, one per cell; failures and interrupted attempts consume the cap. No automatic retries or reused responses.",
}


def image_path(scene, frame):
    return ROOT / "data/images_2D/val/2D_image_mark_val_64imgs" / scene / (frame + ".jpg")


def payload_for(cell):
    text = BASE.format(question=QUESTIONS[cell["scene_id"]])
    text += VERIFY.format(target_id=cell["target_id"]) if cell["kind"] == "verify" else INVENTORY
    return {"model": common.MODEL, **GENERATION, "messages": [{"role": "user", "content": [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + run.image_base64(cell["image"]["path"])}}
    ]}]}


def freeze():
    path = OUT / "plan.json"
    if path.exists():
        validate(run.read_json(path))
        print("Frozen plan exists; validated without changes.")
        return
    cells = []
    # Inventory is run first to make its isolation and absence of target priming explicit.
    for cid, scene, frame in INVENTORIES:
        cells.append(dict(cell_id=cid, kind="inventory", scene_id=scene, frame_id=frame))
    for cid, scene, frame, oid, stratum in TARGETS:
        cells.append(dict(cell_id=cid, kind="verify", scene_id=scene, frame_id=frame,
                          target_id=oid, sampling_stratum=stratum))
    for c in cells:
        c["image"] = run.file_info(image_path(c["scene_id"], c["frame_id"]))
        body = common.canonical(payload_for(c))
        c["payload_sha256"] = hashlib.sha256(body).hexdigest()
        c["request_file"] = str(OUT / "requests" / (c["cell_id"] + ".json"))
        common.atomic_json(c["request_file"], payload_for(c))
    previous = run.read_json(ROOT / "results/count_diagnostic12/comparison.json")
    # Kept in local analysis only. Never fed into payload_for or blind reviewers.
    baseline = []
    for row in previous["rows"]:
        if row["condition"] not in {"C2", "C4"}:
            continue
        aggregation = row.get("supplemental", {}).get("aggregation")
        if not aggregation:
            raise ValueError("Missing previous normalized evidence for omission comparison")
        baseline.append({"cell_id": row["cell_id"], "scene_id": row["scene_id"],
                         "observations": aggregation["normalized_observations"], "raw_answer": row["raw_answer"]})
    common.atomic_json(OUT / "baseline_private.json", baseline)
    plan = {"experiment": "object_verify15", "frozen_at": common.now(), "max_attempts": 15,
            "endpoint": common.ENDPOINT, "model": common.MODEL, "generation": GENERATION,
            "rules": RULES, "questions": QUESTIONS, "cells": cells,
            "baseline_sha256": common.digest(baseline),
            "reference_sha256": common.digest(run.read_json(OUT / "reference_frozen.json")),
            "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "transport_sha256": hashlib.sha256((ROOT / "count_diagnostic.py").read_bytes()).hexdigest(),
            "pricing": {"checked_date": "2026-10-20", "source": "https://help.aliyun.com/zh/model-studio/qwen3-vl-plus",
                        "input_cny_per_million": 1, "output_cny_per_million": 10,
                        "tier": "Beijing input<=32K", "billing_note": "Uncached public list-price estimate, not actual billed cost; free quota/discounts unknown."}}
    common.atomic_json(path, plan)
    common.atomic_json(OUT / "blind_packet.json", {
        "questions": QUESTIONS, "human_confirmed": False,
        "observations": [{k: c[k] for k in ("cell_id", "scene_id", "frame_id", "target_id", "image")} for c in cells if c["kind"] == "verify"],
        "inventories": [{k: c[k] for k in ("cell_id", "scene_id", "frame_id", "image")} for c in cells if c["kind"] == "inventory"]})
    validate(plan)
    print(json.dumps({"frozen_cells": len(cells), "max_attempts": plan["max_attempts"], "plan_sha256": common.digest(plan)}))


def validate(plan):
    if (plan["endpoint"], plan["model"], plan["generation"], plan["rules"]) != (common.ENDPOINT, common.MODEL, GENERATION, RULES):
        raise ValueError("Frozen protocol differs from current implementation")
    if plan["max_attempts"] != 15 or len(plan["cells"]) != 15 or len({c["cell_id"] for c in plan["cells"]}) != 15:
        raise ValueError("Invalid experiment budget or duplicated cells")
    expected = [(c, "inventory", s, f, None) for c, s, f in INVENTORIES] + [(c, "verify", s, f, oid) for c, s, f, oid, _ in TARGETS]
    actual = [(c["cell_id"], c["kind"], c["scene_id"], c["frame_id"], c.get("target_id")) for c in plan["cells"]]
    if actual != expected or plan["questions"] != QUESTIONS:
        raise ValueError("Cell design or questions changed")
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != plan["code_sha256"]:
        raise ValueError("Implementation changed after protocol freeze")
    if hashlib.sha256((ROOT / "count_diagnostic.py").read_bytes()).hexdigest() != plan["transport_sha256"]:
        raise ValueError("Transport changed after protocol freeze")
    if common.digest(run.read_json(OUT / "baseline_private.json")) != plan["baseline_sha256"]:
        raise ValueError("Old candidate tables changed")
    if common.digest(run.read_json(OUT / "reference_frozen.json")) != plan["reference_sha256"]:
        raise ValueError("Blind reference changed")
    bodies = {}
    for c in plan["cells"]:
        if run.file_info(c["image"]["path"])["sha256"] != c["image"]["sha256"]:
            raise ValueError("Source image changed")
        body = common.canonical(payload_for(c))
        if hashlib.sha256(body).hexdigest() != c["payload_sha256"] or common.canonical(run.read_json(c["request_file"])) != body:
            raise ValueError("Request changed")
        if len(body) > 18 * 1024 * 1024:
            raise ValueError("Request too large")
        bodies[c["cell_id"]] = body
    return bodies


def execute(env_file):
    plan = run.read_json(OUT / "plan.json")
    bodies = validate(plan)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != common.MODEL or config.get("VLM_API_URL") != common.ENDPOINT:
        raise ValueError("Local configuration differs from frozen Beijing endpoint/model")
    key = config.get("VLM_API_KEY") or config.get("DASHSCOPE_API_KEY")
    if not key:
        raise ValueError("Missing local key")
    with (OUT / ".experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger_path = OUT / "ledger.json"
        ledger = run.read_json(ledger_path) if ledger_path.exists() else {
            "plan_sha256": common.digest(plan), "created_at": common.now(),
            "records": {c["cell_id"]: {"cell_id": c["cell_id"], "status": "pending", "api_attempted": False} for c in plan["cells"]}}
        if ledger["plan_sha256"] != common.digest(plan):
            raise ValueError("Ledger plan mismatch")
        expected_ids = {c["cell_id"] for c in plan["cells"]}
        if set(ledger["records"]) != expected_ids:
            raise ValueError("Ledger cell mismatch")
        valid_statuses = {"pending", "attempt_started", "ok", "http_error", "invalid_json_response", "invalid_or_truncated_response", "transport_error", "response_parse_error"}
        for cid, record in ledger["records"].items():
            if record.get("cell_id") != cid or record.get("status") not in valid_statuses or type(record.get("api_attempted")) is not bool or record["api_attempted"] != (record["status"] != "pending"):
                raise ValueError("Invalid ledger attempt state")
        save = lambda value: common.atomic_json(ledger_path, value)
        save(ledger)
        for c in plan["cells"]:
            r = send_cell(ledger, c["cell_id"], bodies[c["cell_id"]], key, save, max_calls=plan["max_attempts"])
            print(json.dumps({k: r.get(k) for k in ("cell_id", "status", "elapsed_seconds", "usage", "finish_reason")}), flush=True)


def parse_json(text):
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    body = json.loads(fenced[1].strip() if fenced else text)
    if not isinstance(body, dict):
        raise ValueError("Expected object")
    return body


def validate_uncertainties(items):
    if not isinstance(items, list):
        raise ValueError("Uncertainties must be an array")
    for u in items:
        if not isinstance(u, dict) or set(u) != {"kind", "detail"} or u["kind"] not in {
            "concrete_count_relevant", "irrelevant_to_scope", "unsupported_offscreen"} or not isinstance(u["detail"], str) or not u["detail"].strip():
            raise ValueError("Invalid typed uncertainty")


def check_common(body):
    if body["association"] not in {"clear", "ambiguous", "unestablished"} or body["category"] not in {"chair", "not_chair", "uncertain"} or body["scope"] not in {"yes", "no", "uncertain"}:
        raise ValueError("Invalid categorical value")
    validate_uncertainties(body["uncertainties"])


def parse_verification(text):
    b = parse_json(text)
    if set(b) != {"id_visibility", "association", "category_label", "category", "scope", "evidence", "uncertainties"}:
        raise ValueError("Invalid verification keys")
    check_common(b)
    if b["id_visibility"] not in {"visible", "absent", "unclear"} or not isinstance(b["category_label"], str) or not b["category_label"].strip():
        raise ValueError("Invalid ID visibility or category label")
    if not isinstance(b["evidence"], dict) or set(b["evidence"]) != {"id", "association", "category", "scope"} or any(not isinstance(v, str) or not v.strip() for v in b["evidence"].values()):
        raise ValueError("Missing stage evidence")
    if b["id_visibility"] == "absent" and (b["association"], b["category"], b["scope"], b["category_label"]) != ("unestablished", "uncertain", "uncertain", "unknown"):
        raise ValueError("Inconsistent absent-ID fields")
    if b["scope"] == "yes" and (b["id_visibility"], b["association"], b["category"]) != ("visible", "clear", "chair"):
        raise ValueError("Unsupported affirmative scope")
    return b


def canonical_id(value):
    if value is None:
        return None
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return str(int(value))
    raise ValueError("Invalid object ID")


def parse_inventory(text):
    b = parse_json(text)
    if set(b) != {"candidates"} or not isinstance(b["candidates"], list) or len(b["candidates"]) > 30:
        raise ValueError("Invalid inventory")
    for c in b["candidates"]:
        if not isinstance(c, dict) or set(c) != {"object_id", "association", "category", "scope", "location", "evidence", "uncertainties"}:
            raise ValueError("Invalid candidate fields")
        check_common(c)
        c["object_id"] = canonical_id(c["object_id"])
        if any(not isinstance(c[k], str) or not c[k].strip() for k in ("location", "evidence")):
            raise ValueError("Missing candidate visual evidence")
        if c["object_id"] is not None and c["association"] != "clear":
            raise ValueError("Ambiguous inventory binding must use null ID")
        if c["scope"] == "yes" and c["category"] != "chair":
            raise ValueError("Unsupported inventory membership")
    return b


def binding_verdict(b):
    if b["id_visibility"] == "absent":
        return "rejected"
    if b["id_visibility"] != "visible" or b["association"] != "clear":
        return "unresolved"
    return {"chair": "retained", "not_chair": "rejected", "uncertain": "unresolved"}[b["category"]]


def eligibility(b):
    verdict = binding_verdict(b)
    if verdict == "rejected" or (verdict == "retained" and b["scope"] == "no"):
        return "excluded"
    specific = any(u["kind"] == "concrete_count_relevant" for u in b["uncertainties"])
    return "eligible_observation" if verdict == "retained" and b["scope"] == "yes" and not specific else "pending"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["freeze", "validate", "run"])
    parser.add_argument("--env-file", default=str(ROOT / ".env.mainland"))
    args = parser.parse_args()
    if args.command == "freeze":
        freeze()
    elif args.command == "validate":
        validate(run.read_json(OUT / "plan.json"))
        print("Frozen requests validated; no API calls.")
    else:
        execute(args.env_file)
