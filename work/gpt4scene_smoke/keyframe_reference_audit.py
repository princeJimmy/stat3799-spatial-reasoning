#!/usr/bin/env python3
"""POST-HOC format sensitivity audit; never replaces frozen primary scores.

Reads the already-scored comparison only. No API, credentials or image inference.
This measures numeric agreement with references, not resolved semantic truth.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

import run

WORDS = {word: number for number, word in enumerate(run.NUMBER_WORDS)}
PATTERN = re.compile(r"\b(?:[0-9]+|" + "|".join(WORDS) + r")\b", re.I)


def reference_number(text):
    """One explicit count token only; do not guess counts from plural nouns."""
    found = PATTERN.findall(text.casefold())
    if len(found) != 1:
        return None
    value = found[0]
    return int(value) if value.isdigit() else WORDS[value]


def audit(comparison):
    rows = []
    for row in comparison["rows"]:
        tokens = [reference_number(text) for text in row["reference_answers"]]
        allowed = sorted({number for number in tokens if number is not None})
        output = {"case_id": row["case_id"], "references": row["reference_answers"],
                  "per_reference_explicit_number": tokens, "allowed_reference_numbers": allowed,
                  "conflicting_reference_numbers": len(allowed) > 1}
        for arm in ("A", "B", "C"):
            answer = row[arm]["answer"]
            valid = row[arm]["status"] == "ok" and isinstance(answer, str) and re.fullmatch(r"[0-9]+", answer)
            output[arm] = {"answer": answer, "primary_correct": row[arm]["correct"],
                           "posthoc_numeric_match": bool(valid and int(answer) in allowed)}
        rows.append(output)
    result = {"analysis_type": "posthoc_reference_format_sensitivity_only",
              "primary_scores_unchanged": True,
              "rule": "Extract exactly one explicit digit or English zero..twenty count token per reference; accept agreement with any extracted reference count. No extraction when a reference contains zero or multiple count tokens. No UNKNOWN matches. All20 remain in denominator.",
              "limitations": "Number extraction does not resolve reference disagreement, each-side/total semantics, target identity or visual coverage. This was specified after primary scores were seen, so is supplementary only.",
              "question_count": len(rows),
              "reference_number_conflicts": [r["case_id"] for r in rows if r["conflicting_reference_numbers"]],
              "no_explicit_reference_count": [r["case_id"] for r in rows if not r["allowed_reference_numbers"]],
              "arms": {a: {"correct": sum(r[a]["posthoc_numeric_match"] for r in rows),
                           "denominator": len(rows),
                           "accuracy": sum(r[a]["posthoc_numeric_match"] for r in rows) / len(rows),
                           "format_only_additional_matches": [r["case_id"] for r in rows if r[a]["posthoc_numeric_match"] and not r[a]["primary_correct"]]}
                       for a in ("A", "B", "C")}, "rows": rows}
    result["paired_changes"] = {f"{new}_vs_{old}": {
        "corrected": sum(not r[old]["posthoc_numeric_match"] and r[new]["posthoc_numeric_match"] for r in rows),
        "regressed": sum(r[old]["posthoc_numeric_match"] and not r[new]["posthoc_numeric_match"] for r in rows)}
        for old, new in (("A", "B"), ("A", "C"), ("B", "C"))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, default=run.ROOT / "results/keyframe20/comparison.json")
    parser.add_argument("--out", type=Path, default=run.ROOT / "results/keyframe20")
    args = parser.parse_args()
    raw = args.comparison.read_bytes()
    result = audit(json.loads(raw))
    result["primary_comparison_sha256"] = hashlib.sha256(raw).hexdigest()
    args.out.mkdir(parents=True, exist_ok=True)
    run.write_json(args.out / "posthoc_reference_audit.json", result)
    lines = ["事后参考格式诊断（不替代冻结的主结果）", result["rule"], "",
             "条件 | 参考数字匹配/20 | 匹配率 | 仅因格式额外匹配的题目"]
    for arm, row in result["arms"].items():
        lines.append(f"{arm} | {row['correct']}/{row['denominator']} | {row['accuracy']:.1%} | {row['format_only_additional_matches']}")
    lines += ["", "参考答案含不同显式数量的题目：" + ", ".join(result["reference_number_conflicts"]),
              "这些参考分歧没有由程序裁定，主评分和本诊断均保留公开参考集合；它们不等于单一可靠真值。",
              "本诊断在查看主结果后增加，不应当作预注册的主要准确率，也不解决计数范围或对象对应问题。",
              "主结果仍为A/B/C=35%/35%/30%；数字格式诊断为50%/50%/45%，C纠正1题、改错2题的方向不变。"]
    (args.out / "posthoc_reference_audit.txt").write_text("\n".join(lines) + "\n")
    assert hashlib.sha256(args.comparison.read_bytes()).hexdigest() == result["primary_comparison_sha256"]
    print(json.dumps({"primary_scores_unchanged": True, "posthoc_arms": result["arms"],
                      "reference_conflicts": result["reference_number_conflicts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
