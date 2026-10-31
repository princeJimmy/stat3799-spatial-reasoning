#!/usr/bin/env python3
"""Fresh40 independent validation: shared A, frozen D, new instance-ledger E.

Direction 1: D is the UNCHANGED global-evidence review from evidence_integration20,
so the acceptance rules developed post hoc on that round can be tested on 40 new
questions / 20 new scenes. Direction 3: E receives exactly the same A context and
images as D but must return an instance ledger; its count is derived by code.

All inference inputs are answer-free. No automatic retries; one paid opportunity
per cell; total budget 120 calls. Commands: freeze / validate / run.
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
import ledger_protocol as ledger_p
import evidence_integration_experiment as ei
import count_scoring_v2 as scoring
import fresh_validation_assets as assets

ROOT = run.ROOT
OUT = ROOT / "results" / assets.EXPERIMENT
ARMS = ("A", "D", "E")
VERSION = "fresh40_shared_A_frozen_D_ledger_E_v1"
PRIOR_PLAN = ROOT / "results/evidence_integration20/plan.json"
E_MAX_TOKENS = 640
MAX_ATTEMPTS = assets.QUESTIONS * len(ARMS)


def arm_order(case_id):
    return ("A", "D", "E") if int(case_id[1:]) % 2 else ("A", "E", "D")


def request_for(case, scene, arm, plan, initial=None):
    if arm in ("A", "D"):
        return ei.request_for(case, scene, arm, plan, initial)
    if arm != "E":
        raise ValueError("unknown_arm")
    raw, info = k.build_request(case, scene, "C", plan, initial)
    payload = json.loads(raw)
    content = payload["messages"][0]["content"]
    if not content[0]["text"].startswith(k.REVIEW_INSTRUCTION):
        raise ValueError("original_review_prefix_changed")
    content[0]["text"] = ledger_p.LEDGER_INSTRUCTION + content[0]["text"][len(k.REVIEW_INSTRUCTION):]
    payload["max_tokens"] = plan["e_max_tokens"]
    raw = k.canonical(payload)
    if len(raw) > 18 * 1024 * 1024:
        raise ValueError("request_exceeds_18_MiB")
    info.update(arm="E", prompt=content[0]["text"], request_bytes=len(raw), max_tokens=plan["e_max_tokens"],
                payload_sha256=hashlib.sha256(raw).hexdigest(),
                request_fingerprint=hashlib.sha256(plan["endpoint"].encode() + b"\n" + raw).hexdigest())
    return raw, info


def parse_answer(text, arm, allowed, initial):
    if arm == "D":
        return protocol.parse_review(text, initial["parsed"]["answer"], allowed)
    if arm == "E":
        return ledger_p.parse_ledger(text, initial["parsed"]["answer"], allowed)
    return k.parse_output(text, "A", allowed)


def source_hashes():
    names = ["fresh_validation_experiment.py", "fresh_validation_assets.py", "fresh_validation_analysis.py",
             "ledger_protocol.py", "integration_protocol.py", "keyframe_experiment.py",
             "evidence_integration_experiment.py", "modification_acceptance.py", "count_scoring_v2.py", "run.py"]
    return {name: k.file_hash(ROOT / name) for name in names}


def freeze(out, env_file):
    out = Path(out).resolve()
    path = out / "inference_manifest.json"
    manifest = run.read_json(path)
    assets.validate_manifest(manifest)
    prior = run.read_json(PRIOR_PLAN)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != prior["model"] or config.get("VLM_API_URL") != prior["endpoint"]:
        raise ValueError("must_use_the_same_model_and_endpoint_as_evidence_integration20")
    pricing = copy.deepcopy(k.PRICING)
    pricing["checked_date"] = "2026-10-31"
    plan = {
        "experiment": assets.EXPERIMENT, "protocol_version": VERSION, "frozen_at": k.now(),
        "manifest_path": str(path), "manifest_sha256": k.file_hash(path),
        "preregistration_sha256": k.file_hash(out / "PREREGISTRATION.txt"),
        "model": prior["model"], "endpoint": prior["endpoint"],
        "generation": copy.deepcopy(k.GENERATION), "e_max_tokens": E_MAX_TOKENS,
        "max_new_attempts": MAX_ATTEMPTS, "question_count": assets.QUESTIONS, "arms": list(ARMS),
        "pricing": pricing, "initial_instruction": k.INITIAL_INSTRUCTION,
        "integration_instruction": protocol.INTEGRATION_INSTRUCTION,
        "ledger_instruction": ledger_p.LEDGER_INSTRUCTION, "ledger_protocol_version": ledger_p.VERSION,
        "scoring_version": scoring.SCORING_VERSION,
        "reference_source_path": str(ROOT / "data/annotation/scanqa_val.json"),
        "reference_source_sha256": k.file_hash(ROOT / "data/annotation/scanqa_val.json"),
        "review_order": "Odd case: A,D,E. Even case: A,E,D. D and E are independent forks of the same A.",
        "source_sha256": source_hashes(),
    }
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
    checks = {"protocol_version": VERSION, "generation": k.GENERATION, "e_max_tokens": E_MAX_TOKENS,
              "initial_instruction": k.INITIAL_INSTRUCTION,
              "integration_instruction": protocol.INTEGRATION_INSTRUCTION,
              "ledger_instruction": ledger_p.LEDGER_INSTRUCTION,
              "scoring_version": scoring.SCORING_VERSION, "max_new_attempts": MAX_ATTEMPTS}
    if any(plan.get(key) != value for key, value in checks.items()):
        raise ValueError("frozen_protocol_implementation_changed")
    if protocol.INTEGRATION_INSTRUCTION != run.read_json(PRIOR_PLAN)["integration_instruction"]:
        raise ValueError("D_must_be_identical_to_evidence_integration20")
    records = []
    for case in manifest["cases"]:
        scene = manifest["scenes"][case["scene_id"]]
        ids = [str(f["frame_id"]) for f in scene["frames"]]
        initial = {"status": "ok", "parsed": k.parse_output(json.dumps(
            {"answer": "UNKNOWN", "selected_frame_ids": ids[:2], "check": "SYNTHETIC_PREFLIGHT_ONLY"}), "A", ids)}
        d, di = request_for(case, scene, "D", plan, initial)
        e, ei_ = request_for(case, scene, "E", plan, initial)
        dp, ep = json.loads(d), json.loads(e)
        assert dp["messages"][0]["content"][1:] == ep["messages"][0]["content"][1:]
        assert di["images"] == ei_["images"] and di["initial_context_sha256"] == ei_["initial_context_sha256"]
        assert ep["max_tokens"] == E_MAX_TOKENS and dp["max_tokens"] == k.GENERATION["max_tokens"]
        records.append({"case_id": case["case_id"], "same_initial_context_and_images": True,
                        "D_bytes": len(d), "E_bytes": len(e)})
    result = {"status": "offline_preflight_passed", "api_calls": 0, "reference_answers_read": False, "checks": records}
    k.atomic_json(Path(out) / "preflight.json", result)
    return result


def new_ledger(plan, manifest):
    return {"experiment": assets.EXPERIMENT, "plan_sha256": k.digest(plan), "created_at": k.now(),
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
                        data=raw, timeout=(15, 90), allow_redirects=False)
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
                record["api_error"] = {n: str(error[n])[:600] for n in ("code", "type", "message") if n in error}
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            text, usage, response_id, finish = run.parse_response("qwen", body)
            record.update(raw_text=text, usage=usage, response_id=response_id, finish_reason=finish,
                          returned_model=body.get("model"))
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


def execute(out, env_file, max_cells=None, post=None):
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
            for arm in arm_order(case["case_id"]):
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
                    record = execute_cell(ledger, cell_id, raw, info, key, plan, ids, initial, save, post)
                    posted += int(pending and record["api_called"])
                    k.atomic_json(out / "requests" / (cell_id + "_info.json"), info)
                    if record.get("http_status") in {401, 403}:
                        auth_blocked = True
                print(json.dumps({n: record.get(n) for n in ("cell_id", "status", "answer", "elapsed_seconds")},
                                 ensure_ascii=False), flush=True)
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
    if args.max_cells is not None and not 1 <= args.max_cells <= MAX_ATTEMPTS:
        p.error(f"--max-cells must be 1..{MAX_ATTEMPTS} and never increases total budget")
    if args.command == "freeze":
        plan = freeze(args.out, args.env_file)
        print(json.dumps({"status": "frozen", "max_new_attempts": plan["max_new_attempts"]}))
    elif args.command == "validate":
        plan = run.read_json(args.out / "plan.json")
        result = preflight(plan, run.read_json(plan["manifest_path"]), args.out)
        print(json.dumps({"status": result["status"], "cases": len(result["checks"]), "api_calls": 0}))
    else:
        execute(args.out, args.env_file, args.max_cells)


if __name__ == "__main__":
    main()
