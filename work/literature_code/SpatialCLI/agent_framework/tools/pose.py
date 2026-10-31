from __future__ import annotations

import math
from typing import Any

import requests

from agent_framework.tools.base import ToolResult, ToolSpec
from agent_framework.utils.json_utils import compact_json


VISIBLE_SIDES = ("front", "front-right", "right", "back-right", "back", "back-left", "left", "front-left")
FACING_DIRECTIONS = ("back", "back-left", "left", "front-left", "front", "front-right", "right", "back-right")


def semantic_horizontal_orientation(azimuth_deg: float) -> tuple[str, str]:
    """Convert Orient Anything viewpoint azimuth to two explicit camera-relative labels."""
    sector = int(math.floor(((float(azimuth_deg) % 360.0) + 22.5) / 45.0)) % 8
    return VISIBLE_SIDES[sector], FACING_DIRECTIONS[sector]


def compact_pose_item(source: dict[str, Any]) -> dict[str, Any]:
    if "azimuth_deg" not in source:
        return dict(source)
    visible_side, facing_direction = semantic_horizontal_orientation(float(source["azimuth_deg"]))
    item: dict[str, Any] = {
        "image_index": source.get("image_index"),
        "bbox_2d": source.get("bbox_2d"),
        "visible_side": visible_side,
        "facing_direction_camera": facing_direction,
    }
    symmetry_order = source.get("symmetry_order")
    if isinstance(symmetry_order, int) and symmetry_order > 1:
        item["rotational_symmetry"] = {
            "equivalent_directions": symmetry_order,
            "repeat_every_degrees": 360 // symmetry_order,
        }
    return {key: value for key, value in item.items() if value is not None}


class PoseTool:
    def __init__(self, *, url: str, timeout: float = 1800.0):
        self.url = url
        self.timeout = timeout
        self.spec = ToolSpec(
            tool_id="spatialcli_pose",
            name="query_pose",
            signature="query_pose(query)",
            description=(
                "Query a named object's facing direction in one image, or camera motion across images. "
                "For an object, pass only a short visible description. The result returns visible_side "
                "(the object's side facing the camera) and facing_direction_camera, where front means deeper "
                "into the image, back means toward the camera, and left/right are the viewer's image sides. "
                "For viewpoint change, pass exactly query='camera motion'. Each result describes to_image "
                "relative to from_image. Use position only for questions about the camera's shooting location "
                "or movement; use view_rotation only for questions about where the view turns. direction "
                "directly matches ordinary words such as forward-right, left, up, or clockwise. position.axes "
                "uses signed right-handed coordinates where +X=right, +Y=up, and -Z=forward. "
                "view_rotation.axes is the signed camera-pose rotation and should be used directly only when "
                "answer choices explicitly mention positive/negative X/Y/Z axes; for ordinary turn words use "
                "view_rotation.direction. same-position means no reliable translation. Omit image_indices for "
                "image 2 relative to image 1; reverse them only when the question explicitly asks for image 1 "
                "relative to image 2. Use object mode only for object orientation and camera-motion mode only "
                "for actual viewpoint change; otherwise answer directly."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Object description, or 'camera motion'."}
                },
                "required": ["query"],
            },
            example={"name": "query_pose", "arguments": {"query": "camera motion"}},
            example_observation={
                "result": [
                    {
                        "from_image": 1,
                        "to_image": 2,
                        "position": {"direction": "forward-right", "axes": ["+X", "-Z"]},
                        "view_rotation": {"direction": "right", "axes": ["+Y"], "dominant_axis": "+Y"},
                    }
                ]
            },
            supports_multiple_images=True,
        )

    def call(
        self,
        *,
        image: str | list[str],
        arguments: dict[str, Any],
        metadata: dict[str, Any] | None = None,
    ) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return ToolResult(False, compact_json({"error": "missing_query"}), error={"type": "missing_query"})
        images = [image] if isinstance(image, str) else list(image)
        payload = {"images": images, "query": query}
        try:
            response = requests.post(self.url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            body = response.json()
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            return ToolResult(False, compact_json({"error": error}), error=error)

        selected = list((metadata or {}).get("image_indices") or range(1, len(images) + 1))
        result = []
        for source in body.get("result") or []:
            item = dict(source)
            if "image_index" in item and 1 <= int(item["image_index"]) <= len(selected):
                item["image_index"] = selected[int(item["image_index"]) - 1]
            if "from_image" in item and 1 <= int(item["from_image"]) <= len(selected):
                item["from_image"] = selected[int(item["from_image"]) - 1]
            if "to_image" in item and 1 <= int(item["to_image"]) <= len(selected):
                item["to_image"] = selected[int(item["to_image"]) - 1]
            result.append(compact_pose_item(item))
        compact: dict[str, Any] = {"result": result}
        if not body.get("ok", True):
            compact["error"] = body.get("error") or "pose_server_error"
        return ToolResult(
            bool(body.get("ok", True)),
            compact_json(compact),
            raw={"request": payload, "response": body},
            error=None if body.get("ok", True) else {"type": "pose_server_error", "message": body.get("error")},
        )
