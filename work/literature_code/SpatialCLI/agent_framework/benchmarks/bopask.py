from __future__ import annotations

import json
import math
import re
import statistics
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from agent_framework.benchmarks.offline_cases import OfflineJSONLAdapter, after_thinking


POINT_TAG_RE = re.compile(r"<points\b([^>]*)>", re.IGNORECASE)
POINT_ATTR_RE = re.compile(
    r"\b([xy])(\d*)\s*=\s*[\"']?([-+]?\d+(?:\.\d+)?)[\"']?",
    re.IGNORECASE,
)
PAIR_RE = re.compile(r"\[\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\]")
POINT_ASSIGN_RE = re.compile(
    r"(?P<prefix>\b(?P<axis>[xy])\d*\s*=\s*[\"']?)(?P<value>[-+]?\d+(?:\.\d+)?)(?P<suffix>[\"']?)",
    re.IGNORECASE,
)


def normalize_value(value: float, size: int) -> int:
    return max(0, min(999, round(float(value) / max(1, size) * 1000.0)))


def normalize_answer(answer: str, width: int, height: int) -> str:
    def replace_attribute(match: re.Match[str]) -> str:
        size = width if match.group("axis").lower() == "x" else height
        return f"{match.group('prefix')}{normalize_value(float(match.group('value')), size)}{match.group('suffix')}"

    answer = POINT_ASSIGN_RE.sub(replace_attribute, answer)

    def replace_pair(match: re.Match[str]) -> str:
        x = normalize_value(float(match.group(1)), width)
        y = normalize_value(float(match.group(2)), height)
        return f"[{x}, {y}]"

    return PAIR_RE.sub(replace_pair, answer)


def normalize_question(question: str) -> str:
    question = re.sub(r"\bimage\s+pixel\s+space\b", "image coordinate space", question, flags=re.IGNORECASE)
    question = re.sub(r"\bpixel\s+coordinates\b", "coordinates", question, flags=re.IGNORECASE)
    question = re.sub(r"\bpixel\s+path\b", "path", question, flags=re.IGNORECASE)
    question = re.sub(r"\bpixel\b\s*", "", question, flags=re.IGNORECASE)
    for marker in (" The x and y coordinates", " The coordinates should obey"):
        if marker in question:
            question = question.split(marker, 1)[0].rstrip()
    return question.rstrip()


def parse_points(text: str) -> list[list[float]]:
    text = after_thinking(text or "")
    xml = []
    for attributes in POINT_TAG_RE.findall(text):
        values: dict[str, dict[str, float]] = {}
        for axis, suffix, value in POINT_ATTR_RE.findall(attributes):
            values.setdefault(suffix, {})[axis.lower()] = float(value)
        for suffix in sorted(values, key=lambda value: int(value) if value else 0):
            if "x" in values[suffix] and "y" in values[suffix]:
                xml.append([values[suffix]["x"], values[suffix]["y"]])
    if xml:
        return xml
    pairs = [[float(x), float(y)] for x, y in PAIR_RE.findall(text)]
    if pairs:
        return pairs
    try:
        value = json.loads(text.strip())
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(value, dict):
        value = value.get("bbox") or value.get("object_markers") or value.get("points") or []
    if isinstance(value, list):
        return [list(map(float, point[:2])) for point in value if isinstance(point, list) and len(point) >= 2]
    return []


def _format_coordinate(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{float(value):.6f}".rstrip("0").rstrip(".")


def _format_point(point: list[float]) -> str:
    return f"[{_format_coordinate(point[0])}, {_format_coordinate(point[1])}]"


def canonicalize_bopask_answer(question_type: str, answer: str) -> str:
    """Use one training-demonstrated output syntax per retained BOPASK task."""
    points = parse_points(answer)
    if question_type == "trajectory" and points:
        return f"path: [{', '.join(_format_point(point) for point in points)}]"
    if question_type == "object_rearrangement" and points:
        return f"object markers: [{', '.join(_format_point(point) for point in points)}]"
    return answer


def question_stem(question: str) -> str:
    """Keep the source question, dropping only its inconsistent format suffix."""
    source = normalize_question(question)
    source = re.split(r"\s+Your response should\b", source, maxsplit=1, flags=re.IGNORECASE)[0]
    source = re.split(r"\s+Output all the object coordinates\b", source, maxsplit=1, flags=re.IGNORECASE)[0]
    source = re.sub(r"[,.;]?\s*output (?:its|all)(?:\s+\w+){0,3}\s+coordinates.*$", "", source, flags=re.IGNORECASE)
    source = re.sub(r"[,.;]?\s*(?:path|object markers):\s*\[\]\s*$", "", source, flags=re.IGNORECASE)
    source = source.rstrip(" .")
    return source if source.endswith("?") else f"{source}."


def normalize_bopask_question(question_type: str, question: str) -> str:
    """Remove source-specific XML/JSON variants while retaining task semantics."""
    source = question_stem(question)
    if question_type == "trajectory":
        return f"{source} Output only: path: [[x1, y1], [x2, y2], ...]."
    if question_type == "object_rearrangement":
        return f"{source} Output only: object markers: [[x1, y1], ...]."
    return source


def point_distance(a: list[float], b: list[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def valid_normalized_points(points: list[list[float]]) -> bool:
    return all(0.0 <= coordinate <= 999.0 for point in points for coordinate in point[:2])


def to_unit_coordinates(points: list[list[float]]) -> list[list[float]]:
    """Convert only within the scorer; stored prompts/answers stay Qwen 0--999."""
    return [[x / 1000.0, y / 1000.0] for x, y in points]


def chamfer_score(prediction: list[list[float]], target: list[list[float]], threshold: float = 0.15) -> float:
    """SpaceTools symmetric Chamfer score for trajectory and rearrangement."""
    def mean_nearest(source: list[list[float]], candidates: list[list[float]]) -> float:
        return sum(min(point_distance(point, candidate) for candidate in candidates) for point in source) / len(source)

    distance = (mean_nearest(prediction, target) + mean_nearest(target, prediction)) / 2.0
    return max(0.0, 1.0 - distance / threshold)


def normalized_dtw_distance(prediction: list[list[float]], target: list[list[float]]) -> float:
    """Order-sensitive DTW distance, normalized by the selected warping-path length."""
    if not prediction or not target:
        return math.inf
    rows, columns = len(prediction), len(target)
    costs = [[math.inf] * (columns + 1) for _ in range(rows + 1)]
    steps = [[0] * (columns + 1) for _ in range(rows + 1)]
    costs[0][0] = 0.0
    for row in range(1, rows + 1):
        for column in range(1, columns + 1):
            previous_row, previous_column = min(
                ((row - 1, column), (row, column - 1), (row - 1, column - 1)),
                key=lambda position: (costs[position[0]][position[1]], steps[position[0]][position[1]]),
            )
            costs[row][column] = costs[previous_row][previous_column] + point_distance(
                prediction[row - 1], target[column - 1]
            )
            steps[row][column] = steps[previous_row][previous_column] + 1
    return costs[rows][columns] / steps[rows][columns]


def trajectory_observation_metrics(
    prediction: list[list[float]], target: list[list[float]], threshold: float = 0.15
) -> dict[str, float]:
    """BOPASK README-style ordered trajectory diagnostics; lower raw errors are better."""
    if not prediction or not target:
        return {
            "normalized_dtw": math.inf,
            "endpoint_error": math.inf,
            "startpoint_error": math.inf,
            "dtw_score": 0.0,
            "endpoint_score": 0.0,
            "ordered_score": 0.0,
        }
    dtw = normalized_dtw_distance(prediction, target)
    endpoint = point_distance(prediction[-1], target[-1])
    startpoint = point_distance(prediction[0], target[0])
    dtw_score = max(0.0, 1.0 - dtw / threshold)
    endpoint_score = max(0.0, 1.0 - endpoint / threshold)
    return {
        "normalized_dtw": dtw,
        "endpoint_error": endpoint,
        "startpoint_error": startpoint,
        "dtw_score": dtw_score,
        "endpoint_score": endpoint_score,
        "ordered_score": (dtw_score + endpoint_score) / 2.0,
    }


@lru_cache(maxsize=1024)
def _load_mask(path: str) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("L").copy()


def _point_in_mask(point: list[float], mask_path: str) -> bool:
    mask = _load_mask(mask_path)
    x = min(mask.width - 1, max(0, round(point[0] / 999.0 * (mask.width - 1))))
    y = min(mask.height - 1, max(0, round(point[1] / 999.0 * (mask.height - 1))))
    return mask.getpixel((x, y)) > 0


def point_in_mask_observation(
    prediction: list[list[float]], target: list[list[float]], mask_paths: list[str]
) -> dict[str, Any]:
    """Score unordered markers against the GT-identified object masks.

    Each GT marker defines one required object slot through the masks that contain
    it. Maximum bipartite matching then assigns predicted markers to those slots.
    Extra and missing markers are penalized through the larger point-count divisor.
    """
    usable_masks = [
        str(path)
        for path in mask_paths
        if Path(path).is_file() and "rearrange_target" not in Path(path).name
    ]
    if not target or not usable_masks:
        return {"available": False, "reason": "missing_target_or_masks"}
    target_masks = [
        [index for index, path in enumerate(usable_masks) if _point_in_mask(point, path)]
        for point in target
    ]
    if any(not memberships for memberships in target_masks):
        return {"available": False, "reason": "mask_does_not_cover_every_gt_marker"}

    adjacency = [
        [
            target_index
            for target_index, memberships in enumerate(target_masks)
            if any(_point_in_mask(point, usable_masks[mask_index]) for mask_index in memberships)
        ]
        for point in prediction
    ]
    matched_prediction: dict[int, int] = {}

    def assign(prediction_index: int, visited: set[int]) -> bool:
        for target_index in adjacency[prediction_index]:
            if target_index in visited:
                continue
            visited.add(target_index)
            previous = matched_prediction.get(target_index)
            if previous is None or assign(previous, visited):
                matched_prediction[target_index] = prediction_index
                return True
        return False

    matched = sum(assign(index, set()) for index in range(len(prediction)))
    denominator = max(len(prediction), len(target))
    return {
        "available": True,
        "accuracy": matched / denominator if denominator else 0.0,
        "matched_markers": matched,
        "prediction_count": len(prediction),
        "target_count": len(target),
        "mask_count": len(usable_masks),
    }


class BOPASKAdapter(OfflineJSONLAdapter):
    family = ""

    def score(self, case, answer: str) -> dict[str, Any]:
        question_type = str(case.raw.get("question_type") or "")
        subtype = str(case.raw.get("question_subtype") or "")
        group = f"{question_type}/{subtype}"
        gold_text = str(case.raw.get("answer") or "")
        prediction = parse_points(answer)
        gold = parse_points(gold_text)
        parsed: dict[str, Any] = {"prediction": prediction, "answer": gold}
        unit_prediction = to_unit_coordinates(prediction)
        unit_gold = to_unit_coordinates(gold)
        if question_type == "trajectory":
            valid = bool(prediction) and bool(gold)
            chamfer = chamfer_score(unit_prediction, unit_gold) if valid else 0.0
            value = 100.0 * chamfer
            parsed["symmetric_chamfer_score@0.15"] = chamfer
            parsed["trajectory_observation"] = trajectory_observation_metrics(unit_prediction, unit_gold)
            metric, direction = "symmetric_chamfer_score_percent@0.15", "higher_is_better"
        elif question_type == "object_rearrangement":
            valid = bool(prediction) and bool(gold)
            chamfer = chamfer_score(unit_prediction, unit_gold) if valid else 0.0
            value = 100.0 * chamfer
            parsed["symmetric_chamfer_score@0.15"] = chamfer
            parsed["point_in_mask_observation"] = point_in_mask_observation(
                prediction, gold, [str(path) for path in case.raw.get("masks") or []]
            )
            metric, direction = "symmetric_chamfer_score_percent@0.15", "higher_is_better"
        else:
            valid, value, metric, direction = False, 0.0, "unsupported", "higher_is_better"
        return {
            "metric": metric,
            "score_direction": direction,
            "score": value,
            "valid_prediction": valid,
            "group": group,
            "source": case.raw.get("source"),
            "parsed": parsed,
        }

    def summarize(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        grouped: dict[str, list[float]] = {}
        by_type: dict[str, list[float]] = {}
        by_source: dict[str, list[float]] = {}
        trajectory_metrics: dict[str, list[float]] = {}
        mask_accuracies: list[float] = []
        mask_total = 0
        for row in rows:
            score = row.get("score") or {}
            value = score.get("score")
            if not isinstance(value, (int, float)):
                continue
            group = str(score.get("group") or "unknown")
            grouped.setdefault(group, []).append(float(value))
            by_type.setdefault(group.split("/", 1)[0], []).append(float(value))
            source = score.get("source") or (row.get("source_metadata") or {}).get("source")
            if source:
                by_source.setdefault(str(source), []).append(float(value))
            parsed = score.get("parsed") or {}
            trajectory = parsed.get("trajectory_observation") if isinstance(parsed, dict) else None
            if isinstance(trajectory, dict):
                for key, metric_value in trajectory.items():
                    if isinstance(metric_value, (int, float)) and math.isfinite(float(metric_value)):
                        trajectory_metrics.setdefault(key, []).append(float(metric_value))
            mask = parsed.get("point_in_mask_observation") if isinstance(parsed, dict) else None
            if isinstance(mask, dict):
                mask_total += 1
                accuracy = mask.get("accuracy")
                if mask.get("available") and isinstance(accuracy, (int, float)):
                    mask_accuracies.append(float(accuracy))
        type_scores = {key: statistics.mean(values) for key, values in by_type.items() if values}
        directions = {
            str(score.get("group") or "unknown").split("/", 1)[0]: score.get("score_direction", "higher_is_better")
            for row in rows
            if isinstance((score := row.get("score")), dict)
        }
        supplementary_metrics = {
            "trajectory_normalized_dtw": statistics.mean(trajectory_metrics["normalized_dtw"])
            if trajectory_metrics.get("normalized_dtw")
            else None,
            "trajectory_endpoint_error": statistics.mean(trajectory_metrics["endpoint_error"])
            if trajectory_metrics.get("endpoint_error")
            else None,
            "trajectory_startpoint_error": statistics.mean(trajectory_metrics["startpoint_error"])
            if trajectory_metrics.get("startpoint_error")
            else None,
            "trajectory_dtw_score_percent@0.15": 100.0 * statistics.mean(trajectory_metrics["dtw_score"])
            if trajectory_metrics.get("dtw_score")
            else None,
            "trajectory_endpoint_score_percent@0.15": 100.0 * statistics.mean(trajectory_metrics["endpoint_score"])
            if trajectory_metrics.get("endpoint_score")
            else None,
            "trajectory_ordered_score_percent@0.15": 100.0 * statistics.mean(trajectory_metrics["ordered_score"])
            if trajectory_metrics.get("ordered_score")
            else None,
            "object_point_in_mask_accuracy_percent": 100.0 * statistics.mean(mask_accuracies)
            if mask_accuracies
            else None,
        }
        return {
            "metric": "spacetools_bopask_compatible",
            "overall": statistics.mean(type_scores.values()) if len(set(directions.values())) <= 1 and type_scores else None,
            "question_type_scores": type_scores,
            "question_type_score_directions": directions,
            "subtype_scores": {key: statistics.mean(values) for key, values in grouped.items() if values},
            "source_scores": {key: statistics.mean(values) for key, values in by_source.items() if values},
            "primary_metrics": {},
            "supplementary_metrics": {key: value for key, value in supplementary_metrics.items() if value is not None},
            "supplementary_metric_counts": {
                "trajectory": len(trajectory_metrics.get("ordered_score", [])),
                "object_point_in_mask_available": len(mask_accuracies),
                "object_point_in_mask_total": mask_total,
            },
        }


class BOPASKTrajectoryAdapter(BOPASKAdapter):
    name = "BOPASK-Trajectory"
    aliases = {"BOPASK-Trajectory", "bopask-trajectory"}
    jsonl_names = ("BOPASK-Trajectory",)
    jsonl_paths = ("BOPASK/subsets/Trajectory.jsonl",)


class BOPASKObjectRearrangementAdapter(BOPASKAdapter):
    name = "BOPASK-Object-Rearrangement"
    aliases = {"BOPASK-Object-Rearrangement", "bopask-object-rearrangement"}
    jsonl_names = ("BOPASK-Object-Rearrangement",)
    jsonl_paths = ("BOPASK/subsets/Object-Rearrangement.jsonl",)
