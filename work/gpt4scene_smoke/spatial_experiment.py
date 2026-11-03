#!/usr/bin/env python3
"""spatial40: does review help on NON-counting spatial-relation questions?

Arms (same model/endpoint as the counting rounds):
  A  initial short-phrase answer from the montage + 1-2 frames to inspect
  R  plain review: A's answer + montage + full-resolution selected frames
     (the counting round-1 clear-frame review, adapted to phrase answers)
  S  structured spatial review: same inputs as R; must name the anchor, the
     relation and the frames, then answer
R and S are independent forks of A. Transport failures (timeout/connection,
never HTTP errors or bad output) get ONE preregistered retry after 5 s.
Commands: freeze / validate / run.
"""
import argparse
import base64
import copy
import fcntl
import hashlib
import json
from pathlib import Path
import re
import time

import requests

import run
import keyframe_experiment as k
import spatial_assets as assets
import spatial_scoring as scoring

ROOT = run.ROOT
OUT = ROOT / "results" / assets.EXPERIMENT
ARMS = ("A", "R", "S")
VERSION = "spatial40_A_R_S_v1"
PRIOR_PLAN = ROOT / "results/fresh_validation40/plan.json"
GENERATION = {"max_tokens": 256, "temperature": 0, "top_p": 1, "enable_thinking": False}
CALLS = assets.QUESTIONS * len(ARMS)
MAX_ATTEMPTS = CALLS + 40          # one transport retry per cell, at most 40 retries in total
RETRY_DELAY_SECONDS = 5
TIMEOUT = (15, 120)
MAX_ANSWER_WORDS = 12

INITIAL_INSTRUCTION = """You are answering a question about ONE indoor scene.
The image is an eight-frame montage; each panel is labelled with its original frame ID.
Object numbers are auxiliary cues, not answers. Answer as in a QA benchmark: a single
word or short phrase (at most 6 words) naming the object, attribute or place asked for.
Use UNKNOWN only if you cannot answer from these views.
Select exactly ONE or TWO DISTINCT frame IDs from the allowed list whose original-resolution
images would be most useful to check a concrete uncertainty. Select frames even if confident.
Return exactly one JSON object, no prose or markdown:
{"answer":"short phrase, or UNKNOWN","selected_frame_ids":["an allowed frame ID"],"check":"one short concrete issue to inspect"}.
Do not output a chain of thought. The check field is a short inspection target only."""

REVIEW_INSTRUCTION = """Review a previous answer to a question about ONE indoor scene.
The first image is the same eight-frame montage used for the initial answer.
Each additional image is a clearer original of its labelled montage frame, NOT a new viewpoint.
Use all supplied visual evidence. Object numbers are auxiliary cues, not answers.
Check the stated inspection target. The previous answer is a hypothesis: keep it if
supported, change it if the evidence warrants it, and use UNKNOWN if it cannot be
determined. Do not presume that a change helps.
Answer as a single word or short phrase (at most 6 words).
Return exactly one JSON object, no prose or markdown:
{"answer":"short phrase, or UNKNOWN","note":"one short observation supporting the final answer"}.
Do not output a chain of thought."""

STRUCTURED_INSTRUCTION = """Review a previous answer to a spatial question about ONE indoor scene.
The first image is the same eight-frame montage used for the initial answer.
Each additional image is a clearer original of its labelled montage frame, NOT a new viewpoint.
First parse the question: the anchor object it refers to, the spatial relation (next to,
left of, above, between, in front of, ...), and what is asked (an object, attribute or place).
Find the anchor in ALL views where it appears; if several objects could be the anchor, use the
one the question's description fits best. Then check which object or place stands in that
relation to the anchor. Left and right depend on viewpoint: use the viewpoint the question
implies, otherwise a view facing the anchor's front. One clearer frame is not the whole scene.
The previous answer is a hypothesis: keep it if supported, change it if the evidence warrants
it, or use UNKNOWN. Answer as a single word or short phrase (at most 6 words).
Return ONLY compact JSON with these exact fields:
{"answer":"short phrase or UNKNOWN","anchor":"short phrase","relation":"short phrase",
"frames":["frame IDs where anchor and answer are visible"],"changed":false,"note":"short observation"}
changed means your answer differs from the previous answer. Use allowed frame IDs only.
Keep every phrase under 8 words. No chain of thought."""

S_FIELDS = {"answer", "anchor", "relation", "frames", "changed", "note"}


def canonical(obj):
    return k.canonical(obj)


def _json(text):
    if not isinstance(text, str):
        raise ValueError("response_text_required")
    text = text.strip()
    wrapped = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    try:
        obj = json.loads(wrapped[1].strip() if wrapped else text)
    except json.JSONDecodeError as exc:
        raise ValueError("response_must_be_json") from exc
    if not isinstance(obj, dict):
        raise ValueError("json_object_required")
    return obj


def phrase_answer(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("answer_must_be_nonempty_string")
    value = " ".join(value.split())
    if value.casefold() == "unknown":
        return "UNKNOWN"
    if len(value.split()) > MAX_ANSWER_WORDS or len(value) > 120:
        raise ValueError("answer_exceeds_12_words")
    return value


def _frame_ids(value, allowed):
    if not isinstance(value, list):
        return None
    out = []
    for item in value:
        if type(item) is int and item >= 0:
            out.append(str(item))
        elif isinstance(item, str) and re.fullmatch(r"[0-9]+", item.strip()):
            out.append(str(int(item)))
        else:
            return None
    return out if set(out) <= set(allowed) else None


def parse_output(text, arm, allowed, initial_answer=None):
    obj = _json(text)
    if "answer" not in obj:
        raise ValueError("answer_field_required")
    answer = phrase_answer(obj["answer"])
    if arm == "A":
        if set(obj) != {"answer", "selected_frame_ids", "check"}:
            raise ValueError("unexpected_output_fields")
        selected = _frame_ids(obj["selected_frame_ids"], allowed)
        ok = selected is not None and 1 <= len(selected) <= 2 and len(set(selected)) == len(selected)
        check = obj["check"] if isinstance(obj["check"], str) and obj["check"].strip() else None
        if check is None:
            raise ValueError("missing_check")
        return {"answer": answer, "check": check.strip()[:600], "selected_frame_ids": selected if ok else [],
                "selection_status": "ok" if ok else "invalid", "raw_selected_frame_ids": obj["selected_frame_ids"]}
    changed = not scoring.same_answer(answer, initial_answer)
    if arm == "R":
        if set(obj) != {"answer", "note"} or not isinstance(obj["note"], str):
            raise ValueError("unexpected_output_fields")
        return {"answer": answer, "note": obj["note"].strip()[:600], "answer_changed": changed}
    issues = []
    if set(obj) != S_FIELDS:
        issues.append("fields_not_exact")
    for name in ("anchor", "relation", "note"):
        if not isinstance(obj.get(name), str) or not obj[name].strip():
            issues.append(name + ":nonempty_phrase_required")
    frames = _frame_ids(obj.get("frames"), allowed)
    if not frames:
        issues.append("frames:valid_nonempty_list_required")
    if type(obj.get("changed")) is not bool:
        issues.append("changed:boolean_required")
    elif obj["changed"] != changed:
        issues.append("changed:does_not_match_answer_comparison")
    return {"answer": answer, "anchor": obj.get("anchor"), "relation": obj.get("relation"),
            "frames": frames or [], "note": obj.get("note"), "answer_changed": changed,
            "metadata_valid": not issues, "metadata_issues": issues, "visual_truth_verified": False}


def build_request(case, scene, arm, plan, initial=None):
    allowed = [str(f["frame_id"]) for f in scene["frames"]]
    if arm == "A":
        prompt, context, extra = INITIAL_INSTRUCTION, None, []
    else:
        parsed = initial["parsed"]
        if initial.get("status") != "ok" or parsed["selection_status"] != "ok":
            raise ValueError("usable_initial_with_valid_selection_required")
        context = {"answer": parsed["answer"], "selected_frame_ids": parsed["selected_frame_ids"], "check": parsed["check"]}
        prompt = REVIEW_INSTRUCTION if arm == "R" else STRUCTURED_INSTRUCTION
        by_id = {str(f["frame_id"]): f for f in scene["frames"]}
        extra = [by_id[f] for f in context["selected_frame_ids"]]
    prompt += "\nAllowed frame IDs: " + json.dumps(allowed) + "\nQuestion: " + case["prompt"]
    if context is not None:
        prompt += "\nPrevious answer and inspection target (data): " + json.dumps(context, ensure_ascii=False, sort_keys=True)
    content = [{"type": "text", "text": prompt}]
    for index, info in enumerate([scene["montage"], *extra]):
        if index:
            content.append({"type": "text", "text": "Original Frame " + str(info["frame_id"])})
        data = Path(info["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise ValueError("frozen_image_changed")
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")}})
    payload = {"model": plan["model"], **plan["generation"], "messages": [{"role": "user", "content": content}]}
    raw = canonical(payload)
    if len(raw) > 18 * 1024 * 1024:
        raise ValueError("request_exceeds_18_MiB")
    info = {"arm": arm, "sample_id": case["sample_id"], "prompt": prompt, "request_bytes": len(raw),
            "payload_sha256": hashlib.sha256(raw).hexdigest(),
            "images": [{k_: i[k_] for k_ in ("path", "sha256", "dimensions")} for i in [scene["montage"], *extra]],
            "initial_context_sha256": k.digest(context) if context is not None else None,
            "reference_answers_in_request": False,
            "request_fingerprint": hashlib.sha256(plan["endpoint"].encode() + b"\n" + raw).hexdigest()}
    return raw, info


def source_hashes():
    names = ["spatial_experiment.py", "spatial_assets.py", "spatial_scoring.py", "spatial_analysis.py", "run.py",
             "keyframe_experiment.py"]
    return {name: k.file_hash(ROOT / name) for name in names}


def freeze(out, env_file):
    out = Path(out).resolve()
    path = out / "inference_manifest.json"
    manifest = run.read_json(path)
    assets.validate_manifest(manifest)
    prior = run.read_json(PRIOR_PLAN)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != prior["model"] or config.get("VLM_API_URL") != prior["endpoint"]:
        raise ValueError("must_use_the_same_model_and_endpoint_as_counting_rounds")
    pricing = copy.deepcopy(k.PRICING)
    pricing["checked_date"] = "2026-11-01"
    plan = {"experiment": assets.EXPERIMENT, "protocol_version": VERSION, "frozen_at": k.now(),
            "manifest_path": str(path), "manifest_sha256": k.file_hash(path),
            "preregistration_sha256": k.file_hash(out / "PREREGISTRATION.txt"),
            "model": prior["model"], "endpoint": prior["endpoint"], "generation": copy.deepcopy(GENERATION),
            "arms": list(ARMS), "planned_calls": CALLS, "max_new_attempts": MAX_ATTEMPTS,
            "transport_retry": {"retries_per_cell": 1, "delay_seconds": RETRY_DELAY_SECONDS,
                                "applies_to": "requests.RequestException only (timeout/connection); never HTTP status, bad JSON or truncation"},
            "timeout_seconds": list(TIMEOUT), "pricing": pricing,
            "instructions": {"A": INITIAL_INSTRUCTION, "R": REVIEW_INSTRUCTION, "S": STRUCTURED_INSTRUCTION},
            "scoring_version": scoring.SCORING_VERSION,
            "reference_source_path": str(ROOT / "data/annotation/scanqa_val.json"),
            "reference_source_sha256": k.file_hash(ROOT / "data/annotation/scanqa_val.json"),
            "review_order": "Odd case: A,R,S. Even case: A,S,R. R and S are independent forks of A.",
            "source_sha256": source_hashes()}
    plan_path = out / "plan.json"
    if plan_path.exists():
        old = run.read_json(plan_path)
        if {p: v for p, v in old.items() if p != "frozen_at"} != {p: v for p, v in plan.items() if p != "frozen_at"}:
            raise ValueError("frozen_plan_would_change")
        return old
    k.atomic_json(plan_path, plan)
    return plan


def preflight(plan, manifest, out):
    assets.validate_manifest(manifest)
    if k.file_hash(plan["manifest_path"]) != plan["manifest_sha256"]:
        raise ValueError("manifest_changed")
    if k.file_hash(Path(out) / "PREREGISTRATION.txt") != plan["preregistration_sha256"]:
        raise ValueError("preregistration_changed_after_freeze")
    if source_hashes() != plan["source_sha256"]:
        raise ValueError("frozen_source_code_changed")
    checks = []
    for case in manifest["cases"]:
        scene = manifest["scenes"][case["scene_id"]]
        ids = [str(f["frame_id"]) for f in scene["frames"]]
        initial = {"status": "ok", "parsed": parse_output(json.dumps({"answer": "UNKNOWN", "selected_frame_ids": ids[:2], "check": "SYNTHETIC_PREFLIGHT"}), "A", ids)}
        r, ri = build_request(case, scene, "R", plan, initial)
        s, si = build_request(case, scene, "S", plan, initial)
        rp, sp = json.loads(r), json.loads(s)
        assert rp["messages"][0]["content"][1:] == sp["messages"][0]["content"][1:]
        assert ri["images"] == si["images"] and ri["initial_context_sha256"] == si["initial_context_sha256"]
        checks.append({"case_id": case["case_id"], "same_context_and_images": True})
    result = {"status": "offline_preflight_passed", "api_calls": 0, "reference_answers_read": False, "checks": checks}
    k.atomic_json(Path(out) / "preflight.json", result)
    return result


def new_ledger(plan, manifest):
    return {"experiment": assets.EXPERIMENT, "plan_sha256": k.digest(plan), "created_at": k.now(),
            "records": {f'{c["case_id"]}_{a}': {"cell_id": f'{c["case_id"]}_{a}', "case_id": c["case_id"],
                        "sample_id": c["sample_id"], "arm": a, "status": "pending", "api_called": False,
                        "attempts": [], "answer": None, "usage": None, "elapsed_seconds": None}
                        for c in manifest["cases"] for a in ARMS}}


def _attempts_used(ledger):
    return sum(len(r.get("attempts", [])) for r in ledger["records"].values())


def execute_cell(ledger, cell_id, raw, info, key, plan, allowed, initial, save, post=None, sleep=time.sleep):
    record = ledger["records"][cell_id]
    if record["status"] != "pending":
        if record.get("request_fingerprint") and record["request_fingerprint"] != info["request_fingerprint"]:
            raise ValueError("existing_request_changed")
        if record["status"] == "attempt_started":
            record.update(status="transport_error", exception_class="InterruptedBeforeResponsePersisted",
                          billing_status="unknown_possible_charge", finished_at=k.now())
            save(ledger)
        return record
    post = requests.post if post is None else post
    record.update(api_called=True, started_at=k.now(), **info)
    for attempt in range(1 + plan["transport_retry"]["retries_per_cell"]):
        if _attempts_used(ledger) >= plan["max_new_attempts"]:
            if attempt == 0:
                raise ValueError("new_request_budget_exhausted")
            break
        if attempt:
            sleep(plan["transport_retry"]["delay_seconds"])
        record["status"] = "attempt_started"
        record["attempts"].append({"started_at": k.now()})
        save(ledger)
        started = time.monotonic()
        try:
            response = post(plan["endpoint"], headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                            data=raw, timeout=tuple(plan["timeout_seconds"]), allow_redirects=False)
        except requests.RequestException as error:
            record["attempts"][-1].update(outcome="transport_error", exception_class=type(error).__name__,
                                          elapsed_seconds=round(time.monotonic() - started, 3))
            record.update(status="transport_error", exception_class=type(error).__name__,
                          elapsed_seconds=round(sum(a.get("elapsed_seconds", 0) for a in record["attempts"]), 3))
            save(ledger)
            continue
        elapsed = round(time.monotonic() - started, 3)
        record["attempts"][-1].update(outcome="response", http_status=response.status_code, elapsed_seconds=elapsed)
        record.update(http_status=response.status_code, exception_class=None,
                      elapsed_seconds=round(sum(a.get("elapsed_seconds", 0) for a in record["attempts"]), 3),
                      request_id=response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id"))
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            body = k.redact(body, key)
            record.update(api_response=body, usage=body.get("usage"))
        if response.status_code != 200:
            record["status"] = "http_error"
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            try:
                text, usage, response_id, finish = run.parse_response("qwen", body)
                record.update(raw_text=text, usage=usage, response_id=response_id, finish_reason=finish,
                              returned_model=body.get("model"))
                if finish != "stop" or not isinstance(text, str) or not text.strip():
                    record["status"] = "invalid_or_truncated_response"
                else:
                    try:
                        prior = initial["parsed"]["answer"] if initial else None
                        parsed = parse_output(text, record["arm"], allowed, prior)
                        record.update(status="ok", parsed=parsed, answer=parsed["answer"])
                    except (ValueError, TypeError, KeyError, OverflowError) as error:
                        record.update(status="invalid_output", parse_error=str(error)[:250])
            except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
                record.update(status="response_parse_error", exception_class=type(error).__name__)
        break
    record["finished_at"] = k.now()
    save(ledger)
    return record


def execute(out, env_file, max_cells=None, post=None, sleep=time.sleep):
    out = Path(out).resolve()
    plan = run.read_json(out / "plan.json")
    manifest = run.read_json(plan["manifest_path"])
    preflight(plan, manifest, out)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != plan["model"] or config.get("VLM_API_URL") != plan["endpoint"]:
        raise ValueError("config_differs_from_frozen_plan")
    key = config.get("VLM_API_KEY") or config.get("DASHSCOPE_API_KEY")
    if not key or key.startswith(("YOUR_", "<")):
        raise ValueError("missing_api_key")
    with (out / ".experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger_path = out / "ledger.json"
        ledger = run.read_json(ledger_path) if ledger_path.exists() else new_ledger(plan, manifest)
        if ledger["plan_sha256"] != k.digest(plan):
            raise ValueError("frozen_plan_changed")
        save = lambda x: k.atomic_json(ledger_path, x)
        save(ledger)
        posted, auth_blocked = 0, False
        for case in manifest["cases"]:
            scene = manifest["scenes"][case["scene_id"]]
            ids = [str(f["frame_id"]) for f in scene["frames"]]
            order = ("A", "R", "S") if int(case["case_id"][1:]) % 2 else ("A", "S", "R")
            for arm in order:
                if max_cells is not None and posted >= max_cells:
                    print(json.dumps({"status": "bounded_run_stopped", "new_cells": posted}), flush=True)
                    return ledger
                cell_id = case["case_id"] + "_" + arm
                initial = ledger["records"][case["case_id"] + "_A"] if arm != "A" else None
                if auth_blocked:
                    record = k.blocked(ledger, cell_id, "service_access_error_circuit_breaker", save)
                elif initial is not None and initial["status"] != "ok":
                    record = k.blocked(ledger, cell_id, "no_usable_initial", save)
                elif initial is not None and initial["parsed"]["selection_status"] != "ok":
                    record = k.blocked(ledger, cell_id, "invalid_frame_selection", save)
                else:
                    raw, info = build_request(case, scene, arm, plan, initial)
                    pending = ledger["records"][cell_id]["status"] == "pending"
                    record = execute_cell(ledger, cell_id, raw, info, key, plan, ids, initial, save, post, sleep)
                    posted += int(pending)
                    k.atomic_json(out / "requests" / (cell_id + "_info.json"), info)
                    if record.get("http_status") in {401, 403}:
                        auth_blocked = True
                print(json.dumps({n: record.get(n) for n in ("cell_id", "status", "answer", "elapsed_seconds")}
                                 | {"attempts": len(record.get("attempts", []))}, ensure_ascii=False), flush=True)
        ledger["completed_at"] = k.now()
        save(ledger)
        return ledger


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("freeze", "validate", "run"))
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--env-file", type=Path, default=ROOT / ".env.mainland")
    p.add_argument("--max-cells", type=int)
    args = p.parse_args()
    if args.max_cells is not None and not 1 <= args.max_cells <= CALLS:
        p.error(f"--max-cells must be 1..{CALLS}")
    if args.command == "freeze":
        plan = freeze(args.out, args.env_file)
        print(json.dumps({"status": "frozen", "planned_calls": plan["planned_calls"], "max_new_attempts": plan["max_new_attempts"]}))
    elif args.command == "validate":
        plan = run.read_json(args.out / "plan.json")
        result = preflight(plan, run.read_json(plan["manifest_path"]), args.out)
        print(json.dumps({"status": result["status"], "cases": len(result["checks"]), "api_calls": 0}))
    else:
        execute(args.out, args.env_file, args.max_cells)


if __name__ == "__main__":
    main()
