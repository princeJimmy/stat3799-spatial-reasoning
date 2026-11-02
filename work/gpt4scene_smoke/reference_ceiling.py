#!/usr/bin/env python3
"""Reference-agreement ceiling for ScanQA on the frozen baseline_v1 500-question test set.

Offline only: no model calls. Uses the upstream GPT4Scene scoring rules
(clean_answer / answer_match from evaluate/utils/helper.py, and the COCO
caption scorers used by calc_scanqa_score).

Two protocols:
  official  - a hypothesis is scored against ALL references (as in the paper).
              The ceiling cannot be computed this way (a reference would match itself).
  single    - fair comparison: for j in {0, 1}, score a hypothesis against the
              single reference ref_j only, then average over j. For the ceiling
              the hypothesis is the OTHER annotator's answer ref_{1-j}.
Model predictions (A, P, final S2_post) are scored under both protocols.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
UPSTREAM = ROOT.parent / "literature_code/GPT4Scene-and-VLN-R1/evaluate"
sys.path.insert(0, str(UPSTREAM / "utils"))
from helper import clean_answer, answer_match  # noqa: E402

import run  # noqa: E402

SOURCES = {
    "A": ROOT / "results/baseline_v1/resume_20261102_01/final/scores_A.json",
    "P": ROOT / "results/baseline_v1/resume_20261102_01/final/scores_P.json",
    "final_S2_post": ROOT / "results/improve_v1/test_scored_final.json",
}
TYPES_FROM = ROOT / "results/improve_v1/test_scored_final.json"   # retyped question types
EVAL_SET = ROOT / "results/baseline_v1/resume_20261102_01/final/eval_set.json"
OUT = ROOT / "results/analysis_v2"


def upstream_pred(pred):
    pred = pred or ""
    if len(pred) > 1:
        if pred[-1] == ".":
            pred = pred[:-1]
        pred = pred[0].lower() + pred[1:]
    return clean_answer(pred)


def caption_scores(hyps, refs):
    """hyps: {id: str}; refs: {id: [str]} -> dict of corpus metrics (upstream scorers)."""
    from pycocoevalcap.tokenizer.ptbtokenizer import PTBTokenizer
    from pycocoevalcap.bleu.bleu import Bleu
    from pycocoevalcap.meteor.meteor import Meteor
    from pycocoevalcap.rouge.rouge import Rouge
    from pycocoevalcap.cider.cider import Cider
    tok = PTBTokenizer()
    h = tok.tokenize({k: [{"caption": v}] for k, v in hyps.items()})
    r = tok.tokenize({k: [{"caption": c.replace("\n", " ").strip()} for c in v] for k, v in refs.items()})
    out = {}
    for scorer, name in ((Bleu(4), ["BLEU-1", "BLEU-2", "BLEU-3", "BLEU-4"]), (Meteor(), "METEOR"),
                         (Rouge(), "ROUGE_L"), (Cider(), "CIDEr")):
        score, _ = scorer.compute_score(r, h)
        if isinstance(name, list):
            out.update(dict(zip(name, score)))
        else:
            out[name] = score
    return out


def score_set(items, with_captions=True):
    """items: list of (id, hypothesis_raw, refs, is_reference_hypothesis)."""
    em = refined = strict = 0
    hyps, refs = {}, {}
    for key, hyp, rs, _ in items:
        pred = upstream_pred(hyp)
        a, b = answer_match(pred, rs)
        em += a
        refined += b
        strict += run.score_answer(hyp or "", rs)["normalized_em"]
        hyps[key] = pred
        refs[key] = rs
    n = len(items)
    res = {"n": n, "EM1": em / n, "EM1_refined": refined / n, "strict_EM": strict / n}
    if with_captions:
        res.update(caption_scores(hyps, refs))
    return res


def build(eval_set, preds, types, subset=None):
    keep = (lambda q: True) if subset is None else (lambda q: types[q] == subset)
    report = {}
    # official protocol: models vs all refs
    for name, pr in preds.items():
        items = [(f"{q}", pr[q], e["ref_captions"], False) for q, e in eval_set.items() if keep(q)]
        report.setdefault(name, {})["official_all_refs"] = score_set(items)
    # single-reference protocol
    for name in ["reference_ceiling", *preds]:
        per_j = []
        for j in (0, 1):
            items = []
            for q, e in eval_set.items():
                if not keep(q):
                    continue
                r = e["ref_captions"]
                hyp = r[1 - j] if name == "reference_ceiling" else preds[name][q]
                items.append((f"{q}_{j}", hyp, [r[j]], name == "reference_ceiling"))
            per_j.append(score_set(items))
        avg = {k: (per_j[0][k] + per_j[1][k]) / 2 for k in per_j[0] if k != "n"}
        avg["n"] = per_j[0]["n"]
        report.setdefault(name, {})["single_reference"] = avg
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-captions", action="store_true", help="skip BLEU/METEOR/ROUGE/CIDEr (no Java needed)")
    args = parser.parse_args()
    raw = json.loads(EVAL_SET.read_text())
    eval_set = {f"{e['scene_id']}_{e['qid']}": e for e in raw}
    preds = {}
    for name, path in SOURCES.items():
        rows = json.loads(path.read_text())["rows"]
        preds[name] = {f"{r['scene_id']}_{r['qid']}": (r.get("answer") or "") for r in rows}
        missing = set(eval_set) - set(preds[name])
        if missing:
            raise ValueError(f"{name} lacks {len(missing)} predictions")
    types = {f"{r['scene_id']}_{r['qid']}": r["question_type"] for r in json.loads(TYPES_FROM.read_text())["rows"]}
    if args.no_captions:
        global caption_scores
        caption_scores = lambda h, r: {}
    dup = sum(len(set(e["ref_captions"][:2])) == 1 for e in eval_set.values())
    result = {"n_questions": len(eval_set), "questions_with_identical_first_two_refs": dup,
              "questions_with_more_than_two_refs": sum(len(e["ref_captions"]) > 2 for e in eval_set.values()),
              "overall": build(eval_set, preds, types),
              "by_type": {t: build(eval_set, preds, types, t) for t in sorted(set(types.values()))},
              "type_counts": {t: sum(v == t for v in types.values()) for t in sorted(set(types.values()))},
              "notes": ["single_reference: each hypothesis scored against one reference at a time (j=0,1), averaged; "
                        "ceiling hypothesis = the other annotator's reference.",
                        "Upstream rules: prediction cleaned with clean_answer; references used raw, as in calc_scanqa_score.",
                        "Identical reference pairs give the ceiling a free match; they are counted above."]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "reference_ceiling.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: {p: {m: round(v, 4) for m, v in d.items() if m != "n"} for p, d in x.items()}
                      for k, x in result["overall"].items()}, indent=1))


if __name__ == "__main__":
    main()
