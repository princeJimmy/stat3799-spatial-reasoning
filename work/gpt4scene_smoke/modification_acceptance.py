#!/usr/bin/env python3
"""Zero-call DEVELOPMENT replay of answer-modification acceptance rules.

No model client, config reader or network code. Selectors receive a whitelisted
immutable signal object without scene/question IDs, reference labels or scores.
References are joined only after all rule decisions have been saved. Results are
post-hoc development results, not a new independent evaluation or deployment.
"""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import count_scoring_v2 as scoring

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "results/evidence_integration20"
OUT = ROOT / "results/modification_acceptance"
VERSION = "modification_acceptance_development_v1"
FIXED_CASES = (("Q11", "incorrect_merge"), ("Q12", "incorrect_merge"),
               ("Q16", "incorrect_exclusion"), ("Q07", "corrected_undercount"),
               ("Q15", "corrected_undercount"))


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


@dataclass(frozen=True)
class RuntimeSignals:
    a_answer: str | None
    a_status: str
    d_answer: str | None
    d_status: str
    a_count: int | None
    d_count: int | None
    a_unknown: bool
    d_usable: bool
    direction: str
    metadata_valid: bool
    policy_valid: bool
    c_agrees_d: bool
    global_frame_count: int
    change_frame_count: int
    operations: tuple[str, ...]
    reason_types: tuple[str, ...]
    has_add_new_visible: bool
    has_absence_removal: bool


RULES = (
    {"id": "keep_A", "name": "始终保留A", "requires": ["A"],
     "condition": "No revised answer is used.", "allows_numeric_decrease": False, "role": "default_baseline"},
    {"id": "take_D", "name": "始终采用D", "requires": ["A", "D"],
     "condition": "Use D verbatim, including UNKNOWN or failed output; no fallback.", "allows_numeric_decrease": True, "role": "review_baseline"},
    {"id": "metadata", "name": "字段检查通过才接受", "requires": ["A", "D"],
     "condition": "Usable changed D and metadata_valid.", "allows_numeric_decrease": True, "role": "candidate"},
    {"id": "policy", "name": "声明规则检查通过才接受", "requires": ["A", "D"],
     "condition": "Usable changed D and policy_valid.", "allows_numeric_decrease": True, "role": "candidate"},
    {"id": "metadata_policy", "name": "字段与声明规则均通过", "requires": ["A", "D"],
     "condition": "Usable changed D and both metadata_valid/policy_valid.", "allows_numeric_decrease": True, "role": "candidate"},
    {"id": "agree_CD", "name": "C与D答案一致才接受", "requires": ["A", "C", "D"],
     "condition": "Usable changed D and C answer from a separate call equals D; correlated same-model agreement is not truth.", "allows_numeric_decrease": True, "role": "extra_call_diagnostic"},
    {"id": "increase_new_visible", "name": "仅接受有新增可见声明的数值增加", "requires": ["A", "D"],
     "condition": "Known numeric A, D>A, and at least one add/new_visible declaration; other changes may coexist. Reject UNKNOWN conversions and all decreases.", "allows_numeric_decrease": False, "role": "narrow_undercount_candidate"},
    {"id": "no_decrease_control", "name": "拒绝全部数值减数（偏差对照）", "requires": ["A", "D"],
     "condition": "Accept numeric increases or UNKNOWN-to-number, reject all numeric decreases and number-to-UNKNOWN. Not a validated general rule.", "allows_numeric_decrease": False, "role": "sample_bias_control"},
)


def extract_signals(a, c, d):
    """Only raw inference records enter this function, never scored rows."""
    aa = scoring.parse_answer(a.get("answer"), a.get("status", "missing"))
    dd = scoring.parse_answer(d.get("answer"), d.get("status", "missing"))
    cc = scoring.parse_answer(c.get("answer"), c.get("status", "missing"))
    ac, dc = aa["canonical_answer"], dd["canonical_answer"]
    au, du = aa["answer_status"] == "unknown", dd["answer_status"] == "unknown"
    d_usable = dd["answer_status"] in {"ok", "unknown"}
    if not d_usable:
        direction = "invalid_D"
    elif ac is not None and dc is not None:
        direction = "increase" if dc > ac else "decrease" if dc < ac else "unchanged"
    elif au and dc is not None:
        direction = "from_unknown"
    elif ac is not None and du:
        direction = "to_unknown"
    elif au and du:
        direction = "unchanged"
    else:
        direction = "invalid_A"
    parsed = d.get("parsed") if isinstance(d.get("parsed"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    changes = fields.get("changes") if isinstance(fields.get("changes"), list) else []
    changes = [change for change in changes if isinstance(change, dict)]
    frames = {str(f) for row in changes for f in (row.get("frames") if isinstance(row.get("frames"), list) else [])}
    global_frames = fields.get("global_frames") if isinstance(fields.get("global_frames"), list) else []
    agree = d_usable and cc["answer_status"] in {"ok", "unknown"} and ((dc is not None and dc == cc["canonical_answer"]) or (du and cc["answer_status"] == "unknown"))
    return RuntimeSignals(
        a.get("answer"), a.get("status", "missing"), d.get("answer"), d.get("status", "missing"),
        ac, dc, au, d_usable, direction,
        parsed.get("metadata_valid") is True, parsed.get("policy_valid") is True, agree,
        len(set(map(str, global_frames))), len(frames),
        tuple(sorted({row["op"] for row in changes if isinstance(row.get("op"), str)})),
        tuple(sorted({row["reason"] for row in changes if isinstance(row.get("reason"), str)})),
        any(row.get("op") == "add" and row.get("reason") == "new_visible" for row in changes),
        any(row.get("op") in {"exclude", "merge", "reinterpret"} and row.get("reason") in {"not_seen", "partial_visibility"} for row in changes))


def select(rule_id, signals):
    """Pure acceptance decision: no ID, scene, reference or correctness input."""
    if not isinstance(signals, RuntimeSignals):
        raise TypeError("Only RuntimeSignals may enter a selector")
    s = signals
    if rule_id == "keep_A":
        use_d, reason = False, "default_keep_initial"
    elif rule_id == "take_D":
        use_d, reason = True, "verbatim_review_baseline"
    elif rule_id not in {rule["id"] for rule in RULES}:
        raise ValueError("unknown_acceptance_rule")
    elif not s.d_usable:
        use_d, reason = False, "no_usable_D"
    elif s.direction == "unchanged":
        use_d, reason = False, "no_answer_change"
    else:
        tests = {"metadata": s.metadata_valid,
                 "policy": s.policy_valid,
                 "metadata_policy": s.metadata_valid and s.policy_valid,
                 "agree_CD": s.c_agrees_d,
                 "increase_new_visible": s.direction == "increase" and s.has_add_new_visible,
                 "no_decrease_control": s.direction in {"increase", "from_unknown"}}
        use_d = tests[rule_id]
        reason = "runtime_condition_passed" if use_d else "runtime_condition_failed"
    return {"selected_from": "D" if use_d else "A",
            "answer": s.d_answer if use_d else s.a_answer,
            "status": s.d_status if use_d else s.a_status,
            "accepted_change": bool(use_d and s.d_usable and s.direction != "unchanged"),
            "reason": reason}


def resources_sum(rows):
    rows = list(rows)
    fields = ("prompt_tokens", "completion_tokens", "total_tokens", "elapsed_seconds", "estimated_cost")
    return {"api_calls": sum(row["api_called"] for row in rows),
            **{field: sum(row[field] for row in rows) if all(row.get(field) is not None for row in rows) else None for field in fields},
            "note": "Historical metered workflow cost, not new replay cost; D/C are paid even when the modification is rejected."}


def evaluate(decisions, comparison, rule):
    labels = {row["case_id"]: row for row in comparison["rows"]}
    evaluated = []
    for case_id, decision in decisions.items():
        row = labels[case_id]; refs = row["reference_answers"]
        result = scoring.score_count(decision["answer"], refs, decision["status"])
        initial = scoring.score_count(row["A"]["answer"], refs, row["A"]["status"])
        original_d = scoring.score_count(row["D"]["answer"], refs, row["D"]["status"])
        assert initial["correct"] == row["A"]["correct"] and original_d["correct"] == row["D"]["correct"]
        evaluated.append({"case_id": case_id, **decision, "correct": result["correct"],
                          "initial_correct": initial["correct"], "D_correct": original_d["correct"],
                          "reference_stratum": result["reference_stratum"], "reference_conflict": result["conflict"],
                          "partial_parse": result["partial_parse"], "answer_status": result["answer_status"]})
    groups = {"all20": evaluated, **{name: [r for r in evaluated if r["reference_stratum"] == name]
                                    for name in ("consistent", "conflicting", "unscorable")}}
    stats = {}
    for label, rows in groups.items():
        correct = sum(r["correct"] for r in rows)
        accepted = [r for r in rows if r["accepted_change"]]
        corrected = [r["case_id"] for r in rows if not r["initial_correct"] and r["correct"]]
        damaged = [r["case_id"] for r in rows if r["initial_correct"] and not r["correct"]]
        initial_correct = sum(r["initial_correct"] for r in rows)
        stats[label] = {"denominator": len(rows), "correct": correct, "accuracy": correct / len(rows) if rows else None,
                        "accepted_changes": len(accepted), "corrected": len(corrected), "damaged": len(damaged),
                        "corrected_cases": corrected, "damaged_cases": damaged,
                        "initial_correct_denominator": initial_correct,
                        "harmful_revision_rate": len(damaged) / initial_correct if initial_correct else None,
                        "correction_yield_per_accepted_change": sum(not r["initial_correct"] and r["correct"] for r in accepted) / len(accepted) if accepted else None,
                        "accepted_final_correct_fraction": sum(r["correct"] for r in accepted) / len(accepted) if accepted else None,
                        "accepted_but_still_wrong": [r["case_id"] for r in accepted if not r["initial_correct"] and not r["correct"]],
                        "UNKNOWN": sum(r["answer_status"] == "unknown" for r in rows),
                        "invalid_output": sum(r["answer_status"] == "invalid_output" for r in rows),
                        "request_failure": sum(r["answer_status"] == "request_failure" for r in rows)}
    cost = resources_sum(row[arm]["resources"] for row in comparison["rows"] for arm in rule["requires"])
    return {"rule": rule, "development_only": True, "stats": stats, "rows": evaluated,
            "metered_full_workflow_resources": cost, "new_replay_api_calls": 0, "new_replay_cost": 0}


def source_info(path):
    return {"path": str(Path(path).resolve()), "sha256": sha(path)}


def make_packet(manifest, ledger, comparison, history, source_dir=SOURCE):
    scored = {r["case_id"]: r for r in comparison["rows"]}
    cases = {r["case_id"]: r for r in manifest["cases"]}
    packet = []
    for case_id, role in FIXED_CASES:
        row, case = scored[case_id], cases[case_id]
        a, d = ledger["records"][case_id + "_A"], ledger["records"][case_id + "_D"]
        packet.append({"development_case_id": "evidence_integration20_" + case_id, "role": role,
                       "sample_id": case["sample_id"], "scene_id": case["scene_id"], "question": case["prompt"],
                       "A_answer": a["answer"], "D_answer": d["answer"],
                       "direction": extract_signals(a, ledger["records"][case_id + "_C"], d).direction,
                       "change_declarations": d["parsed"]["fields"]["changes"],
                       "unit": d["parsed"]["fields"]["unit"], "anchor": d["parsed"]["fields"]["anchor"], "scope": d["parsed"]["fields"]["scope"],
                       "global_frames": d["parsed"]["fields"]["global_frames"],
                       "selected_frames": a["parsed"]["selected_frame_ids"],
                       "metadata_valid": d["parsed"]["metadata_valid"], "metadata_issues": d["parsed"]["metadata_issues"],
                       "policy_valid": d["parsed"]["policy_valid"], "policy_violations": d["parsed"]["policy_violations"],
                       "evaluation_only": {"references": row["reference_answers"], "counts": row["reference_info"]["counts"],
                                           "A_correct": row["A"]["correct"], "D_correct": row["D"]["correct"]},
                       "saved_D_proposal": True, "acceptance_replayable": True,
                       "source": {"path": str(Path(source_dir).resolve() / "ledger.json"), "json_path": "$.records." + case_id + "_D"}})
    for item in history["history_cases"]:
        if item.get("saved_D") is not None or item.get("actual_decrease_proposal") is True:
            raise ValueError("historical_D_now_available_requires_new_packet_protocol")
        history_score = scoring.score_count(item["baseline"]["answer"], item["references"], item["baseline"].get("status", "ok"))
        packet.append({"development_case_id": item["development_case_id"], "role": "known_overcount_without_D",
                       "sample_id": item["sample_id"], "scene_id": item["scene_id"], "question": item["question"],
                       "A_answer": item["baseline"]["answer"], "D_answer": None, "direction": "not_observed",
                       "change_declarations": None, "global_frames": None, "selected_frames": item["selected_frame_ids"],
                       "metadata_valid": None, "policy_valid": None,
                       "evaluation_only": {"references": item["references"], "counts": item["reference_counts_v2"]["counts"], "A_correct": history_score["correct"], "D_correct": None},
                       "saved_D_proposal": False, "acceptance_replayable": False,
                       "beneficial_decrease_preservation": "unassessed_no_saved_proposal",
                       "source": item["baseline"]["source"]})
    if len(packet) != 7:
        raise ValueError("fixed_development_packet_requires7cases")
    return {"purpose": "Outcome-selected development failure coverage, not an accuracy sample.", "new_model_calls": 0,
            "fixed_cases": packet, "real_D_available": 5, "missing_D_history_cases": 2,
            "observed_beneficial_decrease_proposals": 0,
            "no_reference_derived_proposals_created": True}


def replay(source=SOURCE, out=OUT):
    source, out = Path(source), Path(out)
    manifest_path, ledger_path = source / "inference_manifest.json", source / "ledger.json"
    manifest, ledger = read(manifest_path), read(ledger_path)
    rules_path = out / "candidate_rules.json"
    rule_spec = {"version": VERSION, "created_at": now(), "status": "posthoc_development_candidates_not_preregistered_test",
                 "prior_outputs_and_scores_already_known": True, "rules": list(RULES),
                 "case_id_or_scene_rules_forbidden": True, "reference_fields_forbidden_in_selectors": True,
                 "production_default": "keep_A", "fresh_evaluation_done": False,
                 "source_sha256": source_info(Path(__file__))}
    if rules_path.exists():
        old = read(rules_path)
        if old["rules"] != rule_spec["rules"] or old["source_sha256"]["sha256"] != rule_spec["source_sha256"]["sha256"]:
            raise ValueError("candidate_family_or_code_changed_create_a_new_development_version")
    else:
        write(rules_path, rule_spec)
    signals_by_case, records = {}, []
    for case in manifest["cases"]:
        key = case["case_id"]
        s = extract_signals(*(ledger["records"][key + "_" + arm] for arm in ("A", "C", "D")))
        signals_by_case[key] = s
        records.append({"case_id": key, "signals": asdict(s)})
    write(out / "runtime_features.json", {"source_ledger": source_info(ledger_path), "records": records,
                                           "no_reference_fields": True, "signals_are_declarations_not_visual_verification": True})
    decisions = {rule["id"]: {key: select(rule["id"], s) for key, s in signals_by_case.items()} for rule in RULES}
    write(out / "decisions.json", {"generated_at": now(), "version": VERSION,
                                    "reference_file_not_used_by_decision_stage": True, "decisions": decisions})
    decision_sha = sha(out / "decisions.json")
    # Evaluation starts here. The current outputs/labels are known development
    # material, but code-level decision inputs remain separately auditable.
    comparison = read(source / "comparison.json")
    if comparison["scoring_version"] != scoring.SCORING_VERSION:
        raise ValueError("use_frozen_count_scoring_v2")
    if {r["case_id"] for r in comparison["rows"]} != set(signals_by_case):
        raise ValueError("scored_rows_do_not_match_runtime_cases")
    if comparison.get("input_hashes", {}).get("ledger_sha256") != sha(ledger_path):
        raise ValueError("scored_ledger_hash_mismatch")
    if comparison.get("input_hashes", {}).get("manifest_sha256") != sha(manifest_path):
        raise ValueError("scored_manifest_hash_mismatch")
    evaluated = [evaluate(decisions[rule["id"]], comparison, rule) for rule in RULES]
    labels = [{"case_id": row["case_id"], "reference_answers": row["reference_answers"], "reference_info": row["reference_info"],
               "A_correct": row["A"]["correct"], "D_correct": row["D"]["correct"]} for row in comparison["rows"]]
    write(out / "evaluation_labels.json", {"decision_sha256_before_label_join": decision_sha, "labels": labels})
    history = read(out / "development_history.json")
    packet = make_packet(manifest, ledger, comparison, history, source)
    write(out / "development_cases.json", packet)
    result = {"version": VERSION, "generated_at": now(), "analysis_type": "posthoc_development_replay_only",
              "question_count": len(records), "scene_count": len(manifest["scenes"]),
              "new_api_calls": 0, "new_api_cost": 0, "production_default": "keep_A",
              "new_independent_test": False, "decision_sha256_before_label_join": decision_sha,
              "source_inputs": [source_info(path) for path in (manifest_path, ledger_path, source / "comparison.json", out / "development_history.json")],
              "rules": evaluated, "development_packet_summary": {k: packet[k] for k in ("real_D_available", "missing_D_history_cases", "observed_beneficial_decrease_proposals")},
              "limitations": ["Both the eight rule candidates and the fixed seven-case packet are outcome-informed development choices.",
                              "No synthetic D decreases derived from references have been added for historical overcounts.",
                              "A full A+D or A+C+D workflow cost is charged regardless of how many changes a rule rejects.",
                              "Same-model agreement, complete fields, frame citations and valid reasons are not independent visual validation.",
                              "The direction-only control cannot accept any true beneficial decrease; its replay advantage cannot validate it as a general selector."]}
    write(out / "replay_results.json", result)
    (out / "paired_acceptance.txt").write_text(render(result, packet, signals_by_case), encoding="utf-8")
    assert sha(out / "decisions.json") == decision_sha
    return result


def render(result, packet, signals):
    lines = ["零新增调用：修改接受开发回放", "默认保留A；以下候选均在已有结果被看过之后开发，不是独立评估，不自动部署。",
             "规则函数只接收白名单运行时信号，不接收题号、场景、参考数量或正确性。完整20题和14题参考分层均保留；固定7案例包仅供错误覆盖。", "",
             "规则 | 全20题正确 | 无已解析数量冲突14题正确 | 接受修改 | 纠正/改错 | 完整流程 | 历史估算元"]
    for rule in result["rules"]:
        all_, consistent = rule["stats"]["all20"], rule["stats"]["consistent"]
        usage = rule["metered_full_workflow_resources"]
        cost = "未知" if usage["estimated_cost"] is None else f"{usage['estimated_cost']:.6f}"
        lines.append(f"{rule['rule']['name']} | {all_['correct']}/{all_['denominator']} | {consistent['correct']}/{consistent['denominator']} | {all_['accepted_changes']} | {all_['corrected']}/{all_['damaged']} | {'+'.join(rule['rule']['requires'])} | {cost}")
    lines += ["", "选择性接受不会退还已经调用D的费用。C/D一致性规则还需要额外的C调用。当前离线回放新增调用0、费用0。", "", "固定7案例（历史两题D缺失，不得填造正确修改）：", "案例 | 用途 | A→D | 方向 | 操作/理由 | 引用帧 | 字段/声明检查 | 参考数量 | D匹配"]
    for row in packet["fixed_cases"]:
        if row["saved_D_proposal"]:
            changes = "; ".join(change["op"] + "/" + change["reason"] for change in row["change_declarations"])
            frame_text = str(row["global_frames"])
            audit = f"{row['metadata_valid']}/{row['policy_valid']}"
        else:
            changes, frame_text, audit = "无D提案", "未形成D引用", "不可回放"
        lines.append(f"{row['development_case_id']} | {row['role']} | {row['A_answer']}→{row['D_answer']} | {row['direction']} | {changes} | {frame_text} | {audit} | {row['evaluation_only']['counts']} | {row['evaluation_only']['D_correct']}")
    lines += ["", "所有改变答案的逐题选择：", "题号 | A→D | 方向 | A/D是否正确 | 各规则是否接受修改"]
    by_rule = {r["rule"]["id"]: {row["case_id"]: row for row in r["rows"]} for r in result["rules"]}
    for key, s in signals.items():
        if s.direction == "unchanged": continue
        evaluation = by_rule["take_D"][key]
        accepted = [rid for rid, rows in by_rule.items() if rows[key]["accepted_change"]]
        lines.append(f"{key} | {s.a_answer}→{s.d_answer} | {s.direction} | {evaluation['initial_correct']}/{evaluation['D_correct']} | {accepted}")
    lines += ["", "结构性减数能力：", "允许减数的代码分支不等于已验证有益减数。历史两题均缺D提案，真实有益减数提案数量为0；拒绝全部减数或仅接受增加的候选必然无法接受任何有益减数。", "",
              "重点反例：Q12/Q14字段与声明合规仍错误减数；Q07字段异常却纠正；Q15同时含add与exclude，不宜用‘全部操作只能add’来筛选；C/D一致会共同接受错误修改。", "",
              "完整结果含一致/冲突/不可解析参考分层、逐题选择、纠正与破坏题号，见replay_results.json。该回放不提供新场景泛化证据。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    result = replay(args.source, args.out)
    print(json.dumps({"new_api_calls": 0, "production_default": "keep_A", "development_only": True,
                      "candidate_results": {r['rule']['id']: {key: r['stats']['all20'][key] for key in ('correct','accepted_changes','corrected','damaged')} for r in result['rules']}}, ensure_ascii=False))
