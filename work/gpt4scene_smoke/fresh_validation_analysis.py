#!/usr/bin/env python3
"""Score fresh40 only after every inference cell is terminal.

Acceptance decisions are computed from runtime signals and written BEFORE
reference answers are opened; labels are joined afterwards. Rules and success
criteria are those fixed in PREREGISTRATION.txt.
"""
import argparse
from collections import Counter
import hashlib
from math import comb
import json
from pathlib import Path

import run
import keyframe_experiment as k
import keyframe_analysis as resources
import count_scoring_v2 as counts
import modification_acceptance as acceptance
import fresh_validation_assets as assets

ARMS = ("A", "D", "E")
N = assets.QUESTIONS
D_RULES = ("keep_A", "take_D", "policy", "increase_new_visible", "no_decrease_control")
E_RULES = ("take_E", "E_metadata", "E_increase_only", "DE_agree")
PRIMARY = {"H1": "increase_new_visible", "H2": "take_E"}


def terminal_gate(manifest, plan, ledger):
    cases = manifest["cases"]
    expected = {c["case_id"] + "_" + a for c in cases for a in ARMS}
    if len(cases) != N or set(ledger["records"]) != expected:
        raise ValueError("planned_cells_do_not_match_ledger")
    for cell, record in ledger["records"].items():
        if record["status"] not in resources.TERMINAL_STATUSES:
            raise ValueError("inference_not_finished_reference_unopened:" + cell)
        if record["status"] == "blocked_initial" and record["api_called"]:
            raise ValueError("blocked_cell_cannot_be_called")
    if ledger["plan_sha256"] != k.digest(plan):
        raise ValueError("frozen_plan_hash_mismatch")
    if plan["scoring_version"] != counts.SCORING_VERSION:
        raise ValueError("frozen_scoring_version_mismatch")
    return True


def _canon(record):
    return counts.parse_answer(record.get("answer"), record.get("status", "missing"))


def select_e(rule, a, d, e):
    """Runtime-only selector for E rules. No ID/scene/reference input."""
    aa, ee, dd = _canon(a), _canon(e), _canon(d)
    e_usable = ee["answer_status"] in {"ok", "unknown"}
    changed = e_usable and ((ee["canonical_answer"], ee["answer_status"])
                            != (aa["canonical_answer"], aa["answer_status"]))
    parsed = e.get("parsed") if isinstance(e.get("parsed"), dict) else {}
    if rule == "take_E":
        use = True
    elif not e_usable or not changed:
        use = False
    elif rule == "E_metadata":
        use = parsed.get("metadata_valid") is True
    elif rule == "E_increase_only":
        use = (aa["canonical_answer"] is not None and ee["canonical_answer"] is not None
               and ee["canonical_answer"] > aa["canonical_answer"])
    elif rule == "DE_agree":
        use = (ee["canonical_answer"] is not None and dd["canonical_answer"] == ee["canonical_answer"])
    else:
        raise ValueError("unknown_rule")
    src = e if use else a
    return {"selected_from": "E" if use else "A", "answer": src.get("answer"), "status": src.get("status", "missing"),
            "accepted_change": bool(use and changed)}


def decisions(manifest, ledger):
    out = {}
    for case in manifest["cases"]:
        cid = case["case_id"]
        a, d, e = (ledger["records"][f"{cid}_{arm}"] for arm in ARMS)
        signals = acceptance.extract_signals(a, {}, d)
        row = {rule: acceptance.select(rule, signals) for rule in D_RULES}
        row.update({rule: select_e(rule, a, d, e) for rule in E_RULES})
        out[cid] = row
    return out


def sign_test(corrected, regressed):
    n = corrected + regressed
    if n == 0:
        return None
    tail = sum(comb(n, i) for i in range(0, min(corrected, regressed) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired(rows, base_key, new_key):
    c = Counter((r[base_key], r[new_key]) for r in rows)
    corrected, regressed = c[(False, True)], c[(True, False)]
    return {"corrected": corrected, "regressed": regressed, "net": corrected - regressed,
            "both_correct": c[(True, True)], "both_wrong": c[(False, False)],
            "corrected_case_ids": [r["case_id"] for r in rows if not r[base_key] and r[new_key]],
            "regressed_case_ids": [r["case_id"] for r in rows if r[base_key] and not r[new_key]],
            "sign_test_two_sided_p": sign_test(corrected, regressed)}


def analyse(manifest, plan, ledger, annotations, chosen):
    terminal_gate(manifest, plan, ledger)
    price = resources._pricing(plan)
    rows = []
    for case in manifest["cases"]:
        source = annotations[case["annotation_index"]]
        if any(source[key] != case[key] for key in ("qid", "scene_id", "prompt")):
            raise ValueError("frozen_question_reference_mismatch")
        refs = source["ref_captions"]
        info = counts.reference_counts(refs)
        row = {"case_id": case["case_id"], "scene_id": case["scene_id"], "prompt": case["prompt"],
               "reference_answers": refs, "reference_info": info, "arms": {}, "rules": {}}
        for arm in ARMS:
            rec = ledger["records"][f"{case['case_id']}_{arm}"]
            score = counts.score_count(rec.get("answer"), refs, status=rec["status"])
            row["arms"][arm] = {"status": rec["status"], "answer": rec.get("answer"), "correct": score["correct"],
                                "canonical_answer": score["canonical_answer"], "answer_status": score["answer_status"],
                                "resources": resources.record_cost(rec, price), "parsed": rec.get("parsed") or {}}
        for rule, decision in chosen[case["case_id"]].items():
            score = counts.score_count(decision["answer"], refs, status=decision["status"])
            row["rules"][rule] = {**decision, "correct": score["correct"]}
        # Over/under-count of A relative to ALL parsed reference counts (only when unambiguous).
        a_num = row["arms"]["A"]["canonical_answer"]
        ref_counts = info.get("counts") or []
        row["A_error_type"] = ("correct" if row["arms"]["A"]["correct"] else
                               "overcount" if a_num is not None and ref_counts and a_num > max(ref_counts) else
                               "undercount" if a_num is not None and ref_counts and a_num < min(ref_counts) else "other")
        rows.append(row)

    flat = [{"case_id": r["case_id"], **{f"arm_{a}": r["arms"][a]["correct"] for a in ARMS},
             **{f"rule_{x}": r["rules"][x]["correct"] for x in (*D_RULES, *E_RULES)},
             "stratum": r["reference_info"]["reference_stratum"]} for r in rows]
    rules = {}
    for rule in (*D_RULES, *E_RULES):
        rules[rule] = {"correct": sum(f[f"rule_{rule}"] for f in flat),
                       "accepted_changes": sum(r["rules"][rule]["accepted_change"] for r in rows),
                       "vs_keep_A": paired(flat, "rule_keep_A", f"rule_{rule}")}
    strata = {}
    for name in ("consistent", "conflicting", "unscorable"):
        sub = [f for f in flat if f["stratum"] == name]
        strata[name] = {"n": len(sub), **{a: sum(f[f"arm_{a}"] for f in sub) for a in ARMS},
                        **{rule: sum(f[f"rule_{rule}"] for f in sub) for rule in (*D_RULES, *E_RULES)}}
    arms = {}
    for arm in ARMS:
        cells = [r["arms"][arm] for r in rows]
        arms[arm] = {"correct": sum(c["correct"] for c in cells), "denominator": N,
                     "unknown": sum(c["answer_status"] == "unknown" for c in cells),
                     "status_counts": dict(Counter(c["status"] for c in cells)),
                     "resources": resources.aggregate_resources(c["resources"] for c in cells)}
    e_ok = [r["arms"]["E"]["parsed"] for r in rows if r["arms"]["E"]["status"] == "ok"]
    e_audit = {"usable_E": len(e_ok), "metadata_valid": sum(p.get("metadata_valid") is True for p in e_ok),
               "declared_ledger_mismatch": sum(p.get("declared_ledger_mismatch") is True for p in e_ok),
               "with_duplicate_rejections": sum((p.get("duplicate_rejections") or 0) > 0 for p in e_ok),
               "issue_counts": dict(Counter(i for p in e_ok for i in p.get("metadata_issues", []))),
               "direction_counts": dict(Counter(p.get("numeric_direction") for p in e_ok)),
               "visual_truth_verified": False}
    error_types = Counter(r["A_error_type"] for r in rows)
    overcount = [r for r in rows if r["A_error_type"] == "overcount"]
    undercount = [r for r in rows if r["A_error_type"] == "undercount"]
    by_error = {name: {"n": len(sub), "D_fixed": sum(r["arms"]["D"]["correct"] for r in sub),
                       "E_fixed": sum(r["arms"]["E"]["correct"] for r in sub), "case_ids": [r["case_id"] for r in sub]}
                for name, sub in (("overcount", overcount), ("undercount", undercount))}
    h1 = rules[PRIMARY["H1"]]["vs_keep_A"]
    h2 = rules[PRIMARY["H2"]]["vs_keep_A"]
    verdict = {
        "H1_rule": PRIMARY["H1"], "H1_supported": h1["net"] > 0 and h1["regressed"] <= 1,
        "H2_rule": PRIMARY["H2"], "H2_supported": h2["net"] > 0,
        "H2b_E_vs_D_net": sum(f["arm_E"] and not f["arm_D"] for f in flat) - sum(f["arm_D"] and not f["arm_E"] for f in flat),
        "criteria": "Fixed in PREREGISTRATION.txt; descriptive, not powered for significance.",
    }
    return {"experiment": assets.EXPERIMENT, "generated_at": k.now(), "model": plan["model"],
            "scoring_version": counts.SCORING_VERSION, "question_count": N, "scene_count": len(manifest["scenes"]),
            "arms": arms, "rules": rules, "reference_strata": strata, "verdict": verdict,
            "A_error_types": dict(error_types), "by_A_error_type": by_error, "E_ledger_audit": e_audit,
            "E_vs_D": paired(flat, "arm_D", "arm_E"),
            "actual_resources": resources.aggregate_resources(r["arms"][a]["resources"] for r in rows for a in ARMS),
            "rows": rows}


def render(report):
    L = [f"fresh40 独立验证：{report['question_count']}题 / {report['scene_count']}个新场景（模型 {report['model']}）",
         "评分：" + report["scoring_version"] + "；分母固定40，UNKNOWN/失败/阻塞计错。", "",
         "一、各组直接准确率", "组 | 正确/40 | UNKNOWN | 状态"]
    for arm, x in report["arms"].items():
        L.append(f"{arm} | {x['correct']}/40 | {x['unknown']} | {x['status_counts']}")
    L += ["", "二、接受规则（决定先于读取参考答案；相对始终A）",
          "规则 | 正确/40 | 接受修改 | 纠正 | 改错 | 净 | 符号检验p"]
    for rule, x in report["rules"].items():
        v = x["vs_keep_A"]
        p = "—" if v["sign_test_two_sided_p"] is None else f"{v['sign_test_two_sided_p']:.3f}"
        L.append(f"{rule} | {x['correct']}/40 | {x['accepted_changes']} | {v['corrected']} | {v['regressed']} | {v['net']:+d} | {p}")
    v = report["verdict"]
    L += ["", "三、预注册假设判定",
          f"H1（方向1，{v['H1_rule']} 净增>0 且改错≤1）：{'支持' if v['H1_supported'] else '不支持'}",
          f"H2（方向3，{v['H2_rule']} 相对A净增>0）：{'支持' if v['H2_supported'] else '不支持'}",
          f"H2b（E 相对 D 的净差）：{v['H2b_E_vs_D_net']:+d}；E对D详情：{json.dumps(report['E_vs_D'], ensure_ascii=False)}",
          "", "四、按A的错误类型（仅在参考数量全部高于/低于A时归类）", json.dumps(report["by_A_error_type"], ensure_ascii=False),
          "A错误类型分布：" + json.dumps(report["A_error_types"], ensure_ascii=False),
          "", "五、参考分层", json.dumps(report["reference_strata"], ensure_ascii=False),
          "", "六、E实例清单声明检查（不是视觉真值）", json.dumps(report["E_ledger_audit"], ensure_ascii=False),
          "", "七、逐题", "题号 | 场景 | 参考数量 | A | D | E | A错误类型 | E实例数/重复排除"]
    for r in report["rows"]:
        cell = lambda a: f"{r['arms'][a]['answer']}{'✓' if r['arms'][a]['correct'] else '×'}"
        p = r["arms"]["E"]["parsed"]
        L.append(f"{r['case_id']} | {r['scene_id']} | {r['reference_info'].get('counts')} | {cell('A')} | {cell('D')} | {cell('E')} | "
                 f"{r['A_error_type']} | {p.get('ledger_count')}/{p.get('duplicate_rejections')}")
    res = report["actual_resources"]
    L += ["", f"资源：{res['api_calls']}次调用，{res['total_tokens']} tokens，估算 {res['estimated_cost']} 元（目录价，非账单）。",
          "40题仍是探索样本，同场景两题相关；声明合规不等于视觉判断正确。"]
    return "\n".join(L) + "\n"


def score(out):
    out = Path(out)
    plan = run.read_json(out / "plan.json")
    manifest = run.read_json(plan["manifest_path"])
    ledger = run.read_json(out / "ledger.json")
    terminal_gate(manifest, plan, ledger)
    chosen = decisions(manifest, ledger)
    k.atomic_json(out / "decisions.json", {"written_before_reference_access": True, "decisions": chosen})
    decision_sha = k.file_hash(out / "decisions.json")
    ref_bytes = Path(plan["reference_source_path"]).read_bytes()
    if hashlib.sha256(ref_bytes).hexdigest() != plan["reference_source_sha256"]:
        raise ValueError("frozen_reference_source_changed")
    report = analyse(manifest, plan, ledger, json.loads(ref_bytes), chosen)
    report["input_hashes"] = {"plan": k.file_hash(out / "plan.json"), "ledger": k.file_hash(out / "ledger.json"),
                              "decisions": decision_sha, "preregistration": plan["preregistration_sha256"]}
    k.atomic_json(out / "comparison.json", report)
    (out / "paired_results.txt").write_text(render(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=run.ROOT / "results" / assets.EXPERIMENT)
    report = score(parser.parse_args().out)
    print(json.dumps({"arms": {a: report["arms"][a]["correct"] for a in ARMS}, "verdict": report["verdict"]}, ensure_ascii=False))
