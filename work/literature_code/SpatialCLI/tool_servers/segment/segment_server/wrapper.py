from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from PIL import Image


REPO_ROOT = Path(__file__).resolve().parents[3]
SAM3_REPO = Path(os.environ.get("SAM3_REPO", REPO_ROOT / "tool_servers" / "third_party" / "sam3"))
DEFAULT_CHECKPOINT = Path(
    os.environ.get("SAM3_CHECKPOINT", REPO_ROOT / "models" / "specialist_model" / "sam3" / "sam3.pt")
)
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "DISK_CACHE_DIR",
        REPO_ROOT / "outputs" / "cache" / "sam3",
    )
)


@dataclass
class LoadedImage:
    image: Image.Image
    content_hash: str


@dataclass
class SegmentResult:
    result: list[dict[str, Any]]
    image_size: tuple[int, int]
    cached: bool


def _read_image(
    image_path: str | None,
    image_base64: str | None,
    image_data_url: str | None,
) -> LoadedImage:
    if image_path:
        path = Path(image_path)
        if not path.is_file():
            raise FileNotFoundError(str(path))
        raw = path.read_bytes()
    else:
        value = image_base64 or image_data_url
        if not value:
            raise ValueError("No image provided.")
        if value.startswith("data:"):
            match = re.match(r"^data:[^;]+;base64,(.*)$", value, flags=re.DOTALL)
            if not match:
                raise ValueError("Invalid image data URL.")
            value = match.group(1)
        raw = base64.b64decode(value, validate=False)
    return LoadedImage(Image.open(io.BytesIO(raw)).convert("RGB"), hashlib.sha256(raw).hexdigest())


def _normalize_bbox(box: np.ndarray, width: int, height: int) -> list[int]:
    scale = np.asarray([999.0 / max(1, width - 1), 999.0 / max(1, height - 1)] * 2)
    values = np.rint(np.asarray(box, dtype=np.float64) * scale).astype(np.int64)
    values = np.clip(values, 0, 999)
    return [int(x) for x in values]


def _mask_iou(left: np.ndarray, right: np.ndarray) -> float:
    union = np.logical_or(left, right).sum()
    return 1.0 if union == 0 else float(np.logical_and(left, right).sum() / union)


def _normalize_points(points: np.ndarray, width: int, height: int) -> list[list[int]]:
    polygon: list[list[int]] = []
    for x, y in points:
        nx = int(np.clip(round(float(x) / max(1, width - 1) * 999.0), 0, 999))
        ny = int(np.clip(round(float(y) / max(1, height - 1) * 999.0), 0, 999))
        if not polygon or polygon[-1] != [nx, ny]:
            polygon.append([nx, ny])
    if len(polygon) > 1 and polygon[0] == polygon[-1]:
        polygon.pop()
    return polygon


def _rasterize_normalized_polygon(
    polygon: list[list[int]],
    *,
    width: int,
    height: int,
    crop: tuple[int, int, int, int] | None = None,
) -> np.ndarray:
    if crop is None:
        x0, y0, crop_width, crop_height = 0, 0, width, height
    else:
        x0, y0, crop_width, crop_height = crop
    canvas = np.zeros((crop_height, crop_width), dtype=np.uint8)
    if len(polygon) < 3:
        return canvas.astype(bool)
    points = np.asarray(
        [
            [
                int(round(x / 999.0 * max(1, width - 1))) - x0,
                int(round(y / 999.0 * max(1, height - 1))) - y0,
            ]
            for x, y in polygon
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(canvas, [points], 1)
    return canvas.astype(bool)


def _adaptive_polygon(
    contour: np.ndarray,
    component_mask: np.ndarray,
    *,
    offset_x: int,
    offset_y: int,
    image_width: int,
    image_height: int,
    target_iou: float,
    max_vertices: int,
) -> tuple[list[list[int]], float]:
    """Minimize returned vertices subject to rasterized-mask IoU."""
    perimeter = max(float(cv2.arcLength(contour, True)), 1.0)
    original_count = len(contour)
    candidates: dict[tuple[tuple[int, int], ...], tuple[list[list[int]], float]] = {}

    # Log-spaced epsilon search finds the strongest Douglas-Peucker
    # simplification that still meets the mask-IoU constraint.
    ratios = np.concatenate(([0.0], np.geomspace(1e-5, 0.25, 72)))
    for ratio in ratios:
        approx = cv2.approxPolyDP(contour, perimeter * float(ratio), True)
        points = approx[:, 0, :] if approx.ndim == 3 else approx
        if len(points) < 3 or len(points) > max(original_count, max_vertices * 8):
            continue
        points = points + np.asarray([offset_x, offset_y])
        polygon = _normalize_points(points, image_width, image_height)
        if len(polygon) < 3:
            continue
        key = tuple((point[0], point[1]) for point in polygon)
        if key in candidates:
            continue
        raster = _rasterize_normalized_polygon(
            polygon,
            width=image_width,
            height=image_height,
            crop=(offset_x, offset_y, component_mask.shape[1], component_mask.shape[0]),
        )
        candidates[key] = (polygon, _mask_iou(component_mask, raster))

    feasible = [value for value in candidates.values() if value[1] >= target_iou and len(value[0]) <= max_vertices]
    if feasible:
        polygon, quality = min(feasible, key=lambda value: (len(value[0]), -value[1]))
    else:
        bounded = [value for value in candidates.values() if len(value[0]) <= max_vertices]
        pool = bounded or list(candidates.values())
        polygon, quality = max(pool, key=lambda value: (value[1], -len(value[0])))
        if len(polygon) > max_vertices:
            pick = np.linspace(0, len(polygon) - 1, max_vertices, dtype=np.int64)
            polygon = [polygon[index] for index in pick]
            quality = _mask_iou(
                component_mask,
                _rasterize_normalized_polygon(
                    polygon,
                    width=image_width,
                    height=image_height,
                    crop=(offset_x, offset_y, component_mask.shape[1], component_mask.shape[0]),
                ),
            )

    # Greedy Visvalingam-style removal catches simplifications not represented
    # by one global Douglas-Peucker epsilon. Every accepted removal is checked
    # against the actual normalized polygon that the LLM will receive.
    changed = True
    while changed and len(polygon) > 3:
        changed = False
        areas = []
        for index in range(len(polygon)):
            prev = np.asarray(polygon[index - 1], dtype=np.float64)
            cur = np.asarray(polygon[index], dtype=np.float64)
            nxt = np.asarray(polygon[(index + 1) % len(polygon)], dtype=np.float64)
            left = cur - prev
            right = nxt - prev
            cross = float(left[0] * right[1] - left[1] * right[0])
            areas.append((abs(cross), index))
        for _, index in sorted(areas):
            candidate = polygon[:index] + polygon[index + 1 :]
            candidate_iou = _mask_iou(
                component_mask,
                _rasterize_normalized_polygon(
                    candidate,
                    width=image_width,
                    height=image_height,
                    crop=(offset_x, offset_y, component_mask.shape[1], component_mask.shape[0]),
                ),
            )
            if candidate_iou >= target_iou:
                polygon = candidate
                quality = candidate_iou
                changed = True
                break
    return polygon, quality


def mask_to_polygons(
    mask: np.ndarray,
    *,
    max_vertices: int,
    min_component_area: int,
    target_iou: float,
) -> tuple[list[list[list[int]]], dict[str, Any]]:
    height, width = mask.shape
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    polygons: list[tuple[float, list[list[int]], float, int]] = []
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < min_component_area:
            continue
        x, y, component_width, component_height = cv2.boundingRect(contour)
        local_contour = contour.copy()
        local_contour[:, 0, 0] -= x
        local_contour[:, 0, 1] -= y
        component_mask = np.zeros((component_height, component_width), dtype=np.uint8)
        cv2.drawContours(component_mask, [local_contour], -1, 1, thickness=-1)
        component_mask = component_mask.astype(bool) & mask[y : y + component_height, x : x + component_width].astype(bool)
        polygon, quality = _adaptive_polygon(
            local_contour,
            component_mask,
            offset_x=x,
            offset_y=y,
            image_width=width,
            image_height=height,
            target_iou=target_iou,
            max_vertices=max_vertices,
        )
        if len(polygon) >= 3:
            polygons.append((area, polygon, quality, len(contour)))
    polygons.sort(key=lambda item: item[0], reverse=True)
    returned = [polygon for _, polygon, _, _ in polygons]
    union = np.zeros_like(mask, dtype=bool)
    for polygon in returned:
        union |= _rasterize_normalized_polygon(polygon, width=width, height=height)
    stats = {
        "polygon_iou": _mask_iou(mask.astype(bool), union),
        "contour_vertices": sum(count for _, _, _, count in polygons),
        "polygon_vertices": sum(len(polygon) for polygon in returned),
        "component_ious": [quality for _, _, quality, _ in polygons],
    }
    return returned, stats


def _deduplicate(order: np.ndarray, masks: np.ndarray, threshold: float = 0.9) -> list[int]:
    keep: list[int] = []
    for index in order.tolist():
        candidate = masks[index].astype(bool)
        duplicate = False
        for kept_index in keep:
            other = masks[kept_index].astype(bool)
            union = np.logical_or(candidate, other).sum()
            iou = 0.0 if union == 0 else float(np.logical_and(candidate, other).sum() / union)
            if iou >= threshold:
                duplicate = True
                break
        if not duplicate:
            keep.append(index)
    return keep


class Sam3SegmentWrapper:
    def __init__(
        self,
        *,
        checkpoint: str | Path = DEFAULT_CHECKPOINT,
        device: str = "cuda",
        confidence_threshold: float = 0.3,
        max_vertices: int = 16,
        min_component_area: int = 16,
        polygon_iou_threshold: float = 0.97,
        image_cache_size: int = 2,
        result_cache_size: int = 128,
        disk_cache_dir: str | Path = DEFAULT_CACHE_DIR,
    ) -> None:
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"
        self.checkpoint = Path(checkpoint)
        self.device = device
        self.confidence_threshold = confidence_threshold
        self.max_vertices = max_vertices
        self.min_component_area = min_component_area
        self.polygon_iou_threshold = polygon_iou_threshold
        self.image_cache_size = max(0, image_cache_size)
        self.result_cache_size = max(0, result_cache_size)
        self.disk_cache_dir = Path(disk_cache_dir)
        self.disk_cache_dir.mkdir(parents=True, exist_ok=True)
        self._image_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._result_cache: OrderedDict[str, SegmentResult] = OrderedDict()
        self._lock = threading.Lock()
        self.processor = self._load_processor()
        stat = self.checkpoint.stat()
        self._model_fingerprint = f"{self.checkpoint.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"

    def _load_processor(self):
        if not self.checkpoint.is_file():
            raise FileNotFoundError(str(self.checkpoint))
        sys.path.insert(0, str(SAM3_REPO))
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_sam3_image_model

        model = build_sam3_image_model(
            checkpoint_path=str(self.checkpoint),
            device=self.device,
            load_from_HF=False,
            compile=False,
        )
        return Sam3Processor(
            model,
            confidence_threshold=self.confidence_threshold,
            device=self.device,
        )

    def _cache_key(self, image_hash: str, query: str) -> str:
        value = json.dumps(
            {
                "image": image_hash,
                "query": query,
                "model": self._model_fingerprint,
                "threshold": self.confidence_threshold,
                "max_vertices": self.max_vertices,
                "min_component_area": self.min_component_area,
                "polygon_iou_threshold": self.polygon_iou_threshold,
            },
            sort_keys=True,
        )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _disk_json(self, key: str) -> Path:
        return self.disk_cache_dir / key[:2] / f"{key}.json"

    def _load_disk(self, key: str) -> SegmentResult | None:
        path = self._disk_json(key)
        if not path.is_file():
            return None
        body = json.loads(path.read_text(encoding="utf-8"))
        return SegmentResult(body["result"], tuple(body["image_size"]), True)

    def _save_disk(self, key: str, result: SegmentResult, masks: np.ndarray) -> None:
        path = self._disk_json(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {"result": result.result, "image_size": list(result.image_size)}
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        mask_path = path.with_suffix(".npz")
        mask_tmp = mask_path.with_suffix(f".{os.getpid()}.tmp")
        with mask_tmp.open("wb") as handle:
            np.savez_compressed(handle, masks=masks.astype(bool))
        os.replace(mask_tmp, mask_path)

    def infer(
        self,
        *,
        image_path: str | None,
        image_base64: str | None,
        image_data_url: str | None,
        query: str,
    ) -> SegmentResult:
        loaded = _read_image(image_path, image_base64, image_data_url)
        query = query.strip()
        key = self._cache_key(loaded.content_hash, query)
        with self._lock:
            if self.result_cache_size and key in self._result_cache:
                cached = self._result_cache.pop(key)
                self._result_cache[key] = cached
                return SegmentResult(cached.result, cached.image_size, True)
            disk = self._load_disk(key)
            if disk is not None:
                self._remember_result(key, disk)
                return disk

            if loaded.content_hash in self._image_cache:
                state = self._image_cache.pop(loaded.content_hash)
                self._image_cache[loaded.content_hash] = state
                self.processor.reset_all_prompts(state)
            else:
                state = self.processor.set_image(loaded.image)
                if self.image_cache_size:
                    self._image_cache[loaded.content_hash] = state
                    while len(self._image_cache) > self.image_cache_size:
                        self._image_cache.popitem(last=False)

            autocast = (
                torch.autocast("cuda", dtype=torch.bfloat16)
                if self.device.startswith("cuda")
                else torch.autocast("cpu", enabled=False)
            )
            with torch.inference_mode(), autocast:
                state = self.processor.set_text_prompt(state=state, prompt=query)
            masks = state["masks"].detach().cpu().numpy()
            if masks.ndim == 4:
                masks = masks[:, 0]
            boxes = state["boxes"].detach().float().cpu().numpy()
            scores = state["scores"].detach().float().cpu().numpy()
            order = np.argsort(-scores)
            keep = _deduplicate(order, masks)
            width, height = loaded.image.size
            items: list[dict[str, Any]] = []
            kept_masks: list[np.ndarray] = []
            for index in keep:
                mask = masks[index].astype(bool)
                polygons, polygon_stats = mask_to_polygons(
                    mask,
                    max_vertices=self.max_vertices,
                    min_component_area=self.min_component_area,
                    target_iou=self.polygon_iou_threshold,
                )
                if not polygons:
                    continue
                items.append(
                    {
                        "bbox_2d": _normalize_bbox(boxes[index], width, height),
                        "polygon_2d": polygons,
                        "score": float(scores[index]),
                        "area_pixels": int(mask.sum()),
                        "polygon_iou": polygon_stats["polygon_iou"],
                        "contour_vertices": polygon_stats["contour_vertices"],
                        "polygon_vertices": polygon_stats["polygon_vertices"],
                    }
                )
                kept_masks.append(mask)
            result = SegmentResult(items, loaded.image.size, False)
            mask_array = np.stack(kept_masks) if kept_masks else np.zeros((0, height, width), dtype=bool)
            self._save_disk(key, result, mask_array)
            self._remember_result(key, result)
            return result

    def _remember_result(self, key: str, result: SegmentResult) -> None:
        if not self.result_cache_size:
            return
        self._result_cache[key] = result
        while len(self._result_cache) > self.result_cache_size:
            self._result_cache.popitem(last=False)

    def config(self) -> dict[str, Any]:
        return {
            "checkpoint": str(self.checkpoint),
            "device": self.device,
            "confidence_threshold": self.confidence_threshold,
            "max_vertices": self.max_vertices,
            "min_component_area": self.min_component_area,
            "polygon_iou_threshold": self.polygon_iou_threshold,
            "image_cache_size": self.image_cache_size,
            "result_cache_size": self.result_cache_size,
            "disk_cache_dir": str(self.disk_cache_dir),
        }


def now_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
