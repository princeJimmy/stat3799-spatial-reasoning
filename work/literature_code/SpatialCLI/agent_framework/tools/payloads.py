from __future__ import annotations

from typing import Any


def normalize_points(value: Any) -> list[list[float]]:
    """Validate and clamp normalized 0--999 image points."""
    if not isinstance(value, list):
        return []
    points: list[list[float]] = []
    for point in value:
        if not isinstance(point, list) or len(point) != 2:
            continue
        try:
            points.append(
                [
                    max(0.0, min(999.0, float(point[0]))),
                    max(0.0, min(999.0, float(point[1]))),
                ]
            )
        except (TypeError, ValueError):
            continue
    return points


def image_payload(image: str) -> dict[str, str]:
    """Build the common local-path or inline-image server payload."""
    if image.startswith("data:"):
        return {"image_data_url": image}
    if image.startswith("file://"):
        return {"image_path": image.removeprefix("file://")}
    return {"image_path": image}
