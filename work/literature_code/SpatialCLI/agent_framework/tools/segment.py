from __future__ import annotations

from typing import Any

import requests

from agent_framework.tools.base import ToolResult, ToolSpec
from agent_framework.tools.payloads import image_payload
from agent_framework.utils.coords import center_of_bbox
from agent_framework.utils.json_utils import compact_json


class SegmentTool:
    def __init__(self, *, url: str, timeout: float = 1800.0):
        self.url = url
        self.timeout = timeout
        self.spec = ToolSpec(
            tool_id="sam3_segment",
            name="query_segment",
            signature="query_segment(query)",
            description=(
                "Segment every visible instance matching a short language description. Use this for exact object "
                "boundaries, occupied regions, shapes, containment, overlap, or placement areas; use query_locate "
                "instead when centers, counts, or simple left/right order are sufficient. Pass a concrete visual "
                "category/attributes only, without closest/leftmost/second relations, and do not pass a box. "
                "All benchmark geometry and tool coordinates use the same normalized 0-999 image space. Each "
                "returned instance contains bbox_2d, point_2d, and polygon_2d in that space. The point is the mask "
                "bounding-box center and is easiest to use for paths or object markers. polygon_2d is a list because "
                "one mask may have disconnected parts. Prefer this tool for object markers, occupied regions, and "
                "boundary-sensitive coordinate tasks. Do not use a mask center or polygon as five-point grasp-finger "
                "geometry or projected 3D cuboid corners. Answer categorical yes-no and relative-depth questions "
                "directly unless an exact boundary is genuinely required. Tools are optional."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Short description of the target instances."}
                },
                "required": ["query"],
            },
            example={"name": "query_segment", "arguments": {"query": "red mug"}},
            example_observation={
                "count": 1,
                "result": [
                    {
                        "bbox_2d": [532, 470, 628, 675],
                        "point_2d": [580, 572],
                        "polygon_2d": [[[548, 475], [605, 472], [623, 516], [609, 670]]],
                    }
                ]
            },
        )

    def call(self, *, image: str, arguments: dict[str, Any], metadata: dict[str, Any] | None = None) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return ToolResult(False, compact_json({"error": "missing_query"}), error={"type": "missing_query"})
        payload = {"query": query, **image_payload(image)}
        try:
            response = requests.post(self.url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            body = response.json()
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            return ToolResult(False, compact_json({"error": error}), error=error)
        result = []
        for item in body.get("result") or []:
            bbox = item.get("bbox_2d")
            polygons = item.get("polygon_2d")
            if bbox is None or not polygons:
                continue
            point = center_of_bbox(bbox)
            result.append(
                {
                    "bbox_2d": bbox,
                    "point_2d": point,
                    "polygon_2d": polygons,
                }
            )
        compact: dict[str, Any] = {"count": len(result), "result": result}
        if not body.get("ok", True):
            compact["error"] = body.get("error") or "segment_server_error"
        return ToolResult(
            bool(body.get("ok", True)),
            compact_json(compact),
            raw={"request": payload, "response": body},
            error=None if body.get("ok", True) else {"type": "segment_server_error", "message": body.get("error")},
        )
