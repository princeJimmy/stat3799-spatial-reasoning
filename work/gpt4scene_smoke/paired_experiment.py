#!/usr/bin/env python3
"""Frozen 10-question paired pilot. One attempt per cell; no automatic retries."""
import argparse
import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import requests
import run

ROOT = run.ROOT
OUT = ROOT / "results/paired10"
ENDPOINT = "https://ws-rbkiesb391tkplft.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
MODEL = "qwen3-vl-plus"
TARGETS = [
    ("scene0011_00", 0, "color"), ("scene0011_00", 70, "count"),
    ("scene0011_00", 64, "spatial"), ("scene0251_00", 2713, "color"),
    ("scene0251_00", 2719, "count"), ("scene0251_00", 2741, "spatial"),
    ("scene0353_00", 3417, "color"), ("scene0353_00", 3424, "count"),
    ("scene0353_00", 3425, "spatial"), ("scene0353_00", 3435, "spatial"),
]


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def request_for(case, prepared, condition):
    payload, _ = run.make_request(case, prepared, "qwen", MODEL, condition, 256)
    serialized = canonical(payload)
    if len(serialized) > 18 * 1024 * 1024:
        raise ValueError("Request exceeds the 18 MiB local guard")
    key = hashlib.sha256((ENDPOINT + "\nqwen\n" + case["sample_id"] + "\n" + condition + "\n").encode() + serialized).hexdigest()
    return serialized, key


def freeze():
    plan_path = OUT / "plan.json"
    if plan_path.exists():
        print("Frozen plan already exists; unchanged.")
        return
    annotations_path = ROOT / "data/annotation/scanqa_val.json"
    manifest_path = ROOT / "data/annotation/selected_images_mark_3D_val_32.json"
    annotations = run.read_json(annotations_path)
    old_output = ROOT / "results/scanqa_scene0011_00_q0"
    scenes = {"scene0011_00": run.read_json(old_output / "prepared.json")}
    for scene, qid in [("scene0251_00", 2713), ("scene0353_00", 3417)]:
        scene_out = OUT / "scenes" / scene
        run.prepare(SimpleNamespace(dataset="scanqa", scene=scene, qid=qid, frames=8,
                                    frame_size=256, bev_size=768, output=scene_out))
        scenes[scene] = run.read_json(scene_out / "prepared.json")
    history = [json.loads(line) for line in (old_output / "predictions.jsonl").read_text().splitlines() if line.strip()]
    cases, cells = [], []
    for number, (scene, qid, category) in enumerate(TARGETS, 1):
        matches = [a for a in annotations if a["scene_id"] == scene and a["qid"] == qid]
        if len(matches) != 1:
            raise ValueError("Question missing or duplicated")
        case = dict(matches[0], sample_id=f"scanqa:val:{scene}:{qid}", dataset="scanqa", split="val",
                    number=number, category=category, pilot_anchor=(qid == 0))
        cases.append(case)
        # Counterbalance order; the pilot B is imported from a historical run.
        conditions = ["frames", "frames_bev"] if number % 2 else ["frames_bev", "frames"]
        for condition in conditions:
            serialized, cache_key = request_for(case, scenes[scene], condition)
            letter = "A" if condition == "frames" else "B"
            cell = dict(cell_id=f"Q{number:02d}_{letter}", number=number, arm=letter,
                        sample_id=case["sample_id"], condition=condition,
                        cache_key=cache_key, request_bytes=len(serialized),
                        payload_sha256=hashlib.sha256(serialized).hexdigest())
            if number == 1 and letter == "B":
                cached = [h for h in history if h.get("status") == "ok" and h.get("cache_key") == cache_key]
                if not cached:
                    raise ValueError("Pilot B exact cache mismatch; refuse to expand call budget")
                cell["reused_result"] = cached[-1]
                cell["reuse_source"] = str(old_output / "predictions.jsonl")
            cells.append(cell)
    plan = {
        "experiment": "paired10", "frozen_at": now(), "provider": "qwen", "model": MODEL,
        "endpoint": ENDPOINT, "max_new_attempts": 19, "max_condition_cells": 20,
        "generation": {"max_tokens": 256, "enable_thinking": False,
                       "temperature_top_p_seed": "omitted, matching the successful pilot request"},
        "selection": "Purposive exploratory selection from public annotations, before new outputs; Q01 is a historical pilot anchor. 3 scenes; 3 color, 3 count, 4 spatial.",
        "protocol": "A uses one 8-frame marked montage. B appends BEV to the identical image plus its necessary description. No GT sent. Each noncached cell has one opportunity, including errors; no retries. Model alias is not version-pinned.",
        "scoring_version": run.SCORING_VERSION,
        "pricing": {"currency": "CNY", "input_per_million": 1.0, "output_per_million": 10.0,
                    "tier": "Beijing qwen3-vl-plus, input <= 32K, uncached list price",
                    "source": "https://help.aliyun.com/zh/model-studio/model-pricing",
                    "checked_date": "2026-10-17",
                    "caveat": "Nominal estimate only; actual bills/free quota/discounts unknown. Reused result costs zero new requests; original inference cost is shown for A/B comparison."},
        "sources": [{"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                    for p in (annotations_path, manifest_path)],
        "scenes": scenes, "cases": cases, "cells": cells,
    }
    atomic_json(plan_path, plan)
    print(json.dumps({"status": "frozen", "questions": len(cases), "scenes": len(scenes),
                      "condition_cells": len(cells), "reused": 1, "max_new_attempts": 19}))


def validate(plan):
    if len(plan["cases"]) != 10 or len(plan["cells"]) != 20:
        raise ValueError("Expected frozen 10x2 design")
    for prepared in plan["scenes"].values():
        for info in prepared["api_images"].values():
            if hashlib.sha256(Path(info["path"]).read_bytes()).hexdigest() != info["sha256"]:
                raise ValueError("Frozen input image changed")
    cases = {c["sample_id"]: c for c in plan["cases"]}
    payloads = {}
    for cell in plan["cells"]:
        case = cases[cell["sample_id"]]
        serialized, key = request_for(case, plan["scenes"][case["scene_id"]], cell["condition"])
        if key != cell["cache_key"]:
            raise ValueError("Frozen request changed")
        payloads[cell["cell_id"]] = serialized
    for case in plan["cases"]:
        a = json.loads(payloads[f'Q{case["number"]:02d}_A'])["messages"][0]["content"]
        b = json.loads(payloads[f'Q{case["number"]:02d}_B'])["messages"][0]["content"]
        if len(a) != 2 or len(b) != 3 or a[1] != b[1]:
            raise ValueError("Pair does not share the identical montage")
    return payloads


def new_ledger(plan):
    records = {}
    for cell in plan["cells"]:
        record = {k: v for k, v in cell.items() if k != "reused_result"}
        if "reused_result" in cell:
            record.update(copy.deepcopy(cell["reused_result"]), reused=True, new_api_attempt=False,
                          normalized_em=run.score_answer(cell["reused_result"]["pred"],
                          plan["cases"][cell["number"] - 1]["ref_captions"])["normalized_em"],
                          original_time_note="Historical response; elapsed time is original latency, not cache lookup time.")
        else:
            record.update(status="pending", reused=False, new_api_attempt=False, pred=None,
                          normalized_em=None, usage=None, elapsed_seconds=None)
        records[cell["cell_id"]] = record
    return {"plan_sha256": digest(plan), "created_at": now(), "records": records}


def execute_cell(ledger, cell_id, case, serialized, key, save, post=requests.post, max_new=19):
    record = ledger["records"][cell_id]
    if record["status"] != "pending":
        return record
    if sum(bool(r["new_api_attempt"]) for r in ledger["records"].values()) >= max_new:
        raise RuntimeError("Persisted new-call budget exhausted")
    record.update(status="attempt_started", started_at=now(), new_api_attempt=True)
    save(ledger)  # Reserve before POST; interrupted attempts are never automatically repeated.
    started = time.monotonic()
    try:
        response = post(ENDPOINT, headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                        data=serialized, timeout=(15, 45), allow_redirects=False)
        record["http_status"] = response.status_code
        record["request_id"] = response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id")
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200:
            record["status"] = "http_error"
            error = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(error, dict):
                record["api_error"] = {k: str(error[k]).replace(key, "[REDACTED]")[:600]
                                       for k in ("code", "type", "message") if error.get(k) is not None}
        elif not isinstance(body, dict):
            record["status"] = "invalid_json_response"
        else:
            pred, usage, response_id, finish = run.parse_response("qwen", body)
            valid = isinstance(pred, str) and bool(pred.strip()) and finish == "stop"
            record.update(status="ok" if valid else "invalid_or_truncated_response", pred=pred,
                          usage=usage, response_id=response_id, finish_reason=finish,
                          returned_model=body.get("model"))
            if valid:
                record.update(run.score_answer(pred, case["ref_captions"]))
    except requests.RequestException as error:
        record.update(status="transport_error", exception_class=type(error).__name__)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        record.update(status="response_parse_error", exception_class=type(error).__name__)
    finally:
        record.update(finished_at=now(), elapsed_seconds=round(time.monotonic() - started, 3))
        save(ledger)
    return record


def execute(env_file):
    plan = run.read_json(OUT / "plan.json")
    payloads = validate(plan)  # All cells preflight before any paid call.
    config = run.load_config(env_file)
    if config.get("VLM_MODEL") != MODEL or config.get("VLM_API_URL") != ENDPOINT:
        raise ValueError("Configuration differs from frozen Beijing experiment")
    key = config.get("VLM_API_KEY") or config.get("DASHSCOPE_API_KEY")
    if not key or key.startswith(("YOUR_", "<")):
        raise ValueError("Missing local key")
    ledger_path = OUT / "ledger.json"
    with (OUT / ".experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = run.read_json(ledger_path) if ledger_path.exists() else new_ledger(plan)
        if ledger["plan_sha256"] != digest(plan):
            raise ValueError("Frozen plan differs from ledger")
        save = lambda obj: atomic_json(ledger_path, obj)
        save(ledger)
        for cell in plan["cells"]:
            case = plan["cases"][cell["number"] - 1]
            record = execute_cell(ledger, cell["cell_id"], case, payloads[cell["cell_id"]], key,
                                  save, max_new=plan["max_new_attempts"])
            print(json.dumps({k: record.get(k) for k in
                              ("cell_id", "status", "pred", "normalized_em", "reused", "elapsed_seconds", "usage")}, ensure_ascii=False), flush=True)
        atomic_json(OUT / "calls.json", list(ledger["records"].values()))


def summarize():
    plan = run.read_json(OUT / "plan.json")
    ledger = run.read_json(OUT / "ledger.json")
    if ledger["plan_sha256"] != digest(plan):
        raise ValueError("Frozen plan differs from ledger")
    reviews_path = OUT / "reviews.json"
    reviews = run.read_json(reviews_path) if reviews_path.exists() else {}
    rows, calls = [], []
    for case in plan["cases"]:
        row = dict(number=case["number"], sample_id=case["sample_id"], qid=case["qid"],
                   scene_id=case["scene_id"], category=case["category"], question=case["prompt"],
                   references=case["ref_captions"], pilot_anchor=case["pilot_anchor"],
                   review=reviews.get(str(case["qid"]), {}))
        for arm in ("A", "B"):
            r = copy.deepcopy(ledger["records"][f'Q{case["number"]:02d}_{arm}'])
            usage = r.get("usage") or {}
            details = usage.get("prompt_tokens_details") or {}
            r.update(prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                     total_tokens=usage.get("total_tokens"), image_tokens=details.get("image_tokens"),
                     text_tokens=details.get("text_tokens"), cached_tokens=details.get("cached_tokens"))
            r["estimated_cny"] = ((r["prompt_tokens"] + 10 * r["completion_tokens"]) / 1e6
                                  if r["prompt_tokens"] is not None and r["completion_tokens"] is not None else None)
            r["new_estimated_cny"] = 0.0 if r["reused"] else r["estimated_cny"]
            row[arm] = r
            calls.append(dict(r, qid=case["qid"], scene_id=case["scene_id"], category=case["category"]))
        a, b = row["A"], row["B"]
        row["outcome"] = ("improved" if b["normalized_em"] > a["normalized_em"] else
                          "worsened" if b["normalized_em"] < a["normalized_em"] else
                          "both_correct" if a["normalized_em"] == 1 else "both_incorrect") if a["status"] == b["status"] == "ok" else "incomplete"
        for metric in ("prompt_tokens", "completion_tokens", "total_tokens", "image_tokens", "text_tokens", "elapsed_seconds", "estimated_cny"):
            row["delta_" + metric] = b[metric] - a[metric] if b.get(metric) is not None and a.get(metric) is not None else None
        rows.append(row)
    stats = {arm: {"valid": sum(r[arm]["status"] == "ok" for r in rows),
                   "correct": sum(r[arm]["normalized_em"] == 1 for r in rows),
                   "nominal_cny": sum(r[arm]["estimated_cny"] or 0 for r in rows)} for arm in ("A", "B")}
    stats.update({outcome: sum(r["outcome"] == outcome for r in rows) for outcome in
                  ("improved", "worsened", "both_correct", "both_incorrect", "incomplete")})
    stats.update(new_api_attempts=sum(r["new_api_attempt"] for r in calls), reused=sum(r["reused"] for r in calls),
                 new_nominal_cny=sum(r["new_estimated_cny"] or 0 for r in calls),
                 missing_usage_calls=sum(r["estimated_cny"] is None for r in calls))
    result = {"generated_at": now(), "plan_sha256": digest(plan), "pricing": plan["pricing"],
              "protocol": plan["protocol"], "selection": plan["selection"], "generation": plan["generation"],
              "model": MODEL, "scoring_version": run.SCORING_VERSION, "rows": rows, "calls": calls, "summary": stats}
    atomic_json(OUT / "comparison.json", result)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["freeze", "run", "summarize"])
    parser.add_argument("--env-file", default=str(ROOT / ".env.mainland"))
    args = parser.parse_args()
    {"freeze": freeze, "run": lambda: execute(args.env_file), "summarize": summarize}[args.command]()
