# Copyright 2026 Bytedance Ltd. and/or its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""MoBot visual tools backed by the local SpatialCLI server pool."""

from __future__ import annotations

import asyncio
import json
import math
from typing import Any

import requests

from verl.tools.base_tool import BaseTool
from verl.tools.schemas import OpenAIFunctionToolSchema, ToolResponse


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def normalize_points(value: Any) -> list[list[float]]:
    if not isinstance(value, list):
        return []
    points = []
    for point in value:
        if not isinstance(point, list) or len(point) != 2:
            continue
        try:
            points.append([max(0.0, min(999.0, float(point[0]))), max(0.0, min(999.0, float(point[1])))])
        except (TypeError, ValueError):
            continue
    return points


def center_of_bbox(bbox: Any) -> list[int] | None:
    if not isinstance(bbox, list) or len(bbox) != 4:
        return None
    return [round((float(bbox[0]) + float(bbox[2])) / 2), round((float(bbox[1]) + float(bbox[3])) / 2)]


def image_paths(agent_data: Any) -> list[str]:
    """Recover original image paths from the raw multimodal prompt."""
    paths: list[str] = []
    for message in agent_data.messages:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict) or item.get("type") not in {"image", "image_url"}:
                continue
            value = item.get("image") or item.get("image_url")
            if isinstance(value, dict):
                value = value.get("url")
            if value:
                paths.append(str(value).removeprefix("file://"))
    return paths


def select_images(images: list[str], requested: Any) -> tuple[list[str], list[int]]:
    if requested is None:
        indices = list(range(1, len(images) + 1))
    else:
        values = requested if isinstance(requested, list) else [requested]
        indices = []
        for value in values:
            try:
                index = min(max(int(value), 1), len(images))
            except (TypeError, ValueError):
                continue
            if index not in indices:
                indices.append(index)
        if not indices:
            indices = list(range(1, len(images) + 1))
    return [images[index - 1] for index in indices], indices


class MoBotTool(BaseTool):
    supports_multiple_images = False

    def __init__(self, config: dict, tool_schema: OpenAIFunctionToolSchema):
        super().__init__(config, tool_schema)
        self.url = str(config["url"])
        self.timeout = float(config.get("timeout", 1800.0))

    async def execute(self, instance_id: str, parameters: dict[str, Any], **kwargs):
        agent_data = kwargs.get("agent_data")
        images = image_paths(agent_data)
        if not images:
            return ToolResponse(text=compact_json({"error": "missing_images"})), 0.0, {"ok": False}
        arguments = dict(parameters or {})
        requested = arguments.pop("image_indices", None)
        selected, indices = select_images(images, requested)
        try:
            if self.supports_multiple_images:
                result = await asyncio.to_thread(self.call_many, selected, indices, arguments)
            elif len(selected) == 1:
                result = await asyncio.to_thread(self.call_one, selected[0], arguments)
            else:
                calls = await asyncio.gather(
                    *(asyncio.to_thread(self.call_one, image, arguments) for image in selected)
                )
                result = self.merge(calls, indices)
            return ToolResponse(text=compact_json(result)), 0.0, {"ok": "error" not in result}
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            return ToolResponse(text=compact_json({"error": error})), 0.0, {"ok": False, "error": error}

    def post(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = requests.post(self.url, json=payload, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def call_one(self, image: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def call_many(self, images: list[str], indices: list[int], arguments: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def merge(self, calls: list[dict[str, Any]], indices: list[int]) -> dict[str, Any]:
        results, errors = [], []
        for image_index, call in zip(indices, calls, strict=True):
            for item in call.get("result") or []:
                if isinstance(item, dict):
                    results.append({"image_index": image_index, **item})
            if call.get("error") is not None:
                errors.append({"image_index": image_index, "error": call["error"]})
        merged: dict[str, Any] = {"count": len(results), "result": results}
        if errors:
            merged["errors"] = errors
        return merged


class MoBotLocateTool(MoBotTool):
    def call_one(self, image: str, arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return {"error": "missing_query"}
        body = self.post(
            {
                "image": image,
                "phrase": query,
                "prompt_type": "box_multi",
                "mode": "slow",
                "do_sample": False,
                "temperature": 0.0,
                "metadata": {},
            }
        )
        result = []
        for item in ((body.get("result") or {}).get("items") or []):
            bbox = item.get("bbox") or item.get("bbox_2d")
            if bbox is not None:
                result.append({"bbox_2d": bbox, "point_2d": item.get("point") or item.get("point_2d") or center_of_bbox(bbox)})
        output: dict[str, Any] = {"count": len(result), "result": result}
        if not body.get("ok", True):
            output["error"] = body.get("error") or "locate_server_error"
        return output


class MoBotSegmentTool(MoBotTool):
    def call_one(self, image: str, arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return {"error": "missing_query"}
        body = self.post({"image_path": image, "query": query})
        result = []
        for item in body.get("result") or []:
            bbox, polygons = item.get("bbox_2d"), item.get("polygon_2d")
            if bbox is not None and polygons:
                result.append({"bbox_2d": bbox, "point_2d": center_of_bbox(bbox), "polygon_2d": polygons})
        output: dict[str, Any] = {"count": len(result), "result": result}
        if not body.get("ok", True):
            output["error"] = body.get("error") or "segment_server_error"
        return output


class MoBotDepthTool(MoBotTool):
    def call_one(self, image: str, arguments: dict[str, Any]) -> dict[str, Any]:
        points = normalize_points(arguments.get("points"))
        if not points:
            return {"error": "missing_points"}
        body = self.post(
            {
                "image_path": image,
                "points_norm": points,
                "coord_type": "norm",
                "window_size": 1,
                "reduction": "center",
            }
        )
        result = []
        for index, point in enumerate(points):
            source = (body.get("points") or [])[index] if index < len(body.get("points") or []) else {}
            value = source.get("depth_m")
            result.append({"point_2d": point, "depth_m": None if value is None else round(float(value), 3)})
        output: dict[str, Any] = {"result": result}
        if not body.get("ok", True):
            output["error"] = body.get("error") or "depth_server_error"
        return output


VISIBLE_SIDES = ("front", "front-right", "right", "back-right", "back", "back-left", "left", "front-left")
FACING_DIRECTIONS = ("back", "back-left", "left", "front-left", "front", "front-right", "right", "back-right")


def compact_pose_item(source: dict[str, Any]) -> dict[str, Any]:
    if "azimuth_deg" not in source:
        return dict(source)
    sector = int(math.floor(((float(source["azimuth_deg"]) % 360.0) + 22.5) / 45.0)) % 8
    item: dict[str, Any] = {
        "image_index": source.get("image_index"),
        "bbox_2d": source.get("bbox_2d"),
        "visible_side": VISIBLE_SIDES[sector],
        "facing_direction_camera": FACING_DIRECTIONS[sector],
    }
    symmetry_order = source.get("symmetry_order")
    if isinstance(symmetry_order, int) and symmetry_order > 1:
        item["rotational_symmetry"] = {
            "equivalent_directions": symmetry_order,
            "repeat_every_degrees": 360 // symmetry_order,
        }
    return {key: value for key, value in item.items() if value is not None}


class MoBotPoseTool(MoBotTool):
    supports_multiple_images = True

    def call_many(self, images: list[str], indices: list[int], arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return {"error": "missing_query"}
        body = self.post({"images": images, "query": query})
        result = []
        for source in body.get("result") or []:
            item = dict(source)
            for key in ("image_index", "from_image", "to_image"):
                if key in item and 1 <= int(item[key]) <= len(indices):
                    item[key] = indices[int(item[key]) - 1]
            result.append(compact_pose_item(item))
        output: dict[str, Any] = {"result": result}
        if not body.get("ok", True):
            output["error"] = body.get("error") or "pose_server_error"
        return output
