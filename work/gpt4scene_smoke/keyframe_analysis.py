#!/usr/bin/env python3
"""Post-inference analysis for the frozen keyframe A/B/C pilot.

The reference annotation is opened only after every planned inference cell has a
terminal record. This module never reads model credentials or calls a network.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

import run


ARMS = ("A", "B", "C")
TERMINAL_STATUSES = frozenset({
    "ok", "invalid_output", "http_error", "transport_error", "blocked_initial",
    "invalid_json_response", "response_parse_error", "invalid_or_truncated_response",
})
INVALID_STATUSES = frozenset({
    "invalid_output", "invalid_json_response", "response_parse_error",
    "invalid_or_truncated_response",
})
REQUEST_FAILURE_STATUSES = frozenset({"http_error", "transport_error"})
FORBIDDEN_CASE_FIELDS = frozenset({
    "answers", "answer", "ref_captions", "references", "reference_answer", "obj_id",
})


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _token_number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _check_input_hash(expected, path, value, label):
    if not isinstance(expected, str) or not expected:
        raise ValueError(f"Missing frozen {label} SHA256")
    actual = _file_sha256(path)
    # Driver uses compact canonical JSON. Accept the older spaced form only for
    # compatibility with synthetic/local artifacts; record raw bytes in reports.
    legacy = hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if expected not in {actual, _canonical_sha256(value), legacy}:
        raise ValueError(f"Frozen {label} SHA256 mismatch")
    return actual


def _reference_hash(manifest, plan):
    for source in (plan, manifest):
        for key in ("reference_source_sha256", "annotation_source_sha256"):
            if source.get(key):
                return source[key]
        for key in ("annotation_source", "reference_source", "annotation"):
            if isinstance(source.get(key), dict) and source[key].get("sha256"):
                return source[key]["sha256"]
    raise ValueError("Missing frozen reference source SHA256; do not infer it after inference")


def validate_terminal_inputs(manifest, plan, ledger):
    """Validate inference completion without loading any reference annotation."""
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Inference manifest has no cases")
    expected_count = plan.get("question_count", 20)
    if len(cases) != expected_count:
        raise ValueError(f"Expected {expected_count} questions, found {len(cases)}")
    identifiers = [case.get("case_id") for case in cases]
    if any(not isinstance(i, str) or not i for i in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError("Case identifiers must be nonempty and unique")
    samples = [(case.get("scene_id"), case.get("qid")) for case in cases]
    if len(set(samples)) != len(samples):
        raise ValueError("Repeated public question in inference manifest")
    for case in cases:
        if FORBIDDEN_CASE_FIELDS.intersection(case):
            raise ValueError("Reference fields present in inference manifest")
        if case.get("dataset") != "scanqa":
            raise ValueError("Only the frozen ScanQA pilot is supported")
        if not isinstance(case.get("annotation_index"), int) or isinstance(case.get("annotation_index"), bool):
            raise ValueError("Each case needs its frozen annotation index")
    expected = {f"{case_id}_{arm}" for case_id in identifiers for arm in ARMS}
    records = ledger.get("records")
    if not isinstance(records, dict) or set(records) != expected:
        raise ValueError("Ledger cells differ from the complete planned A/B/C set")
    unfinished = [key for key, record in records.items()
                  if not isinstance(record, dict) or record.get("status") not in TERMINAL_STATUSES]
    if unfinished:
        raise ValueError("Inference not terminal; reference remains unopened: " + ", ".join(sorted(unfinished)))
    for key, record in records.items():
        if not isinstance(record.get("api_called"), bool):
            raise ValueError(f"{key}: api_called must explicitly be true or false")
        if record["status"] == "blocked_initial" and record["api_called"]:
            raise ValueError(f"{key}: blocked_initial cannot represent an API call")
        if record["status"] in ({"ok"} | INVALID_STATUSES | REQUEST_FAILURE_STATUSES) and not record["api_called"]:
            raise ValueError(f"{key}: called status without api_called=true")
    return expected


def _pricing(plan):
    price = plan.get("pricing") or {}
    input_price, output_price = price.get("input_per_million"), price.get("output_per_million")
    return {
        **price,
        "usable": _number(input_price) and _number(output_price),
        "estimate_basis": "Frozen uncached list rates applied to reported prompt/completion tokens; not an invoice; missing usage remains unknown.",
    }


def record_cost(record, pricing):
    """Keep missing metering unknown, including requests that may have failed."""
    called = record["api_called"]
    usage = record.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    tokens_complete = _token_number(prompt) and _token_number(completion)
    total_reported = usage.get("total_tokens")
    elapsed = record.get("elapsed_seconds")
    if not called:
        prompt, completion, total = 0, 0, 0
        tokens_complete = True
        elapsed = 0.0
        cost = 0.0
    else:
        total = total_reported if _token_number(total_reported) else (prompt + completion if tokens_complete else None)
        rates = pricing
        tiers = pricing.get("tiers")
        if isinstance(tiers, list) and tiers:
            candidates = [tier for tier in tiers if isinstance(tier, dict)
                          and _number(tier.get("max_input_tokens"))
                          and _number(tier.get("input_per_million"))
                          and _number(tier.get("output_per_million"))]
            rates = next((tier for tier in sorted(candidates, key=lambda t: t["max_input_tokens"])
                          if tokens_complete and prompt <= tier["max_input_tokens"]), {})
        input_limit = rates.get("max_input_tokens")
        applicable = bool(rates) and (not _number(input_limit) or (tokens_complete and prompt <= input_limit))
        cost = ((prompt * rates["input_per_million"] + completion * rates["output_per_million"]) / 1_000_000
                if tokens_complete and pricing.get("usable") and applicable else None)
        elapsed = float(elapsed) if _number(elapsed) else None
    return {
        "api_called": called,
        "prompt_tokens": prompt if _token_number(prompt) else None,
        "completion_tokens": completion if _token_number(completion) else None,
        "total_tokens": total,
        "reported_total_tokens": total_reported if _token_number(total_reported) else None,
        "image_tokens": details.get("image_tokens") if _token_number(details.get("image_tokens")) else None,
        "cached_tokens": details.get("cached_tokens") if _token_number(details.get("cached_tokens")) else None,
        "usage_complete": tokens_complete,
        "elapsed_seconds": elapsed,
        "estimated_cost": cost,
        "cost_known": cost is not None,
    }


def aggregate_resources(resources):
    resources = list(resources)
    fields = ("prompt_tokens", "completion_tokens", "total_tokens", "elapsed_seconds", "estimated_cost")
    totals = {field: sum(row[field] for row in resources) if all(row[field] is not None for row in resources) else None
              for field in fields}
    return {
        "records": len(resources), "api_calls": sum(row["api_called"] for row in resources),
        **totals,
        "known_prompt_tokens": sum(row["prompt_tokens"] or 0 for row in resources),
        "known_completion_tokens": sum(row["completion_tokens"] or 0 for row in resources),
        "known_total_tokens": sum(row["total_tokens"] or 0 for row in resources),
        "known_elapsed_seconds": sum(row["elapsed_seconds"] or 0 for row in resources),
        "known_estimated_cost": sum(row["estimated_cost"] or 0 for row in resources),
        "called_records_with_missing_usage": sum(row["api_called"] and not row["usage_complete"] for row in resources),
        "called_records_with_unknown_cost": sum(row["api_called"] and not row["cost_known"] for row in resources),
        "called_records_with_missing_elapsed": sum(row["api_called"] and row["elapsed_seconds"] is None for row in resources),
    }


def _score_record(record, references, pricing):
    answer = record.get("answer")
    answer_valid = isinstance(answer, str) and bool(re.fullmatch(r"(?:0|[1-9][0-9]*|UNKNOWN)", answer))
    usable = record["status"] == "ok" and answer_valid
    unknown = usable and answer == "UNKNOWN"
    result = run.score_answer(answer if usable and not unknown else "", references)
    return {
        "status": record["status"], "answer": answer, "usable_output": usable,
        "unknown": unknown,
        "invalid_output": record["status"] in INVALID_STATUSES or (record["status"] == "ok" and not answer_valid),
        "request_failed": record["status"] in REQUEST_FAILURE_STATUSES,
        "blocked_or_unattempted": not record["api_called"],
        "correct": bool(result["normalized_em"]), "normalized_em": result["normalized_em"],
        "pred_normalized": result["pred_normalized"],
        "selected_frame_ids": (record.get("parsed") or {}).get("selected_frame_ids") if isinstance(record.get("parsed"), dict) else None,
        "check": (record.get("parsed") or {}).get("check") if isinstance(record.get("parsed"), dict) else None,
        "request_id": record.get("request_id"), "resources": record_cost(record, pricing),
        "selection_status": record.get("selection_status", (record.get("parsed") or {}).get("selection_status")
                                        if isinstance(record.get("parsed"), dict) else None),
    }


def _pair_summary(rows, initial, revised):
    cells = Counter((row[initial]["correct"], row[revised]["correct"]) for row in rows)
    return {
        "baseline": initial, "revised": revised, "denominator": len(rows),
        "corrected": cells[(False, True)], "regressed": cells[(True, False)],
        "both_correct": cells[(True, True)], "both_wrong": cells[(False, False)],
        "net_correct_change": cells[(False, True)] - cells[(True, False)],
        "corrected_case_ids": [row["case_id"] for row in rows if not row[initial]["correct"] and row[revised]["correct"]],
        "regressed_case_ids": [row["case_id"] for row in rows if row[initial]["correct"] and not row[revised]["correct"]],
    }


def analyze(manifest, plan, ledger, annotations, *, input_hashes=None):
    """Pure scorer; callers must validate terminal state before reference loading."""
    validate_terminal_inputs(manifest, plan, ledger)
    pricing = _pricing(plan)
    rows = []
    for case in manifest["cases"]:
        index = case["annotation_index"]
        if not 0 <= index < len(annotations):
            raise ValueError(f"{case['case_id']}: annotation index out of range")
        annotation = annotations[index]
        if annotation.get("scene_id") != case["scene_id"] or annotation.get("qid") != case["qid"]:
            raise ValueError(f"{case['case_id']}: frozen scene/qid/index do not match reference source")
        if annotation.get("prompt") != case["prompt"]:
            raise ValueError(f"{case['case_id']}: frozen question differs from reference source")
        references = annotation.get("ref_captions")
        if not isinstance(references, list) or not references or any(not isinstance(r, str) for r in references):
            raise ValueError(f"{case['case_id']}: invalid public reference answers")
        row = {key: case[key] for key in ("case_id", "sample_id", "dataset", "qid", "scene_id", "prompt", "annotation_index")}
        row["reference_answers"] = references
        for arm in ARMS:
            row[arm] = _score_record(ledger["records"][f"{case['case_id']}_{arm}"], references, pricing)
        row["pipelines"] = {f"A+{arm}": aggregate_resources(row[a]["resources"] for a in ("A", arm)) for arm in ("B", "C")}
        rows.append(row)
    summaries = {}
    for arm in ARMS:
        arm_rows = [row[arm] for row in rows]
        correct = sum(item["correct"] for item in arm_rows)
        summaries[arm] = {
            "correct": correct, "denominator": len(rows), "accuracy": correct / len(rows),
            "unknown": sum(item["unknown"] for item in arm_rows),
            "invalid_output": sum(item["invalid_output"] for item in arm_rows),
            "request_failed": sum(item["request_failed"] for item in arm_rows),
            "blocked_or_unattempted": sum(item["blocked_or_unattempted"] for item in arm_rows),
            "status_counts": dict(Counter(item["status"] for item in arm_rows)),
            "resources": aggregate_resources(item["resources"] for item in arm_rows),
        }
    return {
        "experiment": ledger.get("experiment", "keyframe20"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "question_count": len(rows), "scene_count": len({row["scene_id"] for row in rows}),
        "model": plan.get("model"), "endpoint": plan.get("endpoint"), "generation": plan.get("generation"),
        "scoring_version": run.SCORING_VERSION,
        "denominator_policy": "All frozen questions remain in every arm denominator; UNKNOWN, invalid output, blocked cells and request failures receive 0. No fallback from B/C to A.",
        "reference_access_policy": "Reference annotation opened only after all planned A/B/C inference records are terminal; not used in inference requests.",
        "input_hashes": input_hashes or {}, "pricing": pricing,
        "arms": summaries,
        "paired_changes": {f"{revised}_vs_{initial}": _pair_summary(rows, initial, revised)
                           for initial, revised in (("A", "B"), ("A", "C"), ("B", "C"))},
        "full_pipelines": {f"A+{arm}": aggregate_resources(row[a]["resources"] for row in rows for a in ("A", arm))
                           for arm in ("B", "C")},
        "actual_experiment_resources": aggregate_resources(row[a]["resources"] for row in rows for a in ARMS),
        "pipeline_accounting": "A+B and A+C each include their shared initial A exactly once. Actual experiment includes A+B+C once, not the sum of both pipeline totals.",
        "rows": rows,
        "limits": [
            "Small exploratory pilot used to choose the next method; no stable generalization claim from 20 questions.",
            "A jointly answers and selects frames. B/C branch from that same A; results estimate the full selection-and-review procedure, not isolated selection quality.",
            "Accuracy uses public reference exact match after the existing symmetric normalization; reference ambiguity can remain.",
            "Estimated cost is not an invoice. Cache discounts, missing usage and tier applicability are not silently guessed.",
        ],
    }


def _fmt_number(value, digits=4):
    return "未知" if value is None else f"{value:.{digits}f}"


def render_text(report):
    currency = report["pricing"].get("currency", "未指定币种")
    lines = [
        f"关键帧复核三条件实验：{report['question_count']} 题，{report['scene_count']} 个场景",
        f"模型：{report.get('model')}；评分：{report['scoring_version']}",
        "A＝拼图初答并选帧；B＝同一拼图再次检查；C＝同一拼图加所选清晰原图复核，原图来自相同帧。",
        "所有题保留在各组总分母；UNKNOWN、无效输出、未调用和请求失败均计错；不以 A 替代失败的 B/C。",
        "",
        "条件 | 正确/总数 | 准确率 | UNKNOWN | 无效输出 | 请求失败 | 阻塞未调用",
    ]
    for arm in ARMS:
        summary = report["arms"][arm]
        lines.append(f"{arm} | {summary['correct']}/{summary['denominator']} | {summary['accuracy']:.1%} | {summary['unknown']} | {summary['invalid_output']} | {summary['request_failed']} | {summary['blocked_or_unattempted']}")
    lines += ["", "配对变化（同一题；失败和 UNKNOWN 同样保留）："]
    for label, pair in report["paired_changes"].items():
        lines.append(f"{label}：纠正 {pair['corrected']}，改错 {pair['regressed']}，净变化 {pair['net_correct_change']:+d}。")
    lines += ["", "逐题结果（✓＝匹配参考答案，×＝未匹配；—＝无可用答案）：", "题号 | 场景 | 参考答案 | A | B | C | C 选帧"]
    for row in report["rows"]:
        cells = []
        for arm in ARMS:
            result = row[arm]
            value = result["answer"] if result["usable_output"] else "—"
            cells.append(f"{value} {'✓' if result['correct'] else '×'} [{result['status']}]")
        frames = row["A"].get("selected_frame_ids")
        lines.append(f"{row['case_id']} | {row['scene_id']} | {' / '.join(row['reference_answers'])} | {' | '.join(cells)} | {frames}")
    lines += ["", f"完整资源与估算费用（{currency}；未知费用不能解释为 0）：", "流程 | API 调用数 | 输入 tokens | 输出 tokens | 总 tokens | 累计请求秒数 | 估算费用 | 费用未知调用"]
    resources = {**report["full_pipelines"], "实际 A+B+C": report["actual_experiment_resources"]}
    for name, usage in resources.items():
        fields = [str(usage[k]) if usage[k] is not None else "未知" for k in ("prompt_tokens", "completion_tokens", "total_tokens")]
        lines.append(f"{name} | {usage['api_calls']} | {' | '.join(fields)} | {_fmt_number(usage['elapsed_seconds'], 3)} | {_fmt_number(usage['estimated_cost'], 6)} | {usage['called_records_with_unknown_cost']}")
    lines += [
        "A+B、A+C 各包含一次初答 A；实际总费用仅计算 A+B+C 各一次，不能把两条流程费用相加。",
        "耗时为请求耗时之和，不等同于并发运行时的墙钟时间。",
        "费用依据冻结的未缓存输入/输出单价和 API 返回 tokens；它是估算，不是账单。",
        "若存在缺失用量，JSON 另列已知部分的 tokens/费用，完整费用仍保持未知。",
        "",
        "逐题完整流程成本（A+B、A+C 都含初答）：",
        "题号 | A+B tokens | A+B 秒 | A+B 费用 | A+C tokens | A+C 秒 | A+C 费用",
    ]
    for row in report["rows"]:
        values = []
        for arm in ("B", "C"):
            usage = row["pipelines"][f"A+{arm}"]
            values.extend([str(usage["total_tokens"]) if usage["total_tokens"] is not None else "未知",
                           _fmt_number(usage["elapsed_seconds"], 3), _fmt_number(usage["estimated_cost"], 6)])
        lines.append(row["case_id"] + " | " + " | ".join(values))
    lines += ["", "限制：这批小规模新题用于选择下一步研究路线；最终仍需更多新场景确认。完整字段、状态、配对题号和冻结哈希见 comparison.json。"]
    return "\n".join(lines) + "\n"


def score_experiment(manifest_path, plan_path, ledger_path, reference_path, out_dir):
    manifest_path, plan_path, ledger_path, reference_path = map(Path, (manifest_path, plan_path, ledger_path, reference_path))
    manifest, plan, ledger = (_read_json(p) for p in (manifest_path, plan_path, ledger_path))
    # This gate deliberately precedes even reading/hashing the reference bytes.
    validate_terminal_inputs(manifest, plan, ledger)
    manifest_hash = _check_input_hash(plan.get("manifest_sha256"), manifest_path, manifest, "manifest")
    if ledger.get("plan_sha256"):
        _check_input_hash(ledger["plan_sha256"], plan_path, plan, "plan")
    expected_reference = _reference_hash(manifest, plan)
    reference_bytes = reference_path.read_bytes()
    actual_reference = hashlib.sha256(reference_bytes).hexdigest()
    if expected_reference != actual_reference:
        raise ValueError("Frozen reference source SHA256 mismatch")
    annotations = json.loads(reference_bytes)
    if not isinstance(annotations, list):
        raise ValueError("Public annotation source must be a list")
    report = analyze(manifest, plan, ledger, annotations, input_hashes={
        "manifest_sha256": manifest_hash, "plan_sha256": _file_sha256(plan_path),
        "ledger_sha256": _file_sha256(ledger_path), "reference_source_sha256": actual_reference,
    })
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "comparison.json", report)
    (out_dir / "paired_results.txt").write_text(render_text(report), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=run.ROOT / "data/annotation/scanqa_val.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = score_experiment(args.manifest, args.plan, args.ledger, args.reference, args.output)
    print(json.dumps({"question_count": report["question_count"], "scene_count": report["scene_count"],
                      "accuracy": {arm: report["arms"][arm]["accuracy"] for arm in ARMS},
                      "actual_api_calls": report["actual_experiment_resources"]["api_calls"],
                      "estimated_cost": report["actual_experiment_resources"]["estimated_cost"],
                      "currency": report["pricing"].get("currency"), "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
