#!/usr/bin/env python3
"""Prospective A/shared, original-C versus global-integration-D pilot.

All inference inputs are answer-free. Metadata/policy checks never replace a
model's final answer with its initial answer. Each cell has one paid opportunity.
"""
import argparse
import copy
import fcntl
import hashlib
import json
from pathlib import Path
import time

import requests

import run
import keyframe_experiment as k
import integration_protocol as protocol
import count_scoring_v2 as scoring

ROOT = run.ROOT
OUT = ROOT / "results/evidence_integration20"
ARMS = ("A", "C", "D")
VERSION = "shared_initial_original_vs_global_review_v1"
OLD = ROOT / "results/keyframe20"


def known_scenes():
    return {"scene0011_00", "scene0251_00", "scene0353_00"} | set(run.read_json(OLD / "inference_manifest.json")["scenes"])


def validate_inputs(manifest):
    k.validate_manifest(manifest)
    if set(manifest["scenes"]) & known_scenes():
        raise ValueError("development_scene_leaked_into_new_evaluation")
    if not known_scenes() <= set(manifest["selection"]["excluded_prior_scenes"]):
        raise ValueError("all_prior_scenes_must_be_explicitly_excluded")


def request_for(case, scene, arm, plan, initial=None):
    if arm not in ARMS:
        raise ValueError("unknown_arm")
    old_arm = "A" if arm == "A" else "C"
    raw, info = k.build_request(case, scene, old_arm, plan, initial)
    if arm == "D":
        payload = json.loads(raw)
        content = payload["messages"][0]["content"]
        if not content[0]["text"].startswith(k.REVIEW_INSTRUCTION):
            raise ValueError("original_review_prefix_changed")
        content[0]["text"] = protocol.INTEGRATION_INSTRUCTION + content[0]["text"][len(k.REVIEW_INSTRUCTION):]
        raw = k.canonical(payload)
        info.update(arm="D", prompt=content[0]["text"], request_bytes=len(raw),
                    payload_sha256=hashlib.sha256(raw).hexdigest(),
                    request_fingerprint=hashlib.sha256(plan["endpoint"].encode() + b"\n" + raw).hexdigest())
    if len(raw) > 18 * 1024 * 1024:
        raise ValueError("request_exceeds_18_MiB")
    return raw, info


def freeze(out, env_file):
    out = Path(out).resolve()
    path = out / "inference_manifest.json"
    manifest = run.read_json(path)
    validate_inputs(manifest)
    config = run.load_config(env_file)
    old_plan = run.read_json(OLD / "plan.json")
    if config.get("VLM_MODEL") != old_plan["model"] or config.get("VLM_API_URL") != old_plan["endpoint"]:
        raise ValueError("must_use_existing_Beijing_model_and_endpoint")
    pricing = copy.deepcopy(k.PRICING)
    pricing["checked_date"] = "2026-10-24"
    plan = {
        "experiment": "evidence_integration20", "protocol_version": VERSION, "frozen_at": k.now(),
        "manifest_path": str(path), "manifest_sha256": k.file_hash(path),
        "model": old_plan["model"], "endpoint": old_plan["endpoint"],
        "generation": copy.deepcopy(k.GENERATION), "max_new_attempts": 60,
        "question_count": 20, "arms": list(ARMS), "pricing": pricing,
        "initial_instruction": k.INITIAL_INSTRUCTION, "original_review_instruction": k.REVIEW_INSTRUCTION,
        "integration_instruction": protocol.INTEGRATION_INSTRUCTION,
        "scoring_version": scoring.SCORING_VERSION,
        "reference_source_path": str(ROOT / "data/annotation/scanqa_val.json"),
        "reference_source_sha256": k.file_hash(ROOT / "data/annotation/scanqa_val.json"),
        "reference_policy": "Numeric agreement with any explicitly parsed public reference count; all20 questions in main denominator, even unscorable refs/failures/UNKNOWN. Numeric conflicts are flagged and reported as separate predeclared strata, never resolved from model outputs. Consistent-reference stratum is supplementary; partially unparseable refs separately flagged.",
        "development": {"cases": 20, "directory": str(OLD), "new_paid_calls": 0,
                        "purpose": "Offline prompt/schema/negative fixtures and request fairness only; no D effect estimate on development cases."},
        "review_order": "Odd: A,C,D. Even: A,D,C. Reviews are independent forks of A.",
        "metadata_policy": "Valid numeric final answers are scored even if D metadata or rule audit fails. Such failures are reported separately. Never fallback, clamp, or cherry-pick initial answers. Invalid/truncated/no-answer responses receive0. No automatic retries.",
        "protocol": "A uses the original8-frame montage and selects1-2frames. C and D get the identical A JSON context, same montage, same selected original JPEGs, same generation and256 output cap. Only review instruction/output format changes. No BEV, new views, trigger or human labels.",
        "limitations": ["20-question exploratory test, 10 scenes with correlated questions.",
                        "Treatment includes evidence-integration instruction and structured short output together; no isolated claim about one clause or output length.",
                        "Frame references and deletion reasons are model claims, not verified visual truth.",
                        "Mutable model alias and service nondeterminism remain even at temperature0."],
    }
    plan_path = out / "plan.json"
    if plan_path.exists():
        old = run.read_json(plan_path)
        if {p: v for p, v in old.items() if p != "frozen_at"} != {p: v for p, v in plan.items() if p != "frozen_at"}:
            raise ValueError("frozen_plan_would_change")
        return old
    k.atomic_json(plan_path, plan)
    return plan


def parse_answer(text, arm, allowed, initial):
    if arm == "D":
        return protocol.parse_review(text, initial["parsed"]["answer"], allowed)
    return k.parse_output(text, "A" if arm == "A" else "C", allowed)


def preflight(plan, manifest, out):
    validate_inputs(manifest)
    if k.file_hash(plan["manifest_path"]) != plan["manifest_sha256"]:
        raise ValueError("manifest_changed")
    checks = {
        "protocol_version": VERSION, "generation": k.GENERATION,
        "initial_instruction": k.INITIAL_INSTRUCTION, "original_review_instruction": k.REVIEW_INSTRUCTION,
        "integration_instruction": protocol.INTEGRATION_INSTRUCTION,
        "scoring_version": scoring.SCORING_VERSION, "max_new_attempts": 60,
    }
    if any(plan.get(key) != value for key, value in checks.items()):
        raise ValueError("frozen_protocol_implementation_changed")
    records = []
    for case in manifest["cases"]:
        scene = manifest["scenes"][case["scene_id"]]
        ids = [str(f["frame_id"]) for f in scene["frames"]]
        initial = {"status": "ok", "parsed": k.parse_output(json.dumps({"answer": "UNKNOWN", "selected_frame_ids": ids[:2], "check": "SYNTHETIC_PREFLIGHT_ONLY"}), "A", ids)}
        c, ci = request_for(case, scene, "C", plan, initial)
        d, di = request_for(case, scene, "D", plan, initial)
        cp, dp = json.loads(c), json.loads(d)
        assert cp["messages"][0]["content"][1:] == dp["messages"][0]["content"][1:]
        assert ci["images"] == di["images"]
        assert ci["initial_context_sha256"] == di["initial_context_sha256"]
        for key in k.GENERATION:
            assert cp[key] == dp[key]
        records.append({"case_id": case["case_id"], "same_initial_images_generation": True,
                        "original_C_bytes": len(c), "new_D_bytes": len(d)})
    result = {"status": "offline_preflight_passed", "api_calls": 0, "reference_answers_read": False, "checks": records}
    k.atomic_json(Path(out) / "preflight.json", result)
    return result


def development(out):
    """Old20 serve as request development material, not a fresh effect test."""
    manifest = run.read_json(OLD / "inference_manifest.json")
    ledger = run.read_json(OLD / "ledger.json")
    plan = run.read_json(OLD / "plan.json")
    checks = []
    for case in manifest["cases"]:
        scene = manifest["scenes"][case["scene_id"]]
        initial = ledger["records"][case["case_id"] + "_A"]
        c, ci = request_for(case, scene, "C", plan, initial)
        d, di = request_for(case, scene, "D", plan, initial)
        assert json.loads(c)["messages"][0]["content"][1:] == json.loads(d)["messages"][0]["content"][1:]
        assert ci["initial_context_sha256"] == di["initial_context_sha256"]
        checks.append({"case_id": case["case_id"], "same_context_images": True,
                       "new_D_request_bytes": len(d), "selected_frames": initial["parsed"]["selected_frame_ids"],
                       "new_D_real_prediction": None})
    k.atomic_json(Path(out) / "development/request_check.json", {
        "status": "offline_development_passed", "new_api_calls": 0, "checks": checks,
        "note": "No D model outputs exist for these old20; synthetic protocol fixtures are not model accuracy."})
    return checks


def new_ledger(plan, manifest):
    return {"experiment": "evidence_integration20", "plan_sha256": k.digest(plan), "created_at": k.now(),
            "records": {f'{c["case_id"]}_{a}': {"cell_id": f'{c["case_id"]}_{a}', "case_id": c["case_id"],
                        "sample_id": c["sample_id"], "arm": a, "status": "pending", "api_called": False,
                        "answer": None, "usage": None, "elapsed_seconds": None}
                        for c in manifest["cases"] for a in ARMS}}


def execute_cell(ledger, cell_id, raw, info, key, plan, allowed, initial, save, post=None):
    record = ledger["records"][cell_id]
    if record["status"] != "pending":
        if record.get("request_fingerprint") and record["request_fingerprint"] != info["request_fingerprint"]:
            raise ValueError("existing_request_changed")
        if record["status"] == "attempt_started":
            record.update(status="transport_error", exception_class="InterruptedBeforeResponsePersisted",
                          billing_status="unknown_possible_charge", finished_at=k.now())
            save(ledger)
        return record
    if sum(r["api_called"] for r in ledger["records"].values()) >= plan["max_new_attempts"]:
        raise ValueError("new_request_budget_exhausted")
    record.update(status="attempt_started", api_called=True, started_at=k.now(), **info)
    save(ledger)
    started = time.monotonic()
    post = requests.post if post is None else post
    try:
        response = post(plan["endpoint"], headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                        data=raw, timeout=(15, 55), allow_redirects=False)
        record.update(http_status=response.status_code,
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
            error = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(error, dict):
                record["api_error"] = {name: str(error[name])[:600] for name in ("code", "type", "message") if name in error}
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            text, usage, response_id, finish = run.parse_response("qwen", body)
            record.update(raw_text=text, usage=usage, response_id=response_id, finish_reason=finish, returned_model=body.get("model"))
            if finish != "stop" or not isinstance(text, str) or not text.strip():
                record["status"] = "invalid_or_truncated_response"
            else:
                try:
                    parsed = parse_answer(text, record["arm"], allowed, initial)
                    record.update(status="ok", parsed=parsed, answer=parsed["answer"])
                except (ValueError, TypeError, KeyError, OverflowError) as error:
                    record.update(status="invalid_output", parse_error=str(error)[:250])
    except requests.RequestException as error:
        record.update(status="transport_error", exception_class=type(error).__name__)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        record.update(status="response_parse_error", exception_class=type(error).__name__)
    finally:
        record.update(finished_at=k.now(), elapsed_seconds=round(time.monotonic() - started, 3))
        save(ledger)
    return record


def execute(out, env_file, max_cells=None):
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
            order = ("A", "C", "D") if int(case["case_id"][1:]) % 2 else ("A", "D", "C")
            for arm in order:
                if max_cells is not None and posted >= max_cells:
                    print(json.dumps({"status": "bounded_run_stopped", "new_attempts": posted}), flush=True)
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
                    raw, info = request_for(case, scene, arm, plan, initial)
                    pending = ledger["records"][cell_id]["status"] == "pending"
                    record = execute_cell(ledger, cell_id, raw, info, key, plan, ids, initial, save)
                    posted += int(pending and record["api_called"])
                    k.atomic_json(out / "requests" / (cell_id + "_info.json"), info)
                    if record.get("http_status") in {401, 403}:
                        auth_blocked = True
                print(json.dumps({name: record.get(name) for name in ("cell_id", "status", "answer", "elapsed_seconds", "usage")}, ensure_ascii=False), flush=True)
        ledger["completed_at"] = k.now()
        save(ledger)
        return ledger


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("develop", "freeze", "validate", "run"))
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--env-file", type=Path, default=ROOT / ".env.mainland")
    p.add_argument("--max-cells", type=int)
    args = p.parse_args()
    if args.max_cells is not None and not 1 <= args.max_cells <= 60:
        p.error("--max-cells must be 1..60 and never increases total budget")
    if args.command == "develop":
        print(json.dumps({"status": "offline_development_passed", "cases": len(development(args.out)), "api_calls": 0}))
    elif args.command == "freeze":
        plan = freeze(args.out, args.env_file)
        print(json.dumps({"status": "frozen", "max_new_attempts": plan["max_new_attempts"], "scoring_version": plan["scoring_version"]}))
    elif args.command == "validate":
        plan = run.read_json(args.out / "plan.json")
        result = preflight(plan, run.read_json(plan["manifest_path"]), args.out)
        print(json.dumps({"status": result["status"], "cases": len(result["checks"]), "api_calls": 0}))
    else:
        execute(args.out, args.env_file, args.max_cells)


if __name__ == "__main__":
    main()
