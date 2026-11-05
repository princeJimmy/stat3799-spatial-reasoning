"""Verbatim scalar scoring/parsing from the official VSI-Bench implementation.

Source: vision-x-nyu/thinking-in-space/lmms_eval/tasks/vsibench/utils.py
Commit: 51e089c3ae69b9435e9489058610f5b3964c56a8
Copyright (c) 2024 Vision-X-NYU, Apache-2.0; see results/vsi_v1/THIRD_PARTY_LICENSE.txt.
Adaptation: only the scalar definitions are extracted; wrappers below are new.
The imported scalar functions are intentionally not numerically "corrected".
"""
from functools import partial
import math
import numpy as np

OFFICIAL_COMMIT = '51e089c3ae69b9435e9489058610f5b3964c56a8'

MCA_QUESTION_TYPES = [
    "object_rel_direction_easy",
    "object_rel_direction_medium",
    "object_rel_direction_hard",
    "object_rel_distance",
    "route_planning",
    "obj_appearance_order",
]

NA_QUESTION_TYPES = [
    "object_abs_distance",
    "object_counting",
    "object_size_estimation",
    "room_size_estimation",
]

METRICS_FOR_MCA = {
    "accuracy": "exact_match",
}

METRICS_FOR_NA = {
    "MRA:.5:.95:.05": "partial(mean_relative_accuracy, start=.5, end=.95, interval=.05)",
}

def fuzzy_matching(pred):
    return pred.split(' ')[0].rstrip('.').strip()

def exact_match(pred, target):
    return 1. if pred.lower() == target.lower() else 0.

def abs_dist_norm(pred, target):
    return abs(pred - target) / target

def mean_relative_accuracy(pred, target, start, end, interval):
    num_pts = (end - start) / interval + 2
    conf_intervs = np.linspace(start, end, int(num_pts))
    accuracy = abs_dist_norm(pred, target) <= 1 - conf_intervs
    return accuracy.mean()

WORST_CASE_FOR_METRICS = {
    "accuracy": 0.,
    "MRA:.5:.95:.05": 0.,
}

def to_float(pred):
    try:
        pred = float(pred)
    except BaseException as e:
        pred = None
    return pred

def vsibench_process_results(doc, results):
    
    doc['prediction'] = results[0]
    if doc['question_type'] in MCA_QUESTION_TYPES:
        for key, value in METRICS_FOR_MCA.items():
            doc[key] = eval(value)(fuzzy_matching(doc['prediction']), doc['ground_truth'])
    elif doc['question_type'] in NA_QUESTION_TYPES:
        for key, value in METRICS_FOR_NA.items():
            try:
                doc[key] = eval(value)(to_float(fuzzy_matching(doc['prediction'])), to_float(doc['ground_truth']))
            except TypeError:
                doc[key] = WORST_CASE_FOR_METRICS[key]
    else:
        raise ValueError(f"Unknown question type: {doc['question_type']}")

    return {"vsibench_score": doc}


def is_mc(question_type):
    if question_type in MCA_QUESTION_TYPES:
        return True
    if question_type in NA_QUESTION_TYPES:
        return False
    raise ValueError('Unrecognized VSI question type')


def parsed_answer(prediction, question_type, options=None):
    """Pilot validity check; calls the unchanged upstream first-token parser."""
    parsed = fuzzy_matching(prediction)
    if is_mc(question_type):
        letters = {fuzzy_matching(option).upper() for option in options or []}
        return parsed.upper() if parsed.upper() in letters else None
    value = to_float(parsed)
    return value if value is not None and math.isfinite(value) else None


def score(prediction, question_type, ground_truth):
    doc = dict(question_type=question_type, ground_truth=ground_truth)
    result = vsibench_process_results(doc, [prediction])['vsibench_score']
    return float(result['accuracy'] if is_mc(question_type) else result['MRA:.5:.95:.05'])


def macro_score(rows):
    """Upstream aggregation: subtype means, equal direction-subtype average, eight-task mean."""
    groups = {}
    for row in rows:
        groups.setdefault(row['question_type'], []).append(row['score'])
    means = {name: float(np.mean(values)) for name, values in groups.items()}
    directions = [name for name in means if name.startswith('object_rel_direction_')]
    if directions:
        means['object_rel_direction'] = float(np.mean([means.pop(name) for name in directions]))
    return dict(overall=float(np.mean(list(means.values()))) if means else None, tasks=means)
