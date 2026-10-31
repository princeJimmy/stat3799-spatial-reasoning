import math
import json


DIST_THRESHOLD = 100


def _valid_point(point):
    if not isinstance(point, list | tuple) or len(point) != 2:
        return None
    if not all(isinstance(x, int | float) and not isinstance(x, bool) for x in point):
        return None
    try:
        parsed = [float(point[0]), float(point[1])]
    except (TypeError, ValueError):
        return None
    if any(c < 0 or c > 1000 for c in parsed):
        return None
    return parsed


def _point_from_json_array(parsed):
    if not isinstance(parsed, list) or len(parsed) != 1:
        return None
    item = parsed[0]
    if not isinstance(item, dict) or set(item.keys()) != {"point_2d", "label"}:
        return None
    if not isinstance(item["label"], str):
        return None
    return _valid_point(item["point_2d"])


def _iter_json_arrays(response_str):
    decoder = json.JSONDecoder()
    for start, char in enumerate(response_str):
        if char != "[":
            continue
        try:
            parsed, _ = decoder.raw_decode(response_str[start:])
        except (json.JSONDecodeError, ValueError, OverflowError):
            continue
        yield parsed


def _parse_last_point_json(response_str):
    point = None
    for parsed in _iter_json_arrays(response_str):
        parsed_point = _point_from_json_array(parsed)
        if parsed_point is not None:
            point = parsed_point
    return point


def _final_answer_region(response_str):
    """Ignore chain-of-thought before the final </think> tag when present."""
    if not isinstance(response_str, str):
        return response_str
    if "</think>" in response_str:
        return response_str.rsplit("</think>", 1)[-1]
    return response_str


def parse_point_from_response(response_str):
    response_str = _final_answer_region(response_str)
    point = _parse_last_point_json(response_str)
    if point is not None:
        return point
    return None


def decode_ground_truth(ground_truth):
    if isinstance(ground_truth, str):
        try:
            parsed = json.loads(ground_truth)
        except json.JSONDecodeError:
            return ground_truth
        if isinstance(parsed, dict):
            return parsed
    return ground_truth


def compute_score(solution_str, ground_truth, **kwargs):
    ground_truth = decode_ground_truth(ground_truth)
    pred = parse_point_from_response(solution_str)
    if pred is None:
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }

    gt_points = [[float(p[0]), float(p[1])] for p in ground_truth["points"]]
    min_dist = min(math.sqrt((pred[0] - gt[0]) ** 2 + (pred[1] - gt[1]) ** 2) for gt in gt_points)
    score = max(0.0, 1.0 - min_dist / DIST_THRESHOLD)
    return {
        "score": score,
        "acc": score,
        "pred": json.dumps(pred, ensure_ascii=False),
        "answer_format": "point_2d",
        "format_score": 1.0,
    }
