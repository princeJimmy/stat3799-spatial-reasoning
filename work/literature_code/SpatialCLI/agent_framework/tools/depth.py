from __future__ import annotations

from typing import Any

import requests

from agent_framework.tools.base import ToolResult, ToolSpec
from agent_framework.tools.payloads import image_payload, normalize_points
from agent_framework.utils.json_utils import compact_json


class DepthTool:
    """One model-visible depth tool with an experiment-selected server backend."""

    def __init__(
        self,
        *,
        relative_url: str,
        metric_url: str,
        backend: str = "metric",
        timeout: float = 1800.0,
    ) -> None:
        if backend not in {"relative", "metric", "both"}:
            raise ValueError(f"Unsupported depth backend: {backend}")
        self.relative_url = relative_url
        self.metric_url = metric_url
        self.backend = backend
        self.timeout = timeout
        fields = (
            "Each result contains depth_m, an estimated camera-axis distance in meters; larger means farther."
            if backend == "metric"
            else "Each result contains depth, a per-image relative value where larger means farther."
            if backend == "relative"
            else "Each result contains depth_m in estimated meters and a relative depth value; larger means farther for both."
        )
        self.spec = ToolSpec(
            tool_id=f"spatialcli_depth_{backend}",
            name="query_depth",
            signature="query_depth(points)",
            description=(
                "Query depth at one or more image points. Pass every point needed for a closer/farther, front/behind, "
                "or distance comparison in one call. Point coordinates are normalized to 0-999 and the number of "
                "points is unrestricted. For named objects, first use query_locate to obtain their center points, "
                f"then query all centers together. {fields} Monocular depth estimates can be noisy: answer directly "
                "when the relative depth is already visually clear, and call this tool only when depth is essential "
                "and genuinely ambiguous."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "points": {
                        "type": "array",
                        "minItems": 1,
                        "description": "One or more [x, y] points in normalized 0-999 coordinates.",
                        "items": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                        },
                    }
                },
                "required": ["points"],
            },
            example={"name": "query_depth", "arguments": {"points": [[320, 480], [700, 510], [510, 260]]}},
            example_observation={
                "result": [
                    {"point_2d": [320, 480], "depth_m": 2.41},
                    {"point_2d": [700, 510], "depth_m": 4.12},
                    {"point_2d": [510, 260], "depth_m": 6.03},
                ]
            },
        )

    def call(self, *, image: str, arguments: dict[str, Any], metadata: dict[str, Any] | None = None) -> ToolResult:
        points = normalize_points(arguments.get("points"))
        if not points:
            return ToolResult(False, compact_json({"error": "missing_points"}), error={"type": "missing_points"})
        raw: dict[str, Any] = {}
        errors: list[dict[str, str]] = []
        relative: list[float | None] = [None] * len(points)
        metric: list[float | None] = [None] * len(points)

        if self.backend in {"relative", "both"}:
            payload = {"points_norm": points, "coord_type": "norm", **image_payload(image)}
            body, error = self._post(self.relative_url, payload)
            raw["relative"] = {"request": payload, "response": body}
            if error:
                errors.append(error)
            else:
                for index, item in enumerate((body or {}).get("points") or []):
                    if index >= len(relative):
                        break
                    value = item.get("depth")
                    if value is None and item.get("depth_normalized") is not None:
                        value = 1000.0 - float(item["depth_normalized"])
                    relative[index] = None if value is None else round(float(value), 3)

        if self.backend in {"metric", "both"}:
            payload = {
                "points_norm": points,
                "coord_type": "norm",
                "window_size": 1,
                "reduction": "center",
                **image_payload(image),
            }
            body, error = self._post(self.metric_url, payload)
            raw["metric"] = {"request": payload, "response": body}
            if error:
                errors.append(error)
            else:
                for index, item in enumerate((body or {}).get("points") or []):
                    if index >= len(metric):
                        break
                    value = item.get("depth_m")
                    metric[index] = None if value is None else round(float(value), 3)

        result = []
        for index, point in enumerate(points):
            item: dict[str, Any] = {"point_2d": point}
            if self.backend in {"relative", "both"} and relative[index] is not None:
                item["depth"] = relative[index]
            if self.backend in {"metric", "both"} and metric[index] is not None:
                item["depth_m"] = metric[index]
            result.append(item)
        compact: dict[str, Any] = {"result": result}
        if errors:
            compact["errors"] = errors
        ok = not errors and all(len(item) > 1 for item in result)
        return ToolResult(
            ok,
            compact_json(compact),
            raw=raw,
            error={"type": "depth_server_error", "items": errors} if errors else None,
        )

    def _post(self, url: str, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
        try:
            response = requests.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            body = response.json()
            if not body.get("ok", True):
                return body, {"type": "server_error", "message": str(body.get("error") or "unknown")}
            return body, None
        except Exception as exc:
            return None, {"type": type(exc).__name__, "message": str(exc)}
