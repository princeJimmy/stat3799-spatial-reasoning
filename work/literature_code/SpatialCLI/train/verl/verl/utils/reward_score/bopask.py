from __future__ import annotations

import json
import math
import re
from typing import Any


POINT_TAG_RE = re.compile(r"<points\b([^>]*)>", re.IGNORECASE)
POINT_ATTR_RE = re.compile(
    r"\b([xy])(\d*)\s*=\s*[\"']?([-+]?\d+(?:\.\d+)?)[\"']?",
    re.IGNORECASE,
)
PAIR_RE = re.compile(r"\[\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\]")


def finite_float(value: Any) -> float | None:
    """Convert a coordinate to a finite float, rejecting malformed model output."""
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def after_thinking(text: str) -> str:
    """Match SpatialCLI's final-answer region exactly."""
    return re.split(r"</\s*think\s*>", text, flags=re.IGNORECASE)[-1]


def parse_points(text: str) -> list[list[float]]:
    """Parse the XML, bracket-pair, and JSON forms accepted by BOPASK."""
    text = after_thinking(text or "")
    xml = []
    for attributes in POINT_TAG_RE.findall(text):
        values: dict[str, dict[str, float]] = {}
        for axis, suffix, value in POINT_ATTR_RE.findall(attributes):
            parsed = finite_float(value)
            if parsed is not None:
                values.setdefault(suffix, {})[axis.lower()] = parsed
        for suffix in sorted(values, key=lambda value: int(value) if value else 0):
            if "x" in values[suffix] and "y" in values[suffix]:
                xml.append([values[suffix]["x"], values[suffix]["y"]])
    if xml:
        return xml

    try:
        value = json.loads(text.strip())
    except (ValueError, TypeError, RecursionError):
        pass
    else:
        if isinstance(value, dict):
            value = value.get("bbox") or value.get("object_markers") or value.get("points") or []
        if not isinstance(value, list):
            return []
        points = []
        for point in value:
            if not isinstance(point, list) or len(point) < 2:
                return []
            x, y = (finite_float(coordinate) for coordinate in point[:2])
            if x is None or y is None:
                return []
            points.append([x, y])
        return points

    pairs = []
    for x, y in PAIR_RE.findall(text):
        parsed_x, parsed_y = finite_float(x), finite_float(y)
        if parsed_x is not None and parsed_y is not None:
            pairs.append([parsed_x, parsed_y])
    return pairs


def point_distance(a: list[float], b: list[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def to_unit_coordinates(points: list[list[float]]) -> list[list[float]]:
    return [[x / 1000.0, y / 1000.0] for x, y in points]


def chamfer_score(
    prediction: list[list[float]],
    target: list[list[float]],
    threshold: float = 0.15,
) -> float:
    """SpatialCLI's symmetric Chamfer reward at the BOPASK threshold."""

    def mean_nearest(source: list[list[float]], candidates: list[list[float]]) -> float:
        return sum(min(point_distance(point, candidate) for candidate in candidates) for point in source) / len(source)

    distance = (mean_nearest(prediction, target) + mean_nearest(target, prediction)) / 2.0
    return max(0.0, 1.0 - distance / threshold)


def compute_score(solution_str: str, ground_truth: str, **_: Any) -> dict[str, Any]:
    """Return the canonical BOPASK score on the RL-native 0--1 scale."""
    prediction = parse_points(solution_str)
    target = parse_points(ground_truth)
    valid = bool(prediction) and bool(target)
    score = chamfer_score(to_unit_coordinates(prediction), to_unit_coordinates(target)) if valid else 0.0
    return {
        "score": score,
        "acc": score,
        "pred": json.dumps(prediction, ensure_ascii=False),
        "answer_format": "points" if prediction else "none",
        "format_score": float(bool(prediction)),
    }
