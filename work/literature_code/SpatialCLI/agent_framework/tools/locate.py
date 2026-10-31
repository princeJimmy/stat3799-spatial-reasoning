from __future__ import annotations

from typing import Any

import requests

from agent_framework.tools.base import ToolResult, ToolSpec
from agent_framework.utils.coords import center_of_bbox
from agent_framework.utils.json_utils import compact_json


class LocateTool:
    """Minimal SpatialCLI Locate interface over the configured localization server."""

    def __init__(self, *, url: str, timeout: float = 1800.0):
        self.url = url
        self.timeout = timeout
        self.spec = ToolSpec(
            tool_id="spatialcli_locate",
            name="query_locate",
            signature="query_locate(query)",
            description=(
                "Locate every visible instance matching a short language description. Use this when exact object "
                "positions, centers, boxes, counts, or left/right order depend on reliable grounding. Query a "
                "concrete visual category and attributes only. For 'closest', 'farthest', 'leftmost', or 'second' "
                "questions, do not put that relation in the query: locate all instances of the base category, then "
                "compare their returned centers or query their depths. "
                "All benchmark geometry and tool coordinates use the same normalized 0-999 image space. The tool "
                "returns bbox_2d and point_2d in that space; pass point_2d directly to query_depth when needed. It may return "
                "zero, one, or several instances; do not assume the first instance is the only one. Prefer this tool "
                "for answers that require explicit path points, object markers, or boxes. Answer simple categorical "
                "left/right yes-no questions directly when visually clear. It cannot infer five-point grasp-finger "
                "geometry or projected 3D cuboid corners from a 2D box, so do not treat its center or box corners as "
                "those answers. Tools are optional."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Concrete visual category/attributes, without positional or depth superlatives.",
                    }
                },
                "required": ["query"],
            },
            example={"name": "query_locate", "arguments": {"query": "red mug"}},
            example_observation={
                "count": 1,
                "result": [
                    {
                        "bbox_2d": [532, 470, 628, 675],
                        "point_2d": [580, 572],
                    }
                ],
            },
        )

    def call(self, *, image: str, arguments: dict[str, Any], metadata: dict[str, Any] | None = None) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return ToolResult(False, compact_json({"error": "missing_query"}), error={"type": "missing_query"})
        payload = {
            "image": image,
            "phrase": query,
            "prompt_type": "box_multi",
            "mode": "slow",
            "do_sample": False,
            "temperature": 0.0,
            "metadata": metadata or {},
        }
        try:
            response = requests.post(self.url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            body = response.json()
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            return ToolResult(False, compact_json({"error": error}), error=error)

        raw_items = ((body.get("result") or {}).get("items") or [])
        items = []
        for item in raw_items:
            bbox = item.get("bbox") or item.get("bbox_2d")
            point = item.get("point") or item.get("point_2d") or center_of_bbox(bbox)
            if bbox is not None:
                items.append(
                    {
                        "bbox_2d": bbox,
                        "point_2d": point,
                    }
                )
        compact: dict[str, Any] = {"count": len(items), "result": items}
        if not body.get("ok", True):
            compact["error"] = body.get("error") or "locate_server_error"
        return ToolResult(
            bool(body.get("ok", True)),
            compact_json(compact),
            raw={"request": payload, "response": body},
            error=None if body.get("ok", True) else {"type": "locate_server_error", "detail": body.get("error")},
        )
