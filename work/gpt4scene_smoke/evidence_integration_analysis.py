#!/usr/bin/env python3
"""Score the new A/C/D study only after all inference cells are terminal."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import run
import keyframe_experiment as k
import keyframe_analysis as resources
import count_scoring_v2 as counts

ARMS = ("A", "C", "D")


def terminal_gate(manifest, plan, ledger):
    cases = manifest["cases"]
    if len(cases) != 20 or len({c["sample_id"] for c in cases}) != 20:
        raise ValueError("need20_distinct_frozen_cases")
    expected = {c["case_id"] + "_" + a for c in cases for a in ARMS}
    if set(ledger["records"]) != expected:
        raise ValueError("planned_cells_do_not_match_ledger")
    for cell, record in ledger["records"].items():
        if record["status"] not in resources.TERMINAL_STATUSES:
            raise ValueError("inference_not_finished_reference_unopened:" + cell)
        if type(record.get("api_called")) is not bool:
            raise ValueError("explicit_api_called_required")
        if record["status"] == "blocked_initial" and record["api_called"]:
            raise ValueError("blocked_cell_cannot_be_called")
        if record["status"] != "blocked_initial" and not record["api_called"]:
            raise ValueError("called_status_requires_api_attempt")
    if ledger["plan_sha256"] != k.digest(plan):
        raise ValueError("frozen_plan_hash_mismatch")
    if plan["scoring_version"] != counts.SCORING_VERSION:
        raise ValueError("frozen_scoring_version_mismatch")
    return True


def scored_record(record, references, price):
    score = counts.score_count(record.get("answer"), references, status=record["status"])
    parsed = record.get("parsed") or {}
    return {"status": record["status"], "answer": record.get("answer"),
            "correct": score["correct"], "canonical_answer": score["canonical_answer"],
            "answer_status": score["answer_status"],
            "resources": resources.record_cost(record, price),
            "parsed": parsed, "request_id": record.get("request_id"),
            "metadata_valid": parsed.get("metadata_valid"),
            "metadata_issues": parsed.get("metadata_issues", []),
            "policy_valid": parsed.get("policy_valid"),
            "policy_violations": parsed.get("policy_violations", [])}


def pair(rows, old, new):
    output = resources._pair_summary(rows, old, new)
    n_correct = sum(r[old]["correct"] for r in rows)
    output["initial_correct_denominator"] = n_correct
    output["harmful_revision_rate"] = output["regressed"] / n_correct if n_correct else None
    output["answers_changed"] = sum(r[old]["answer"] != r[new]["answer"] for r in rows)
    return output


def analyse(manifest, plan, ledger, annotations):
    terminal_gate(manifest, plan, ledger)
    price = resources._pricing(plan)
    rows = []
    for case in manifest["cases"]:
        source = annotations[case["annotation_index"]]
        if any(source[key] != case[key] for key in ("qid", "scene_id", "prompt")):
            raise ValueError("frozen_question_reference_mismatch")
        references = source["ref_captions"]
        reference_info = counts.reference_counts(references)
        row = {**case, "reference_answers": references, "reference_info": reference_info}
        for arm in ARMS:
            row[arm] = scored_record(ledger["records"][case["case_id"] + "_" + arm], references, price)
        row["pipelines"] = {"A+" + arm: resources.aggregate_resources(row[a]["resources"] for a in ("A", arm))
                            for arm in ("C", "D")}
        rows.append(row)
    groups = {"all20": rows, **{name: [r for r in rows if r["reference_info"]["reference_stratum"] == name]
                                for name in ("consistent", "conflicting", "unscorable")}}
    strata = {}
    for name, subset in groups.items():
        strata[name] = {"denominator": len(subset), "case_ids": [r["case_id"] for r in subset],
                        "arms": {a: {"correct": sum(r[a]["correct"] for r in subset),
                                     "accuracy": sum(r[a]["correct"] for r in subset) / len(subset) if subset else None}
                                 for a in ARMS},
                        "paired": {f"{new}_vs_{old}": pair(subset, old, new)
                                   for old, new in (("A", "C"), ("A", "D"), ("C", "D"))}}
    summaries = {}
    for arm in ARMS:
        cells = [r[arm] for r in rows]
        summaries[arm] = {**strata["all20"]["arms"][arm], "denominator": len(rows),
                          "unknown": sum(r["answer_status"] == "unknown" for r in cells),
                          "invalid_output": sum(r["status"] in resources.INVALID_STATUSES or (r["status"] == "ok" and r["answer_status"] == "invalid_output") for r in cells),
                          "request_failed": sum(r["status"] in resources.REQUEST_FAILURE_STATUSES for r in cells),
                          "blocked": sum(not r["resources"]["api_called"] for r in cells),
                          "status_counts": dict(Counter(r["status"] for r in cells)),
                          "resources": resources.aggregate_resources(r["resources"] for r in cells)}
    dcells = [r["D"] for r in rows if r["D"]["status"] == "ok"]
    audit = {"usable_D_outputs": len(dcells),
             "metadata_valid": sum(r["metadata_valid"] is True for r in dcells),
             "metadata_invalid": sum(r["metadata_valid"] is not True for r in dcells),
             "declared_policy_violations": sum(bool(r["policy_violations"]) for r in dcells),
             "decreases": sum(r["parsed"].get("numeric_decrease") is True for r in dcells),
             "decrease_case_ids": [r["case_id"] for r in rows if r["D"]["parsed"].get("numeric_decrease")],
             "metadata_issue_counts": dict(Counter(x for r in dcells for x in r["metadata_issues"])),
             "policy_violation_counts": dict(Counter(x for r in dcells for x in r["policy_violations"])),
             "visual_truth_verified": False, "fallback_applied": False,
             "note": "Audits test declarations and consistency only; valid answers remain scored when audit fails."}
    return {"experiment": "evidence_integration20", "generated_at": k.now(),
            "model": plan["model"], "generation": plan["generation"], "question_count": len(rows),
            "scene_count": len(manifest["scenes"]), "scoring_version": counts.SCORING_VERSION,
            "reference_policy": plan["reference_policy"], "metadata_policy": plan["metadata_policy"],
            "arms": summaries, "reference_strata": strata,
            "paired_changes": strata["all20"]["paired"], "D_declaration_audit": audit,
            "pricing": price, "full_pipelines": {"A+" + a: resources.aggregate_resources(r[b]["resources"] for r in rows for b in ("A", a)) for a in ("C", "D")},
            "actual_experiment_resources": resources.aggregate_resources(r[a]["resources"] for r in rows for a in ARMS),
            "partial_parse_reference_case_ids": [r["case_id"] for r in rows if r["reference_info"]["partial_parse"]],
            "rows": rows, "limits": plan["limitations"]}


def fmt(value, digits=4):
    return "未知" if value is None else f"{value:.{digits}f}"


def render(report):
    lines = ["全局证据整合复核：新20题/10场景，A共享初答、C原复核、D新复核", "评分：" + report["scoring_version"],
             "C/D初答、选帧、图像、模型和256输出上限相同；比较提示及简短结构化输出这一整套方法。",
             "总分母20；UNKNOWN/请求失败/无有效答案均计错，不回退初答。参考数量冲突保留在主结果并单列。", "",
             "组别 | 正确/20 | 准确率 | UNKNOWN | 无效输出 | 请求失败 | 阻塞"]
    for arm in ARMS:
        x = report["arms"][arm]
        lines.append(f"{arm} | {x['correct']}/20 | {x['accuracy']:.1%} | {x['unknown']} | {x['invalid_output']} | {x['request_failed']} | {x['blocked']}")
    lines += ["", "配对变化："]
    for name, x in report["paired_changes"].items():
        rate = fmt(x["harmful_revision_rate"] * 100, 1) + "%" if x["harmful_revision_rate"] is not None else "不适用"
        lines.append(f"{name}：纠正{x['corrected']}，改错{x['regressed']}；答案改变{x['answers_changed']}；初始正确{x['initial_correct_denominator']}题中的破坏比例{rate}。")
    lines += ["", "参考数量分层（预先固定；不按模型结果筛题）："]
    for name in ("consistent", "conflicting", "unscorable"):
        x = report["reference_strata"][name]
        lines.append(name + f"，N={x['denominator']}，题号={x['case_ids']}，" + "；".join(f"{a}:{x['arms'][a]['correct']}/{x['denominator']}" for a in ARMS))
    lines += ["部分参考不可解析题号：" + str(report["partial_parse_reference_case_ids"]), "", "逐题对照：", "题号 | 场景 | 参考数量 | 分层 | A | C | D | A选帧 | D声明检查"]
    for row in report["rows"]:
        cells = [str(row[a]["answer"]) + (" ✓" if row[a]["correct"] else " ×") + " [" + row[a]["status"] + "]" for a in ARMS]
        dp = row["D"]["parsed"]
        lines.append(f"{row['case_id']} | {row['scene_id']} | {row['reference_info']['counts']} | {row['reference_info']['reference_stratum']} | " + " | ".join(cells) + f" | {row['A']['parsed'].get('selected_frame_ids')} | metadata={dp.get('metadata_valid')}, policy={dp.get('policy_valid')}")
    lines += ["", "D声明检查（不是视觉真值认证）：", json.dumps(report["D_declaration_audit"], ensure_ascii=False), "", "完整流程资源：", "流程 | 调用数 | tokens | 累计请求秒数 | 估算元"]
    usage = {"A": report["arms"]["A"]["resources"], **report["full_pipelines"], "实际A+C+D": report["actual_experiment_resources"]}
    for label, x in usage.items():
        lines.append(f"{label} | {x['api_calls']} | {x['total_tokens']} | {fmt(x['elapsed_seconds'],3)} | {fmt(x['estimated_cost'],6)}")
    lines += ["A+C和A+D各含一次A；实际A+C+D只将A计一次。费用为未缓存目录价估算，不是账单。", "", "逐题完整流程：", "题号 | A+C tokens | A+C 秒 | A+C 元 | A+D tokens | A+D 秒 | A+D 元"]
    for row in report["rows"]:
        x = [row["case_id"]]
        for arm in ("C", "D"):
            u = row["pipelines"]["A+" + arm]
            x += [str(u["total_tokens"]), fmt(u["elapsed_seconds"],3), fmt(u["estimated_cost"],6)]
        lines.append(" | ".join(x))
    lines += ["", "字段通过或理由符合规则不能证明视觉判断正确。20题仅供探索，需更多新场景确认。"]
    return "\n".join(lines) + "\n"


def score(out):
    out = Path(out)
    plan = run.read_json(out / "plan.json")
    manifest = run.read_json(plan["manifest_path"])
    ledger = run.read_json(out / "ledger.json")
    terminal_gate(manifest, plan, ledger)  # Before reference file access.
    if k.file_hash(plan["manifest_path"]) != plan["manifest_sha256"]:
        raise ValueError("frozen_manifest_changed")
    ref_bytes = Path(plan["reference_source_path"]).read_bytes()
    if hashlib.sha256(ref_bytes).hexdigest() != plan["reference_source_sha256"]:
        raise ValueError("frozen_reference_source_changed")
    report = analyse(manifest, plan, ledger, json.loads(ref_bytes))
    report["input_hashes"] = {"plan_sha256": k.file_hash(out / "plan.json"), "ledger_sha256": k.file_hash(out / "ledger.json"), "manifest_sha256": plan["manifest_sha256"], "reference_source_sha256": plan["reference_source_sha256"]}
    k.atomic_json(out / "comparison.json", report)
    (out / "paired_results.txt").write_text(render(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=run.ROOT / "results/evidence_integration20")
    report = score(parser.parse_args().out)
    print(json.dumps({"accuracy": {a: report['arms'][a]['accuracy'] for a in ARMS}, "paired": report['paired_changes'], "actual": report['actual_experiment_resources']}, ensure_ascii=False))
