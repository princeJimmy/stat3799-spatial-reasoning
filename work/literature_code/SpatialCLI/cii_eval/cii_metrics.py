from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image
from scipy.optimize import linear_sum_assignment


VALID_DIRECTIONS = {
    "front": 0.0,
    "front-right": math.pi / 4,
    "right": math.pi / 2,
    "back-right": 3 * math.pi / 4,
    "back": math.pi,
    "back-left": 5 * math.pi / 4,
    "left": 3 * math.pi / 2,
    "front-left": 7 * math.pi / 4,
}

AXIS_VECTORS = {
    "+X": np.asarray([1.0, 0.0, 0.0]),
    "-X": np.asarray([-1.0, 0.0, 0.0]),
    "+Y": np.asarray([0.0, 1.0, 0.0]),
    "-Y": np.asarray([0.0, -1.0, 0.0]),
    "+Z": np.asarray([0.0, 0.0, 1.0]),
    "-Z": np.asarray([0.0, 0.0, -1.0]),
}


class MalformedPrediction(ValueError):
    pass


def _finite_number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MalformedPrediction("expected a number")
    value = float(value)
    if not math.isfinite(value):
        raise MalformedPrediction("expected a finite number")
    return value


def _result_list(output: Any) -> list[dict[str, Any]]:
    if not isinstance(output, dict) or not isinstance(output.get("result"), list):
        raise MalformedPrediction("missing result list")
    result = output["result"]
    if not all(isinstance(item, dict) for item in result):
        raise MalformedPrediction("result entries must be objects")
    return result


def _hungarian_mean(similarities: np.ndarray, pred_count: int, ref_count: int) -> float:
    if pred_count == 0 and ref_count == 0:
        return 1.0
    if pred_count == 0 or ref_count == 0:
        return 0.0
    rows, cols = linear_sum_assignment(-similarities)
    return float(similarities[rows, cols].sum() / max(pred_count, ref_count))


def _boxes(output: Any) -> list[np.ndarray]:
    boxes = []
    for item in _result_list(output):
        value = item.get("bbox_2d")
        if not isinstance(value, list) or len(value) != 4:
            raise MalformedPrediction("missing or invalid bbox_2d")
        box = np.asarray([_finite_number(x) for x in value], dtype=np.float64)
        if np.any(box < 0) or np.any(box > 999):
            raise MalformedPrediction("bbox_2d is outside 0-999")
        if box[2] <= box[0] or box[3] <= box[1]:
            raise MalformedPrediction("bbox_2d has non-positive area")
        boxes.append(box)
    return boxes


def locate_similarity(prediction: Any, reference: Any) -> float:
    pred_boxes = _boxes(prediction)
    ref_boxes = _boxes(reference)
    matrix = np.zeros((len(pred_boxes), len(ref_boxes)), dtype=np.float64)
    for i, pred in enumerate(pred_boxes):
        for j, ref in enumerate(ref_boxes):
            x1, y1 = np.maximum(pred[:2], ref[:2])
            x2, y2 = np.minimum(pred[2:], ref[2:])
            intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
            pred_area = (pred[2] - pred[0]) * (pred[3] - pred[1])
            ref_area = (ref[2] - ref[0]) * (ref[3] - ref[1])
            union = pred_area + ref_area - intersection
            matrix[i, j] = intersection / union if union > 0 else 0.0
    return _hungarian_mean(matrix, len(pred_boxes), len(ref_boxes))


def _instance_masks(output: Any, width: int, height: int) -> list[np.ndarray]:
    masks = []
    for item in _result_list(output):
        components = item.get("polygon_2d")
        if not isinstance(components, list) or not components:
            raise MalformedPrediction("missing or invalid polygon_2d")
        mask = np.zeros((height, width), dtype=np.uint8)
        contours = []
        for component in components:
            if not isinstance(component, list) or len(component) < 3:
                raise MalformedPrediction("polygon component needs at least three vertices")
            points = []
            for point in component:
                if not isinstance(point, list) or len(point) != 2:
                    raise MalformedPrediction("invalid polygon vertex")
                x, y = (_finite_number(point[0]), _finite_number(point[1]))
                if x < 0 or x > 999 or y < 0 or y > 999:
                    raise MalformedPrediction("polygon vertex is outside 0-999")
                px = int(round(x / 999.0 * max(1, width - 1)))
                py = int(round(y / 999.0 * max(1, height - 1)))
                points.append([px, py])
            contours.append(np.asarray(points, dtype=np.int32))
        cv2.fillPoly(mask, contours, color=1)
        if not np.any(mask):
            raise MalformedPrediction("polygon rasterizes to an empty mask")
        masks.append(mask.astype(bool))
    return masks


def segment_similarity(prediction: Any, reference: Any, image_path: str | Path) -> float:
    with Image.open(image_path) as image:
        width, height = image.size
    pred_masks = _instance_masks(prediction, width, height)
    ref_masks = _instance_masks(reference, width, height)
    matrix = np.zeros((len(pred_masks), len(ref_masks)), dtype=np.float64)
    for i, pred in enumerate(pred_masks):
        for j, ref in enumerate(ref_masks):
            intersection = np.logical_and(pred, ref).sum(dtype=np.int64)
            union = np.logical_or(pred, ref).sum(dtype=np.int64)
            matrix[i, j] = float(intersection / union) if union else 1.0
    return _hungarian_mean(matrix, len(pred_masks), len(ref_masks))


def _depth_map(output: Any) -> dict[tuple[float, float], float]:
    result: dict[tuple[float, float], float] = {}
    for item in _result_list(output):
        point = item.get("point_2d")
        if not isinstance(point, list) or len(point) != 2:
            raise MalformedPrediction("missing or invalid point_2d")
        key = (_finite_number(point[0]), _finite_number(point[1]))
        if key in result:
            raise MalformedPrediction("duplicated point_2d")
        depth = _finite_number(item.get("depth_m"))
        if depth < 0:
            raise MalformedPrediction("depth_m must be non-negative")
        result[key] = depth
    return result


def depth_similarity(prediction: Any, reference: Any) -> float:
    pred_depths = _depth_map(prediction)
    ref_depths = _depth_map(reference)
    if not ref_depths:
        raise ValueError("reference has no valid depth points")
    if pred_depths.keys() != ref_depths.keys():
        raise MalformedPrediction("predicted points do not exactly match requested points")
    abs_rel = np.mean(
        [abs(pred_depths[p] - target) / max(target, 1e-6) for p, target in ref_depths.items()]
    )
    return float(math.exp(-float(abs_rel)))


def _single_result(output: Any) -> dict[str, Any]:
    result = _result_list(output)
    if len(result) != 1:
        raise MalformedPrediction("pose output must contain exactly one result")
    return result[0]


def object_pose_similarity(prediction: Any, reference: Any) -> float:
    pred_label = _single_result(prediction).get("facing_direction_camera")
    ref_label = _single_result(reference).get("facing_direction_camera")
    if pred_label not in VALID_DIRECTIONS:
        raise MalformedPrediction("unrecognized facing_direction_camera")
    if ref_label not in VALID_DIRECTIONS:
        raise ValueError("reference has an unrecognized facing direction")
    delta = abs(VALID_DIRECTIONS[pred_label] - VALID_DIRECTIONS[ref_label])
    delta = min(delta, 2 * math.pi - delta)
    return float(max(0.0, math.cos(delta)))


def _axis_direction(values: Any) -> np.ndarray:
    if not isinstance(values, list) or not values:
        raise MalformedPrediction("axis set must be nonempty")
    unique_values = list(dict.fromkeys(values))
    if any(value not in AXIS_VECTORS for value in unique_values):
        raise MalformedPrediction("unrecognized signed axis")
    vector = np.sum([AXIS_VECTORS[value] for value in unique_values], axis=0)
    norm = np.linalg.norm(vector)
    if norm == 0:
        raise MalformedPrediction("axis set has zero vector sum")
    return vector / norm


def camera_pose_similarity(prediction: Any, reference: Any) -> float:
    pred = _single_result(prediction)
    ref = _single_result(reference)
    try:
        pred_trans = _axis_direction(pred["position"]["axes"])
        ref_trans = _axis_direction(ref["position"]["axes"])
        pred_rot = _axis_direction([pred["view_rotation"]["dominant_axis"]])
        ref_rot = _axis_direction([ref["view_rotation"]["dominant_axis"]])
    except (KeyError, TypeError) as exc:
        raise MalformedPrediction("missing camera-pose field") from exc
    trans_score = max(0.0, float(np.dot(pred_trans, ref_trans)))
    rot_score = max(0.0, float(np.dot(pred_rot, ref_rot)))
    return (trans_score + rot_score) / 2.0


def score_sample(
    dataset: str,
    prediction: Any,
    reference: Any,
    image_paths: list[str],
) -> tuple[float, str | None]:
    try:
        if dataset == "locate":
            score = locate_similarity(prediction, reference)
        elif dataset == "segment":
            if not image_paths:
                raise ValueError("segment sample has no image")
            score = segment_similarity(prediction, reference, image_paths[0])
        elif dataset == "depth":
            score = depth_similarity(prediction, reference)
        elif dataset == "pose-object":
            score = object_pose_similarity(prediction, reference)
        elif dataset == "pose-camera":
            score = camera_pose_similarity(prediction, reference)
        else:
            raise ValueError(f"unknown dataset: {dataset}")
        return float(min(1.0, max(0.0, score))), None
    except MalformedPrediction as exc:
        return 0.0, str(exc)


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    dataset_names = ["locate", "segment", "depth", "pose-object", "pose-camera"]
    per_dataset: dict[str, Any] = {}
    for name in dataset_names:
        rows = [record for record in records if record.get("dataset") == name]
        scores = [float(record.get("similarity", 0.0)) for record in rows]
        per_dataset[name] = {
            "count": len(rows),
            "cii": 100.0 * float(np.mean(scores)) if scores else None,
            "request_success_rate": (
                float(np.mean([record.get("request_error") is None for record in rows])) if rows else None
            ),
            "parse_success_rate": (
                float(np.mean([record.get("prediction") is not None for record in rows])) if rows else None
            ),
            "strict_json_only_rate": (
                float(np.mean([bool(record.get("strict_json_only")) for record in rows])) if rows else None
            ),
            "post_think_json_only_rate": (
                float(np.mean([bool(record.get("post_think_json_only")) for record in rows])) if rows else None
            ),
            "valid_metric_input_rate": (
                float(np.mean([record.get("metric_error") is None for record in rows])) if rows else None
            ),
        }

    object_cii = per_dataset["pose-object"]["cii"]
    camera_cii = per_dataset["pose-camera"]["cii"]
    pose_cii = None if object_cii is None or camera_cii is None else (object_cii + camera_cii) / 2.0
    main_values = [per_dataset[name]["cii"] for name in ["locate", "segment", "depth"]]
    cii_macro_4 = None
    if pose_cii is not None and all(value is not None for value in main_values):
        cii_macro_4 = float(np.mean([*main_values, pose_cii]))
    five_way_values = [per_dataset[name]["cii"] for name in dataset_names]
    five_way_macro = (
        float(np.mean(five_way_values)) if all(value is not None for value in five_way_values) else None
    )
    return {
        "sample_count": len(records),
        "cii_macro_4_capabilities": cii_macro_4,
        "cii_five_way_macro_diagnostic": five_way_macro,
        "cii_pose": pose_cii,
        "per_dataset": per_dataset,
    }
