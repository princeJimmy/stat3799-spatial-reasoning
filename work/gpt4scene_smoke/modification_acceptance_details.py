#!/usr/bin/env python3
"""Post-decision detail export. No selector, model client, or network access."""
from pathlib import Path
import modification_acceptance as replay


def export(source=replay.SOURCE, out=replay.OUT):
    source, out = Path(source), Path(out)
    result = replay.read(out / "replay_results.json")
    if replay.sha(out / "decisions.json") != result["decision_sha256_before_label_join"]:
        raise ValueError("decisions_changed_after_evaluation")
    ledger = replay.read(source / "ledger.json")
    features = replay.read(out / "runtime_features.json")
    if replay.sha(source / "ledger.json") != features["source_ledger"]["sha256"]:
        raise ValueError("source_ledger_changed")
    decisions = replay.read(out / "decisions.json")["decisions"]
    scored = {r["case_id"]: r for r in replay.read(source / "comparison.json")["rows"]}
    records = []
    for item in features["records"]:
        key, signals = item["case_id"], item["signals"]
        if signals["direction"] == "unchanged":
            continue
        a, d, label = ledger["records"][key + "_A"], ledger["records"][key + "_D"], scored[key]
        p = d["parsed"]
        records.append({"case_id": key, "question": label["prompt"],
                        "A_answer": a["answer"], "D_answer": d["answer"], "direction": signals["direction"],
                        "selected_highres_frames": a["parsed"]["selected_frame_ids"],
                        "D_fields_verbatim": p["fields"],
                        "metadata_valid": p["metadata_valid"], "metadata_issues": p["metadata_issues"],
                        "policy_valid": p["policy_valid"], "policy_violations": p["policy_violations"],
                        "visual_truth_verified": False,
                        "rule_decisions": {rid: cells[key] for rid, cells in decisions.items()},
                        "evaluation_only": {"references": label["reference_answers"],
                                            "counts": label["reference_info"]["counts"],
                                            "reference_conflict": label["reference_info"]["conflict"],
                                            "A_correct": label["A"]["correct"], "D_correct": label["D"]["correct"]}})
    replay.write(out / "modification_records.json", {
        "purpose": "Post-decision error analysis of every observed A-to-D answer change; never selector input.",
        "decision_sha256": replay.sha(out / "decisions.json"),
        "ledger_sha256": replay.sha(source / "ledger.json"), "count": len(records), "records": records})
    lines = ["全部答案修改：原始声明、帧引用、检查与匹配结果", "仅作决定后的错误分析；解释未获视觉验证。", ""]
    for r in records:
        label, fields = r["evaluation_only"], r["D_fields_verbatim"]
        lines += [f"{r['case_id']}：{r['A_answer']} → {r['D_answer']} ({r['direction']})", r["question"],
                  f"参考数量{label['counts']}；数量冲突{label['reference_conflict']}；A/D匹配{label['A_correct']}/{label['D_correct']}",
                  f"单位：{fields['unit']}；参照：{fields['anchor']}；范围：{fields['scope']}",
                  f"高清选帧{r['selected_highres_frames']}；全局引用{fields['global_frames']}",
                  f"字段检查{r['metadata_valid']}：{r['metadata_issues']}", f"声明检查{r['policy_valid']}：{r['policy_violations']}"]
        for c in fields["changes"]:
            lines += [f"  {c['op']} / {c['reason']} | {c['subject']} | 帧{c['frames']}", "  " + c["evidence"]]
        lines += ["全局说明：" + fields["global_note"], "接受该修改的规则：" + ", ".join(rid for rid, d in r["rule_decisions"].items() if d["accepted_change"]), ""]
    (out / "modification_records.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return records


if __name__ == "__main__":
    print("Exported saved modifications:", len(export()))
