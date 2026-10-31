from __future__ import annotations

import ast
import base64
import mimetypes
import os
import re
from pathlib import Path
from typing import Any


POINT_RE = re.compile(r'"point_2d"\s*:\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]')
BOX_RE = re.compile(
    r"\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]"
)


def clamp_999(value: float) -> int:
    return max(0, min(999, round(float(value))))


def normalize_image_url(path_or_url: str) -> str:
    value = str(path_or_url)
    if value.startswith(("http://", "https://", "data:")):
        return value
    path = Path(value.removeprefix("file://")).resolve()
    if os.getenv("INLINE_LOCAL_IMAGES", "").lower() in {"1", "true", "yes"}:
        mime, _ = mimetypes.guess_type(path.name)
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime or 'application/octet-stream'};base64,{encoded}"
    return "file://" + str(path)


def center_of_bbox(bbox: list[Any] | None) -> list[int] | None:
    if not isinstance(bbox, list) or len(bbox) != 4:
        return None
    try:
        x1, y1, x2, y2 = [float(v) for v in bbox]
    except Exception:
        return None
    return [clamp_999((x1 + x2) / 2.0), clamp_999((y1 + y2) / 2.0)]


def parse_points(text: str) -> list[list[float]]:
    points: list[list[float]] = []
    for match in POINT_RE.finditer(text or ""):
        points.append([float(match.group(1)), float(match.group(2))])
    if points:
        return points
    try:
        parsed = ast.literal_eval((text or "").strip())
    except Exception:
        return []
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []
    for item in parsed:
        if isinstance(item, dict) and isinstance(item.get("point_2d"), list) and len(item["point_2d"]) == 2:
            try:
                points.append([float(item["point_2d"][0]), float(item["point_2d"][1])])
            except Exception:
                pass
    return points


def parse_box(text: str) -> list[float] | None:
    match = BOX_RE.search(text or "")
    if not match:
        return None
    vals = [float(match.group(i)) for i in range(1, 5)]
    return vals


def point_to_pixel(point: list[float], width: int, height: int) -> list[float]:
    x, y = float(point[0]), float(point[1])
    if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
        return [x * width, y * height]
    return [x / 1000.0 * width, y / 1000.0 * height]


def point_answer(point: list[Any], label: str = "point_1") -> str:
    return '[{"point_2d":[%d,%d],"label":"%s"}]' % (clamp_999(float(point[0])), clamp_999(float(point[1])), label)
