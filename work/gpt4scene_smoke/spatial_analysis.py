#!/usr/bin/env python3
"""Score spatial40 only after every cell is terminal; rules decided before labels."""
import argparse
from collections import Counter
import hashlib
from math import comb
import json
from pathlib import Path

import run
import keyframe_experiment as k
import keyframe_analysis as resources
import spatial_assets as assets
import spatial_scoring as scoring

ARMS = ("A", "R", "S")
N = assets.QUESTIONS
RULES = ("keep_A", "take_R", "take_S", "S_valid")
PRIMARY = {"H1": "take_R", "H2": "take_S"}


def terminal_gate(manifest, plan, ledger):
    expected = {c["case_id"] + "_" + a for c in manifest["cases"] for a in ARMS}
    if len(manifest["cases"]) != N or set(ledger["records"]) != expected:
        raise ValueError("planned_cells_do_not_match_ledger")
    for cell, record in ledger["records"].items():
        if record["status"] not in resources.TERMINAL_STATUSES:
            raise ValueError("inference_not_finished_reference_unopened:" + cell)
    if ledger["plan_sha256"] != k.digest(plan):
        raise ValueError("frozen_plan_hash_mismatch")
    if plan["scoring_version"] != scoring.SCORING_VERSION:
        raise ValueError("frozen_scoring_version_mismatch")
    return True


def select(rule, a, r, s):
    """Runtime-only decision; no ID, scene or reference input."""
    if rule == "keep_A":
        src = a
    elif rule == "take_R":
        src = r
    elif rule == "take_S":
        src = s
    elif rule == "S_valid":
        parsed = s.get("parsed") if isinstance(s.get("parsed"), dict) else {}
        use = s.get("status") == "ok" and parsed.get("answer_changed") and parsed.get("metadata_valid") is True
        src = s if use else a
    else:
        raise ValueError("unknown_rule")
    return {"selected_from": {id(a): "A", id(r): "R", id(s): "S"}[id(src)],
            "answer": src.get("answer"), "status": src.get("status", "missing")}


def decisions(manifest, ledger):
    out = {}
    for case in manifest["cases"]:
        a, r, s = (ledger["records"][f"{case['case_id']}_{arm}"] for arm in ARMS)
        out[case["case_id"]] = {rule: select(rule, a, r, s) for rule in RULES}
    return out


def sign_test(fixed, broke):
    n = fixed + broke
    if n == 0:
        return None
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(fixed, broke) + 1)) / 2 ** n)


def paired(rows, base, new, metric):
    c = Counter((r[base][metric], r[new][metric]) for r in rows)
    fixed, broke = c[(False, True)], c[(True, False)]
    return {"fixed": fixed, "broke": broke, "net": fixed - broke,
            "fixed_case_ids": [r["case_id"] for r in rows if not r[base][metric] and r[new][metric]],
            "broke_case_ids": [r["case_id"] for r in rows if r[base][metric] and not r[new][metric]],
            "sign_test_two_sided_p": sign_test(fixed, broke)}


def analyse(manifest, plan, ledger, annotations, chosen):
    terminal_gate(manifest, plan, ledger)
    price = resources._pricing(plan)
    rows = []
    for case in manifest["cases"]:
        source = annotations[case["annotation_index"]]
        if any(source[key] != case[key] for key in ("qid", "scene_id", "prompt")):
            raise ValueError("frozen_question_reference_mismatch")
        refs = source["ref_captions"]
        row = {"case_id": case["case_id"], "scene_id": case["scene_id"], "prompt": case["prompt"],
               "relation_group": case["relation_group"], "reference_answers": refs}
        for arm in ARMS:
            rec = ledger["records"][f"{case['case_id']}_{arm}"]
            row[arm] = {"status": rec["status"], "answer": rec.get("answer"),
                        **scoring.score(rec.get("answer"), refs, rec["status"]),
                        "attempts": len(rec.get("attempts", [])),
                        "parsed": rec.get("parsed") or {},
                        "resources": resources.record_cost({**rec, "api_called": rec.get("api_called", False)}, price)}
        for rule, d in chosen[case["case_id"]].items():
            row["rule_" + rule] = {**d, **scoring.score(d["answer"], refs, d["status"])}
        rows.append(row)
    keys = {**{a: a for a in ARMS}, **{"rule_" + r: "rule_" + r for r in RULES}}
    def tally(subset, metric):
        return {name: sum(r[key][metric] for r in subset) for name, key in keys.items()}
    groups = {"all": rows, **{g: [r for r in rows if r["relation_group"] == g] for g in ("left_right", "other_relation")},
              "all_three_returned": [r for r in rows if all(r[a]["status"] == "ok" for a in ARMS)]}
    by_group = {g: {"n": len(sub), "lenient": tally(sub, "lenient"), "strict": tally(sub, "strict")} for g, sub in groups.items()}
    comparisons = {f"{rule}_vs_keep_A": {m: paired(rows, "rule_keep_A", "rule_" + rule, m) for m in ("lenient", "strict")}
                   for rule in RULES if rule != "keep_A"}
    comparisons["S_vs_R"] = {m: paired(rows, "R", "S", m) for m in ("lenient", "strict")}
    status = {a: dict(Counter(r[a]["status"] for r in rows)) for a in ARMS}
    retries = sum(max(0, r[a]["attempts"] - 1) for r in rows for a in ARMS)
    s_ok = [r["S"]["parsed"] for r in rows if r["S"]["status"] == "ok"]
    s_audit = {"usable_S": len(s_ok), "metadata_valid": sum(p.get("metadata_valid") is True for p in s_ok),
               "issue_counts": dict(Counter(i for p in s_ok for i in p.get("metadata_issues", []))),
               "visual_truth_verified": False}
    changes = {arm: sum(r[arm]["status"] == "ok" and r[arm]["parsed"].get("answer_changed") is True for r in rows) for arm in ("R", "S")}
    h1, h2 = comparisons["take_R_vs_keep_A"]["lenient"], comparisons["take_S_vs_keep_A"]["lenient"]
    verdict = {"H1_rule": PRIMARY["H1"], "H1_supported": h1["net"] > 0,
               "H2_rule": PRIMARY["H2"], "H2_supported": h2["net"] > 0,
               "criteria": "Fixed in PREREGISTRATION.txt; lenient score primary; descriptive, not powered for significance."}
    return {"experiment": assets.EXPERIMENT, "generated_at": k.now(), "model": plan["model"],
            "scoring_version": scoring.SCORING_VERSION, "question_count": N, "by_group": by_group,
            "comparisons": comparisons, "verdict": verdict, "status_counts": status,
            "transport_retries_used": retries, "answers_changed": changes, "S_audit": s_audit,
            "actual_resources": resources.aggregate_resources(r[a]["resources"] for r in rows for a in ARMS),
            "rows": rows}


def render(report):
    g = report["by_group"]
    L = [f"spatial40：非计数空间关系题，{report['question_count']}题 / 20个新场景（模型 {report['model']}）",
         "主评分：宽松短语匹配（" + report["scoring_version"] + "）；同时报告严格精确匹配。分母固定，UNKNOWN/失败/阻塞计错。", "",
         "一、各组正确数（宽松 / 严格）", "组 | 全部40 | 左右关系 | 其他关系"]
    for name in ("A", "R", "S", "rule_S_valid"):
        L.append(f"{name} | {g['all']['lenient'][name]} / {g['all']['strict'][name]} | "
                 f"{g['left_right']['lenient'][name]}/{g['left_right']['n']} | {g['other_relation']['lenient'][name]}/{g['other_relation']['n']}")
    L += ["", "二、相对初答A（宽松评分）", "比较 | 纠正 | 改错 | 净 | 符号检验p"]
    for name, x in report["comparisons"].items():
        v = x["lenient"]
        p = "—" if v["sign_test_two_sided_p"] is None else f"{v['sign_test_two_sided_p']:.3f}"
        L.append(f"{name} | {v['fixed']} | {v['broke']} | {v['net']:+d} | {p}")
    v = report["verdict"]
    L += ["", "三、预注册假设判定",
          f"H1（普通复核 R 相对 A 净增>0）：{'支持' if v['H1_supported'] else '不支持'}",
          f"H2（结构化空间复核 S 相对 A 净增>0）：{'支持' if v['H2_supported'] else '不支持'}",
          "", "四、运行情况", "状态：" + json.dumps(report["status_counts"], ensure_ascii=False),
          f"网络重试使用次数：{report['transport_retries_used']}；答案改变次数：{report['answers_changed']}",
          "三组都成功返回的子集（事后稳健性）：" + json.dumps(g["all_three_returned"], ensure_ascii=False),
          "S 声明检查（不是视觉真值）：" + json.dumps(report["S_audit"], ensure_ascii=False),
          "", "五、逐题", "题号 | 关系 | 参考 | A | R | S"]
    for r in report["rows"]:
        cell = lambda a: f"{r[a]['answer']}{'✓' if r[a]['lenient'] else '×'}"
        L.append(f"{r['case_id']} | {r['relation_group']} | {r['reference_answers']} | {cell('A')} | {cell('R')} | {cell('S')}")
    res = report["actual_resources"]
    L += ["", f"资源：{res['api_calls']}个调用单元，已知 {res['known_total_tokens']} tokens，已知估算 {res['known_estimated_cost']:.6f} 元（目录价，非账单）。",
          "宽松匹配是自动规则，可能把部分正确的短语判对或判错；40题探索样本，同场景两题相关。"]
    return "\n".join(L) + "\n"


def score(out):
    out = Path(out)
    plan = run.read_json(out / "plan.json")
    manifest = run.read_json(plan["manifest_path"])
    ledger = run.read_json(out / "ledger.json")
    terminal_gate(manifest, plan, ledger)
    chosen = decisions(manifest, ledger)
    k.atomic_json(out / "decisions.json", {"written_before_reference_access": True, "decisions": chosen})
    ref_bytes = Path(plan["reference_source_path"]).read_bytes()
    if hashlib.sha256(ref_bytes).hexdigest() != plan["reference_source_sha256"]:
        raise ValueError("frozen_reference_source_changed")
    report = analyse(manifest, plan, ledger, json.loads(ref_bytes), chosen)
    report["input_hashes"] = {"plan": k.file_hash(out / "plan.json"), "ledger": k.file_hash(out / "ledger.json"),
                              "decisions": k.file_hash(out / "decisions.json"), "preregistration": plan["preregistration_sha256"]}
    k.atomic_json(out / "comparison.json", report)
    (out / "paired_results.txt").write_text(render(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=run.ROOT / "results" / assets.EXPERIMENT)
    report = score(parser.parse_args().out)
    print(json.dumps({"lenient": report["by_group"]["all"]["lenient"], "verdict": report["verdict"]}, ensure_ascii=False))
