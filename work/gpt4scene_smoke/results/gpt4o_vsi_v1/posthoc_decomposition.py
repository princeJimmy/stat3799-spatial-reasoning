"""Describe how changes in sealed item scores change the B contrast."""

from collections import defaultdict
from fractions import Fraction
from math import isclose


def decompose(pred_rows, by_parser, english_ids):
    """Return score means and contributions on the same paired questions.

    Saved item scores have one decimal place on the 0–1 scale. Accumulate
    those decimals exactly so equal M and R changes cancel at the item level.
    """
    arms = ("R", "M")
    predictions = {(r["qid"], r["arm"]): r for r in pred_rows}
    if len(predictions) != len(pred_rows) or not set(english_ids) <= predictions.keys():
        raise ValueError("Duplicate prediction or unknown English-number cell")

    scores = {}
    means = {name: {} for name in (*arms, "effect")}
    for mode, label in (("original", "official"), ("numeric", "extended")):
        analysis = by_parser[mode]
        rows = analysis["per_question"]
        published = analysis["effect"]
        question_ids = {r["qid"] for r in rows}
        if (not rows or len(question_ids) != len(rows) or len(rows) != published["n"]
                or question_ids != set(published["paired_ids"])):
            raise ValueError(f"Unexpected paired question IDs in {mode}")
        values = {}
        for row in rows:
            if set(row["scores"]) != set(arms):
                raise ValueError(f"Incomplete paired B scores for {row['qid']} in {mode}")
            for arm, score in row["scores"].items():
                key = (row["qid"], arm)
                prediction = predictions[key]
                if (prediction["status"] != "ok" or prediction["scene_id"] != row["scene_id"]
                        or prediction["question_type"] != row["question_type"] or not 0 <= score <= 1):
                    raise ValueError(f"Score and sealed observation disagree for {key}")
                values[key] = Fraction(str(score))
        if values.keys() != predictions.keys():
            raise ValueError(f"Scored cells do not match sealed B cells in {mode}")
        scores[label] = values
        n = len(question_ids)
        for arm in arms:
            means[arm][label] = sum(values[qid, arm] for qid in question_ids) * 100 / n
        means["effect"][label] = means["M"][label] - means["R"][label]
        for field, source in (("M", "M"), ("R", "R"), ("effect", "difference")):
            if not isclose(float(means[field][label]), published[source] * 100, abs_tol=1e-10):
                raise ValueError(f"Mean {field} differs from sealed {mode} aggregate")

    for row in means.values():
        row["change"] = row["extended"] - row["official"]
    changes = []
    groups = defaultdict(list)
    changed_arms = defaultdict(set)
    question_gain = defaultdict(Fraction)
    english_effect = other_effect = Fraction(0)
    for key in sorted(predictions):
        qid, arm = key
        before, after = scores["official"][key], scores["extended"][key]
        gain = after - before
        if not gain:
            continue
        task = predictions[key]["question_type"]
        word = key in english_ids
        changes.append(dict(qid=qid, arm=arm, question_type=task, official_score=float(before),
                            extended_score=float(after), english_number_word=word))
        groups[arm, task].append((qid, gain))
        changed_arms[qid].add(arm)
        signed_gain = gain if arm == "M" else -gain
        question_gain[qid] += signed_gain
        if word:
            english_effect += signed_gain * 100 / n
        else:
            other_effect += signed_gain * 100 / n

    contributions = []
    for (arm, task), items in sorted(groups.items()):
        gain = sum(delta for _, delta in items)
        points = gain * 100 / n
        contributions.append(dict(arm=arm, question_type=task, changed_cells=len(items),
                                  score_gain_sum=float(gain), condition_change_points=float(points),
                                  effect_change_points=float(points if arm == "M" else -points),
                                  qids=[qid for qid, _ in items]))
    residual = means["effect"]["change"] - english_effect - other_effect
    if residual:
        raise ValueError("B effect change is not accounted for by the per-cell contributions")
    changed_words = sum(row["english_number_word"] for row in changes)
    return dict(
        n=n, means={name: {k: float(v) for k, v in row.items()} for name, row in means.items()},
        changed_questions=len(changed_arms), changed_cells=len(changes),
        both_conditions_changed=sum(len(v) == 2 for v in changed_arms.values()),
        paired_difference_changed_questions=sum(bool(v) for v in question_gain.values()),
        both_changed_cancelled_questions=sum(len(arms_) == 2 and question_gain[qid] == 0
                                             for qid, arms_ in changed_arms.items()),
        unchanged_english_cells=len(english_ids) - changed_words,
        changed_non_english_cells=len(changes) - changed_words,
        groups=contributions, changes=changes, english_effect_points=float(english_effect),
        other_effect_points=float(other_effect), residual_points=float(residual),
    )
