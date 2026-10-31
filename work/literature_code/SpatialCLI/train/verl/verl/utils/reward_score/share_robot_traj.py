import json

import numpy as np


QWEN_COORD_SIZE = 1000.0


def _final_answer_region(response_str):
    if not isinstance(response_str, str):
        return response_str
    if "</think>" in response_str:
        return response_str.rsplit("</think>", 1)[-1]
    return response_str


def _valid_point(point):
    if hasattr(point, "tolist"):
        point = point.tolist()
    if not isinstance(point, list | tuple) or len(point) != 2:
        return None
    if not all(isinstance(x, int | float) and not isinstance(x, bool) for x in point):
        return None
    parsed = [float(point[0]), float(point[1])]
    if any(x < 0 or x > QWEN_COORD_SIZE for x in parsed):
        return None
    return parsed


def _decode_ground_truth(ground_truth):
    if isinstance(ground_truth, str):
        try:
            parsed = json.loads(ground_truth)
        except json.JSONDecodeError:
            return ground_truth
        if isinstance(parsed, dict):
            return parsed
    return ground_truth


def _points_from_parsed(parsed):
    if not isinstance(parsed, list) or not parsed:
        return []
    points = []
    for item in parsed:
        if not isinstance(item, dict) or set(item.keys()) != {"point_2d", "label"}:
            return []
        if not isinstance(item["label"], str):
            return []
        parsed_point = _valid_point(item["point_2d"])
        if parsed_point is None:
            return []
        points.append(parsed_point)
    return points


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


def parse_trajectory_from_response(response_str):
    response_str = _final_answer_region(response_str)
    parsed_points = []
    for parsed in _iter_json_arrays(response_str):
        points = _points_from_parsed(parsed)
        if points:
            parsed_points = points
    if parsed_points:
        return parsed_points
    return []


def _normalize_points(points):
    return np.array([[float(x) / QWEN_COORD_SIZE, float(y) / QWEN_COORD_SIZE] for x, y in points], dtype=float)


def discrete_frechet_distance(points_a, points_b):
    n = len(points_a)
    m = len(points_b)
    if n == 0 or m == 0:
        return 1.0
    ca = np.full((n, m), -1.0, dtype=float)
    dist_matrix = np.linalg.norm(points_a[:, None, :] - points_b[None, :, :], axis=2)

    def compute_ca(i, j):
        if ca[i, j] > -1.0:
            return ca[i, j]
        if i == 0 and j == 0:
            ca[i, j] = dist_matrix[0, 0]
        elif i == 0:
            ca[i, j] = max(compute_ca(0, j - 1), dist_matrix[i, j])
        elif j == 0:
            ca[i, j] = max(compute_ca(i - 1, 0), dist_matrix[i, j])
        else:
            ca[i, j] = max(
                min(compute_ca(i - 1, j), compute_ca(i - 1, j - 1), compute_ca(i, j - 1)),
                dist_matrix[i, j],
            )
        return ca[i, j]

    return float(compute_ca(n - 1, m - 1))


def compute_score(solution_str, ground_truth, **kwargs):
    ground_truth = _decode_ground_truth(ground_truth)
    pred = parse_trajectory_from_response(solution_str)
    if not pred:
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }

    gt = [_valid_point(point) for point in ground_truth["trajectory"]]
    gt = [point for point in gt if point is not None]
    if not gt:
        score = 0.0
        dfd = 1.0
    else:
        dfd = discrete_frechet_distance(_normalize_points(pred), _normalize_points(gt))
        score = max(0.0, min(1.0, 1.0 - dfd))
    return {
        "score": score,
        "acc": score,
        "pred": json.dumps(pred, ensure_ascii=False),
        "answer_format": "trajectory",
        "format_score": 1.0,
    }
