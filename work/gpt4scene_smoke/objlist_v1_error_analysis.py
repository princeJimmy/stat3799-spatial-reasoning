#!/usr/bin/env python3
"""Offline error analysis for objlist_v1 (no model calls, no new scoring rules).

Uses the already-scored test rows written by objlist_v1_analysis.py:
  statistics/scored_selected_vs_S2_post.json  (baseline = S2_post, new = L4)
  statistics/scored_selected_vs_P.json        (baseline = P,       new = L4)
and the frozen object lists. Correctness labels are the stored strict_em /
EM1_refined fields; nothing is re-scored. This is post-hoc and descriptive.
"""
import collections
import json
from pathlib import Path
import re

import spatial_scoring as sc

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/objlist_v1"
STATS = OUT / "statistics"


def load_pairs(name):
    d = json.loads((STATS / name).read_text())
    key = lambda r: (r["scene_id"], str(r["qid"]))
    base = {key(r): r for r in d["baseline_rows"]}
    new = {key(r): r for r in d["new_rows"]}
    return base, new


def norm(text):
    return " ".join(sc.tokens(text or ""))


COUNT_TARGET = re.compile(r"^how many\s+(.+?)(?:\s+(?:are|is|does|do|can|on|in|at|near|by|around|next|under|in front|of|that|which|have|has|sit|surround|there)\b|\?|$)", re.I)


def count_target(prompt):
    q = prompt.split("?")[0].strip()
    m = COUNT_TARGET.match(q)
    return norm(m.group(1)) if m else ""


def list_matches(rows, target):
    """List entries whose label shares the target's head noun (last token)."""
    if not target:
        return []
    head = target.split()[-1]
    return [r for r in rows if head in norm(r["label"]).split()]


def number(ans):
    words = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
    a = (ans or "").strip().lower()
    if re.fullmatch(r"\d+", a):
        return int(a)
    return words.get(a)


def ref_numbers(refs):
    out = set()
    for r in refs:
        m = re.match(r"^\s*(\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b", r.lower())
        if m:
            out.add(number(m.group(1)))
    return out


def main():
    lists = json.loads((OUT / "object_lists.json").read_text())["lists"]
    s2, l4 = load_pairs("scored_selected_vs_S2_post.json")
    p, l4b = load_pairs("scored_selected_vs_P.json")
    assert set(s2) == set(l4) == set(p) == set(l4b)
    keys = sorted(l4)
    report = {"n": len(keys)}

    # A. flips, by type, L4 vs S2_post (isolates the list) and L4 vs P
    def flips(base, metric):
        t = collections.Counter()
        by = collections.defaultdict(collections.Counter)
        for k in keys:
            b, n = base[k][metric], l4[k][metric]
            if b != n:
                kind = "fixed" if n else "broke"
                t[kind] += 1
                by[l4[k]["question_type"]][kind] += 1
        return {"total": dict(t), "by_type": {k: dict(v) for k, v in by.items()}}
    report["flips"] = {f"{name}_{m}": flips(base, m) for name, base in (("vs_S2_post", s2), ("vs_P", p))
                       for m in ("strict_em", "EM1_refined")}

    # B. answers changed vs S2_post: are new answers list labels?
    changed = [k for k in keys if norm(l4[k]["answer"]) != norm(s2[k]["answer"])]
    def is_label(k, ans):
        a = norm(ans)
        return bool(a) and any(a == norm(r["label"]) for r in lists[k[0]])
    report["changed_vs_S2_post"] = {
        "n_changed": len(changed),
        "new_answer_is_list_label": sum(is_label(k, l4[k]["answer"]) for k in changed),
        "old_answer_is_list_label": sum(is_label(k, s2[k]["answer"]) for k in changed),
        "refined_fixed": sum(l4[k]["EM1_refined"] > s2[k]["EM1_refined"] for k in changed),
        "refined_broke": sum(l4[k]["EM1_refined"] < s2[k]["EM1_refined"] for k in changed),
    }
    report["answers_equal_to_a_list_label"] = {
        name: sum(is_label(k, rows[k]["answer"]) for k in keys) for name, rows in (("P", p), ("S2_post", s2), ("L4", l4))}
    report["answers_with_object_id_or_obj"] = {
        name: sum(bool(re.search(r"\bobj\s*\d|<obj|\bid\s*\d", rows[k]["answer"] or "", re.I)) for k in keys)
        for name, rows in (("P", p), ("S2_post", s2), ("L4", l4))}

    # C. counting questions
    count_rows = []
    for k in keys:
        if l4[k]["question_type"] != "计数":
            continue
        target = count_target(l4[k]["prompt"])
        matches = list_matches(lists[k[0]], target)
        refs = l4[k]["ref_captions"]
        rn = ref_numbers(refs)
        count_rows.append({
            "scene_id": k[0], "qid": k[1], "question": l4[k]["prompt"].split("?")[0] + "?",
            "target_head": target.split()[-1] if target else "", "list_count_same_head": len(matches),
            "list_ids": [m["id"] for m in matches], "refs": refs,
            "P": p[k]["answer"], "S2_post": s2[k]["answer"], "L4": l4[k]["answer"],
            "L4_equals_list_count": number(l4[k]["answer"]) == len(matches) if matches else None,
            "list_count_vs_refs": (None if not rn or not matches else
                                   "over" if len(matches) > max(rn) else "under" if len(matches) < min(rn) else "within"),
            "L4_correct": bool(l4[k]["strict_em"]), "S2_post_correct": bool(s2[k]["strict_em"]), "P_correct": bool(p[k]["strict_em"])})
    report["counting"] = {
        "n": len(count_rows),
        "with_list_match": sum(r["list_count_same_head"] > 0 for r in count_rows),
        "list_count_vs_refs": dict(collections.Counter(r["list_count_vs_refs"] for r in count_rows)),
        "L4_equals_list_count": sum(r["L4_equals_list_count"] is True for r in count_rows),
        "L4_changed_vs_S2_post": sum(norm(r["L4"]) != norm(r["S2_post"]) for r in count_rows),
        "rows": count_rows}

    # D. examples: changed answers vs S2_post, refined-EM fixed and broke
    def example(k):
        rel_words = set(norm(l4[k]["answer"]).split()) | set(norm(s2[k]["answer"]).split())
        rel = [f"OBJ{r['id']:03d} {r['label']}" for r in lists[k[0]] if rel_words & set(norm(r["label"]).split())][:6]
        return {"scene_id": k[0], "qid": k[1], "type": l4[k]["question_type"], "question": l4[k]["prompt"].split("?")[0] + "?",
                "refs": l4[k]["ref_captions"], "S2_post": s2[k]["answer"], "L4": l4[k]["answer"], "related_list_entries": rel}
    report["examples_fixed_refined"] = [example(k) for k in changed if l4[k]["EM1_refined"] > s2[k]["EM1_refined"]]
    report["examples_broke_refined"] = [example(k) for k in changed if l4[k]["EM1_refined"] < s2[k]["EM1_refined"]]
    (OUT / "error_analysis.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    print(json.dumps({k: v for k, v in r.items() if k not in ("counting", "examples_fixed_refined", "examples_broke_refined")},
                     ensure_ascii=False, indent=1))
    c = r["counting"]
    print(json.dumps({k: v for k, v in c.items() if k != "rows"}, ensure_ascii=False))
    for row in c["rows"]:
        print(row["question"][:70], "| head", row["target_head"], "| list", row["list_count_same_head"], "| refs", row["refs"],
              "| P", row["P"], "S2", row["S2_post"], "L4", row["L4"])
    print("fixed", len(r["examples_fixed_refined"]), "broke", len(r["examples_broke_refined"]))
