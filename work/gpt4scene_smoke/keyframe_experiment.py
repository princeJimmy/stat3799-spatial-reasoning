#!/usr/bin/env python3
"""Frozen A/B/C keyframe pilot. No reference-answer reads during inference.

Each cell has one opportunity, including failed/interrupted requests. Run resumes
completed cells without repeating them. B and C fork from the identical A record.
"""
import argparse
import base64
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from PIL import Image
import requests

import run

ROOT = run.ROOT
OUT = ROOT / "results/keyframe20"
VERSION = "keyframe20_abc_v1"
ARMS = ("A", "B", "C")
GENERATION = {"max_tokens": 256, "temperature": 0, "top_p": 1,
              "enable_thinking": False}
INITIAL_INSTRUCTION = """You are answering a counting question about ONE indoor scene.
The image is an eight-frame montage; each panel is labelled with its original frame ID.
Object numbers are auxiliary cues, not counts. Avoid counting one physical object twice.
Give your best initial count from the visible evidence. Use UNKNOWN if you cannot answer.
Select exactly ONE or TWO DISTINCT frame IDs from the allowed list whose original-resolution
images would be most useful to check a concrete uncertainty. Select frames even if confident.
Return exactly one JSON object, no prose or markdown:
{"answer":"a nonnegative integer, or UNKNOWN","selected_frame_ids":["an allowed frame ID"],"check":"one short concrete issue to inspect"}.
Do not output a chain of thought. The check field is a short inspection target only."""
REVIEW_INSTRUCTION = """Review a previous answer to a counting question about ONE indoor scene.
The first image is the same eight-frame montage used for the initial answer.
If any additional images are supplied, each is a clearer original of its labelled montage
frame, NOT a new viewpoint. Use all supplied visual evidence. Object numbers are auxiliary
cues, not counts. Do not count one physical object twice. Check the stated inspection target.
The previous answer is a hypothesis: keep it if supported, change it if the evidence warrants
it, and use UNKNOWN if the count cannot be determined. Do not presume that a change helps.
Return exactly one JSON object, no prose or markdown:
{"answer":"a nonnegative integer, or UNKNOWN","note":"one short observation supporting the final answer or uncertainty"}.
Do not output a chain of thought."""
PRICING = {"currency": "CNY", "input_per_million": 1.0,
           "output_per_million": 10.0,
           "tiers": [{"max_input_tokens": 32000, "input_per_million": 1.0, "output_per_million": 10.0},
                     {"max_input_tokens": 128000, "input_per_million": 1.5, "output_per_million": 15.0},
                     {"max_input_tokens": 256000, "input_per_million": 3.0, "output_per_million": 30.0}],
           "source": "https://help.aliyun.com/zh/model-studio/model-pricing",
           "checked_date": "2026-10-23", "region": "Beijing, mainland China",
           "caveat": "Uncached nominal list-price estimate; actual bills, quotas and discounts unknown."}


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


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


def parse_output(text, arm, allowed_ids):
    if not isinstance(text, str):
        raise ValueError("response_text_required")
    text = text.strip()
    wrapped = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    obj = json.loads(wrapped[1].strip() if wrapped else text)
    fields = {"answer", "selected_frame_ids", "check"} if arm == "A" else {"answer", "note"}
    if not isinstance(obj, dict) or set(obj) != fields:
        raise ValueError("unexpected_output_fields")
    answer = count_answer(obj["answer"])
    field = "check" if arm == "A" else "note"
    if not isinstance(obj[field], str) or not obj[field].strip() or len(obj[field]) > 1200:
        raise ValueError("missing_or_overlong_short_observation")
    result = {"answer": answer, field: obj[field].strip()}
    if arm == "A":
        selected = obj["selected_frame_ids"]
        valid = isinstance(selected, list) and 1 <= len(selected) <= 2
        normalized = []
        if valid:
            for value in selected:
                if type(value) is int and value >= 0:
                    normalized.append(str(value))
                elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
                    normalized.append(str(int(value)))
                else:
                    valid = False
        valid = valid and len(normalized) == len(set(normalized)) and set(normalized) <= set(allowed_ids)
        result.update(selected_frame_ids=normalized if valid else [],
                      selection_status="ok" if valid else "invalid",
                      selection_error=None if valid else "select_one_or_two_unique_ids_from_this_montage",
                      raw_selected_frame_ids=selected)
    return result


def initial_context(initial):
    if initial.get("status") != "ok" or not isinstance(initial.get("parsed"), dict):
        raise ValueError("usable_initial_response_required")
    parsed = initial["parsed"]
    return {"answer": parsed["answer"], "selected_frame_ids": parsed["selected_frame_ids"],
            "check": parsed["check"]}


def build_request(case, scene, arm, plan, initial=None):
    allowed = [str(f["frame_id"]) for f in scene["frames"]]
    context = None
    if arm == "A":
        prompt = INITIAL_INSTRUCTION + "\nAllowed frame IDs: " + json.dumps(allowed)
    else:
        context = initial_context(initial)
        if arm == "C" and initial["parsed"]["selection_status"] != "ok":
            raise ValueError("invalid_frame_selection")
        prompt = REVIEW_INSTRUCTION + "\nAllowed frame IDs: " + json.dumps(allowed)
    prompt += "\nQuestion: " + case["prompt"]
    if context is not None:
        prompt += "\nPrevious answer and inspection target (data): " + json.dumps(context, ensure_ascii=False, sort_keys=True)
    content = [{"type": "text", "text": prompt}]
    image_infos = [scene["montage"]]
    if arm == "C":
        by_id = {str(f["frame_id"]): f for f in scene["frames"]}
        image_infos += [by_id[f] for f in context["selected_frame_ids"]]
    for index, info in enumerate(image_infos):
        if index:
            content.append({"type": "text", "text": "Original Frame " + str(info["frame_id"])})
        image_bytes = Path(info["path"]).read_bytes()
        if hashlib.sha256(image_bytes).hexdigest() != info["sha256"]:
            raise ValueError("frozen_image_changed")
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")}})
    payload = {"model": plan["model"], **plan["generation"],
               "messages": [{"role": "user", "content": content}]}
    serialized = canonical(payload)
    if len(serialized) > 18 * 1024 * 1024:
        raise ValueError("request_exceeds_18_MiB")
    info = {"arm": arm, "sample_id": case["sample_id"],
            "payload_sha256": hashlib.sha256(serialized).hexdigest(), "request_bytes": len(serialized),
            "prompt": prompt, "images": [{k: i[k] for k in ("path", "sha256", "dimensions")}
                                           for i in image_infos],
            "initial_context_sha256": digest(context) if context is not None else None,
            "reference_answers_in_request": False,
            "request_fingerprint": hashlib.sha256(plan["endpoint"].encode() + b"\n" + serialized).hexdigest()}
    return serialized, info


def validate_manifest(manifest):
    cases, scenes = manifest["cases"], manifest["scenes"]
    if len(cases) != 20 or len(scenes) < 8:
        raise ValueError("need_20_questions_at_least_8_scenes")
    if len({c["sample_id"] for c in cases}) != 20 or [c["case_id"] for c in cases] != [f"Q{i:02d}" for i in range(1, 21)]:
        raise ValueError("duplicated_or_unordered_cases")
    forbidden = {"ref_captions", "answers", "answer", "obj_id", "references", "reference_answer"}
    for case in cases:
        if forbidden & set(case) or case["scene_id"] not in scenes or not isinstance(case["prompt"], str):
            raise ValueError("invalid_or_reference_bearing_case")
    old_scenes = {"scene0011_00", "scene0251_00", "scene0353_00"}
    if set(scenes) & old_scenes or {c["scene_id"] for c in cases} != set(scenes):
        raise ValueError("old_or_unused_scene")
    for scene in scenes.values():
        frames = scene["frames"]
        ids = [str(f["frame_id"]) for f in frames]
        if len(frames) != 8 or len(set(ids)) != 8 or any(not re.fullmatch(r"[0-9]+", f) for f in ids):
            raise ValueError("need_eight_unique_labelled_frames")
        for info in [scene["montage"], *frames]:
            if file_hash(info["path"]) != info["sha256"]:
                raise ValueError("frozen_image_changed")
            with Image.open(info["path"]) as image:
                if list(image.size) != info["dimensions"]:
                    raise ValueError("frozen_image_size_changed")
                image.verify()
    return True


def freeze(manifest_path, out, env_file):
    manifest_path, out = Path(manifest_path).resolve(), Path(out).resolve()
    manifest = run.read_json(manifest_path)
    validate_manifest(manifest)
    config = run.load_config(env_file)
    endpoint, model = config.get("VLM_API_URL"), config.get("VLM_MODEL")
    url = urlsplit(endpoint or "")
    if (url.scheme != "https" or url.hostname != "ws-rbkiesb391tkplft.cn-beijing.maas.aliyuncs.com"
            or url.path != "/compatible-mode/v1/chat/completions" or url.query or url.fragment
            or url.username or url.password or model != "qwen3-vl-plus"):
        raise ValueError("configured_model_endpoint_must_match_successful_Beijing_pilot")
    reference_path = ROOT / "data/annotation/scanqa_val.json"
    # Byte hashing freezes source provenance; JSON answers are not parsed here.
    plan = {"experiment": "keyframe20", "protocol_version": VERSION, "frozen_at": now(),
            "manifest_path": str(manifest_path), "manifest_sha256": file_hash(manifest_path),
            "model": model, "endpoint": endpoint, "generation": GENERATION,
            "initial_instruction": INITIAL_INSTRUCTION, "review_instruction": REVIEW_INSTRUCTION,
            "reference_source_path": str(reference_path), "reference_source_sha256": file_hash(reference_path),
            "reference_answers_available_to_inference": False,
            "max_new_attempts": 60, "question_count": 20, "arms": list(ARMS), "pricing": PRICING,
            "review_order": "Odd questions B then C; even questions C then B. Each forks from its A.",
            "protocol": "A: one 8-frame montage and frame selection. B: same montage+initial context. C: same montage+same initial context plus selected full-resolution originals. Both reviews have identical instructions and generation. No BEV, no new viewpoints. All 20 questions reviewed if initial output permits; UNKNOWN and failures remain in denominator. No automatic retries or default fallback to A.",
            "limitations": ["Exploratory 20-question, 10-scene pilot; question selection is deterministic, not representative.",
                            "Model alias is not version-pinned; temperature zero does not guarantee deterministic service output.",
                            "C changes detail, image count and tokens together; this does not isolate learned selection versus random selection."]}
    path = out / "plan.json"
    if path.exists():
        old = run.read_json(path)
        comparable = {k: v for k, v in plan.items() if k != "frozen_at"}
        if {k: v for k, v in old.items() if k != "frozen_at"} != comparable:
            raise ValueError("existing_frozen_plan_differs")
        return old
    atomic_json(path, plan)
    return plan


def preflight(plan, manifest, out):
    validate_manifest(manifest)
    if file_hash(plan["manifest_path"]) != plan["manifest_sha256"]:
        raise ValueError("manifest_changed_after_freeze")
    if (plan["protocol_version"] != VERSION or plan["generation"] != GENERATION
            or plan["initial_instruction"] != INITIAL_INSTRUCTION or plan["review_instruction"] != REVIEW_INSTRUCTION
            or plan["max_new_attempts"] != 60):
        raise ValueError("frozen_protocol_code_mismatch")
    checks = []
    for case in manifest["cases"]:
        scene = manifest["scenes"][case["scene_id"]]
        ids = [str(f["frame_id"]) for f in scene["frames"]]
        fixture = {"status": "ok", "parsed": parse_output(json.dumps({"answer": "UNKNOWN",
                   "selected_frame_ids": ids[:2], "check": "SYNTHETIC_PREFLIGHT_ONLY"}), "A", ids)}
        a, ai = build_request(case, scene, "A", plan)
        b, bi = build_request(case, scene, "B", plan, fixture)
        c, ci = build_request(case, scene, "C", plan, fixture)
        bp, cp = json.loads(b), json.loads(c)
        assert bp["messages"][0]["content"] == cp["messages"][0]["content"][:2]
        assert bi["initial_context_sha256"] == ci["initial_context_sha256"]
        parse_output('{"answer":"0","note":"SYNTHETIC_PREFLIGHT_ONLY"}', "B", ids)
        checks.append({"case_id": case["case_id"], "initial_request_bytes": len(a),
                       "review_montage_bytes": len(b), "review_with_two_originals_bytes": len(c),
                       "paired_prompt_identical": bi["prompt"] == ci["prompt"],
                       "initial_request_fingerprint": ai["request_fingerprint"]})
    report = {"status": "offline_preflight_passed", "api_calls": 0, "checks": checks,
              "synthetic_responses_used_for_preflight_only": True,
              "all_real_originals_verified": True, "reference_answers_read": False}
    atomic_json(Path(out) / "preflight.json", report)
    return report


def new_ledger(plan, manifest):
    return {"experiment": "keyframe20", "plan_sha256": digest(plan), "created_at": now(),
            "records": {f'{c["case_id"]}_{arm}': {"cell_id": f'{c["case_id"]}_{arm}',
                        "case_id": c["case_id"], "sample_id": c["sample_id"], "arm": arm,
                        "status": "pending", "api_called": False, "answer": None, "usage": None,
                        "elapsed_seconds": None} for c in manifest["cases"] for arm in ARMS}}


def redact(value, key):
    if isinstance(value, str):
        return value.replace(key, "[REDACTED]") if key else value
    if isinstance(value, list):
        return [redact(x, key) for x in value]
    if isinstance(value, dict):
        return {k: redact(v, key) for k, v in value.items()}
    return value


def execute_cell(ledger, cell_id, serialized, info, key, plan, allowed_ids, save, post=None):
    post = requests.post if post is None else post
    record = ledger["records"][cell_id]
    if record["status"] != "pending":
        if record.get("request_fingerprint") and record["request_fingerprint"] != info["request_fingerprint"]:
            raise ValueError("saved_request_fingerprint_changed")
        if record["status"] == "attempt_started":
            record.update(status="transport_error", exception_class="InterruptedBeforeResponsePersisted",
                          finished_at=now(), billing_status="unknown_possible_charge")
            save(ledger)
        return record
    used = sum(bool(r.get("api_called")) for r in ledger["records"].values())
    if used >= plan["max_new_attempts"]:
        raise ValueError("new_request_budget_exhausted")
    record.update(status="attempt_started", api_called=True, started_at=now(), **info)
    save(ledger)  # Durable reservation before the only POST for this cell.
    started = time.monotonic()
    try:
        response = post(plan["endpoint"], headers={"Content-Type": "application/json",
                        "Authorization": "Bearer " + key}, data=serialized,
                        timeout=(15, 55), allow_redirects=False)
        record.update(http_status=response.status_code,
                      request_id=response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id"))
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            atomic_body = redact(body, key)
            record["api_response"] = atomic_body
            record["usage"] = atomic_body.get("usage")
        if response.status_code != 200:
            record["status"] = "http_error"
            error = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(error, dict):
                record["api_error"] = {k: redact(str(error[k]), key)[:600]
                                       for k in ("code", "type", "message") if error.get(k) is not None}
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            raw, usage, response_id, finish = run.parse_response("qwen", body)
            record.update(raw_text=redact(raw, key), usage=usage,
                          response_id=response_id, finish_reason=finish,
                          returned_model=body.get("model"))
            if finish != "stop" or not isinstance(raw, str) or not raw.strip():
                record["status"] = "invalid_or_truncated_response"
            else:
                try:
                    parsed = parse_output(raw, record["arm"], allowed_ids)
                    record.update(status="ok", parsed=parsed, answer=parsed["answer"])
                except (ValueError, TypeError, KeyError, OverflowError) as error:
                    record.update(status="invalid_output", parse_error=redact(str(error), key)[:250])
    except requests.RequestException as error:
        record.update(status="transport_error", exception_class=type(error).__name__)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        record.update(status="response_parse_error", exception_class=type(error).__name__)
    finally:
        record.update(finished_at=now(), elapsed_seconds=round(time.monotonic() - started, 3))
        save(ledger)
    return record


def blocked(ledger, cell_id, reason, save):
    record = ledger["records"][cell_id]
    if record["status"] == "pending":
        record.update(status="blocked_initial", blocked_reason=reason, api_called=False,
                      finished_at=now(), answer=None, usage=None, elapsed_seconds=0)
        save(ledger)
    return record


def execute(out, env_file, max_cells=None):
    out = Path(out).resolve()
    plan = run.read_json(out / "plan.json")
    manifest = run.read_json(plan["manifest_path"])
    preflight(plan, manifest, out)
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != plan["model"] or config.get("VLM_API_URL") != plan["endpoint"]:
        raise ValueError("local_config_differs_from_frozen_plan")
    key = config.get("VLM_API_KEY") or config.get("DASHSCOPE_API_KEY")
    if not key or key.startswith(("YOUR_", "<")):
        raise ValueError("missing_local_key")
    with (out / ".experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger_path = out / "ledger.json"
        ledger = run.read_json(ledger_path) if ledger_path.exists() else new_ledger(plan, manifest)
        if ledger["plan_sha256"] != digest(plan):
            raise ValueError("ledger_plan_changed")
        save = lambda obj: atomic_json(ledger_path, obj)
        save(ledger)
        posted = 0
        auth_blocked = False
        for case in manifest["cases"]:
            scene = manifest["scenes"][case["scene_id"]]
            ids = [str(f["frame_id"]) for f in scene["frames"]]
            order = ["A", "B", "C"] if int(case["case_id"][1:]) % 2 else ["A", "C", "B"]
            for arm in order:
                cell_id = case["case_id"] + "_" + arm
                record = ledger["records"][cell_id]
                if max_cells is not None and posted >= max_cells:
                    print(json.dumps({"status": "bounded_run_stopped", "new_attempts_this_run": posted}), flush=True)
                    return ledger
                if auth_blocked:
                    record = blocked(ledger, cell_id, "service_access_error_circuit_breaker", save)
                elif arm != "A" and ledger["records"][case["case_id"] + "_A"]["status"] != "ok":
                    record = blocked(ledger, cell_id, "no_usable_initial_answer", save)
                elif arm == "C" and ledger["records"][case["case_id"] + "_A"].get("parsed", {}).get("selection_status") != "ok":
                    record = blocked(ledger, cell_id, "invalid_frame_selection", save)
                else:
                    initial = ledger["records"][case["case_id"] + "_A"] if arm != "A" else None
                    serialized, info = build_request(case, scene, arm, plan, initial)
                    pending_before = record["status"] == "pending"
                    record = execute_cell(ledger, cell_id, serialized, info, key, plan, ids, save)
                    posted += int(pending_before and record["api_called"])
                    atomic_json(out / "requests" / (cell_id + "_info.json"), info)
                    if record.get("http_status") in {401, 403}:
                        auth_blocked = True
                print(json.dumps({k: record.get(k) for k in
                                  ("cell_id", "status", "answer", "elapsed_seconds", "usage", "blocked_reason")}, ensure_ascii=False), flush=True)
        ledger["completed_at"] = now()
        save(ledger)
        return ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["freeze", "validate", "run"])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--manifest", type=Path, default=OUT / "inference_manifest.json")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.mainland")
    parser.add_argument("--max-cells", type=int)
    args = parser.parse_args()
    if args.max_cells is not None and not 1 <= args.max_cells <= 60:
        parser.error("--max-cells must be in 1..60; it never expands the experiment budget")
    if args.command == "freeze":
        plan = freeze(args.manifest, args.out, args.env_file)
        print(json.dumps({"status": "frozen", "model": plan["model"], "max_new_attempts": plan["max_new_attempts"]}))
    elif args.command == "validate":
        plan = run.read_json(args.out / "plan.json")
        report = preflight(plan, run.read_json(plan["manifest_path"]), args.out)
        print(json.dumps({"status": report["status"], "questions": len(report["checks"]), "api_calls": 0}))
    else:
        execute(args.out, args.env_file, args.max_cells)


if __name__ == "__main__":
    main()
