from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import re
import sys
import threading
import time
import types
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import torch
from PIL import Image


REPO_ROOT = Path(__file__).resolve().parents[3]
OFFICIAL_REPO = Path(
    os.environ.get("DA3_REPO", REPO_ROOT / "tool_servers" / "third_party" / "Depth-Anything-3")
)
DEFAULT_MODEL_DIR = Path(
    os.environ.get(
        "MODEL_DIR",
        REPO_ROOT / "models" / "specialist_model" / "depth-anything-v3" / "DA3NESTED-GIANT-LARGE-1.1",
    )
)
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "DISK_CACHE_DIR",
        REPO_ROOT / "outputs" / "cache" / "da3_nested",
    )
)


@dataclass
class MetricDepthResult:
    depth: np.ndarray
    intrinsics: np.ndarray
    confidence: np.ndarray | None
    image_size: tuple[int, int]
    scale_factor: float
    cached: bool


def _decode_image(value: str) -> Image.Image:
    if value.startswith("data:"):
        match = re.match(r"^data:[^;]+;base64,(.*)$", value, flags=re.DOTALL)
        if not match:
            raise ValueError("Invalid data URL image.")
        value = match.group(1)
    return Image.open(io.BytesIO(base64.b64decode(value, validate=False))).convert("RGB")


def _image_from_request(
    image_path: str | None,
    image_base64: str | None,
    image_data_url: str | None,
) -> tuple[Image.Image, str]:
    if image_path:
        path = Path(image_path)
        if not path.is_file():
            raise FileNotFoundError(str(path))
        raw = path.read_bytes()
        return Image.open(io.BytesIO(raw)).convert("RGB"), hashlib.sha256(raw).hexdigest()
    value = image_base64 or image_data_url
    if value:
        if value.startswith("data:"):
            match = re.match(r"^data:[^;]+;base64,(.*)$", value, flags=re.DOTALL)
            if not match:
                raise ValueError("Invalid data URL image.")
            value = match.group(1)
        raw = base64.b64decode(value, validate=False)
        return Image.open(io.BytesIO(raw)).convert("RGB"), hashlib.sha256(raw).hexdigest()
    raise ValueError("No image provided.")


def _install_export_stub() -> None:
    """DA3 imports optional exporters eagerly even when inference does not use them."""
    module = types.ModuleType("depth_anything_3.utils.export")

    def disabled_export(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("Export is disabled in the SpatialCLI depth server.")

    module.export = disabled_export
    sys.modules.setdefault("depth_anything_3.utils.export", module)


class NestedMetricDepthWrapper:
    def __init__(
        self,
        model_dir: str | Path = DEFAULT_MODEL_DIR,
        device: str = "cuda",
        process_res: int = 504,
        cache_size: int = 8,
        disk_cache_dir: str | Path = DEFAULT_CACHE_DIR,
    ) -> None:
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"
        self.model_dir = Path(model_dir)
        self.device = device
        self.process_res = process_res
        self.cache_size = max(0, cache_size)
        self.disk_cache_dir = Path(disk_cache_dir)
        self.disk_cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache: OrderedDict[str, MetricDepthResult] = OrderedDict()
        self._lock = threading.Lock()
        self.model = self._load_model()
        stat = (self.model_dir / "model.safetensors").stat()
        self._model_fingerprint = f"{self.model_dir.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"

    def _load_model(self):
        if not (self.model_dir / "model.safetensors").is_file():
            raise FileNotFoundError(f"Invalid DA3 model directory: {self.model_dir}")
        sys.path.insert(0, str(OFFICIAL_REPO / "src"))
        _install_export_stub()
        from depth_anything_3.api import DepthAnything3
        from depth_anything_3.model import da3 as da3_module

        # The official Nested model samples confidence pixels randomly while
        # estimating metric scale. Full-resolution quantiles are cheap at 504px
        # and make absolute distances deterministic across workers.
        da3_module.sample_tensor_for_quantile = lambda tensor, max_samples=100_000: tensor
        return DepthAnything3.from_pretrained(str(self.model_dir)).to(self.device).eval()

    def infer(
        self,
        image_path: str | None,
        image_base64: str | None,
        image_data_url: str | None,
    ) -> MetricDepthResult:
        image, key = _image_from_request(image_path, image_base64, image_data_url)
        key = hashlib.sha256(
            f"{key}|{self._model_fingerprint}|process_res={self.process_res}|deterministic=1".encode("utf-8")
        ).hexdigest()
        with self._lock:
            if self.cache_size and key in self._cache:
                result = self._cache.pop(key)
                self._cache[key] = result
                return MetricDepthResult(**{**result.__dict__, "cached": True})

            disk_result = self._load_disk(key)
            if disk_result is not None:
                self._remember(key, disk_result)
                return disk_result

            torch.manual_seed(0)
            prediction = self.model.inference(image=[image], process_res=self.process_res)
            if int(prediction.is_metric) != 1:
                raise RuntimeError(f"Nested model returned non-metric output: {prediction.is_metric!r}")
            if prediction.intrinsics is None:
                raise RuntimeError("Nested model returned no camera intrinsics.")
            result = MetricDepthResult(
                depth=np.asarray(prediction.depth[0], dtype=np.float32),
                intrinsics=np.asarray(prediction.intrinsics[0], dtype=np.float32),
                confidence=(
                    np.asarray(prediction.conf[0], dtype=np.float32)
                    if prediction.conf is not None
                    else None
                ),
                image_size=image.size,
                scale_factor=float(prediction.scale_factor),
                cached=False,
            )
            if self.cache_size:
                self._remember(key, result)
            self._save_disk(key, result)
            return result

    def _disk_path(self, key: str) -> Path:
        return self.disk_cache_dir / key[:2] / f"{key}.npz"

    def _load_disk(self, key: str) -> MetricDepthResult | None:
        path = self._disk_path(key)
        if not path.is_file():
            return None
        with np.load(path, allow_pickle=False) as data:
            confidence = data["confidence"] if "confidence" in data.files and data["confidence"].size else None
            return MetricDepthResult(
                depth=data["depth"].astype(np.float32),
                intrinsics=data["intrinsics"].astype(np.float32),
                confidence=None if confidence is None else confidence.astype(np.float32),
                image_size=tuple(int(x) for x in data["image_size"].tolist()),
                scale_factor=float(data["scale_factor"].item()),
                cached=True,
            )

    def _save_disk(self, key: str, result: MetricDepthResult) -> None:
        path = self._disk_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        with tmp.open("wb") as handle:
            np.savez_compressed(
                handle,
                depth=result.depth.astype(np.float32),
                intrinsics=result.intrinsics.astype(np.float32),
                confidence=(
                    result.confidence.astype(np.float32)
                    if result.confidence is not None
                    else np.asarray([], dtype=np.float32)
                ),
                image_size=np.asarray(result.image_size, dtype=np.int32),
                scale_factor=np.asarray(result.scale_factor, dtype=np.float32),
            )
        os.replace(tmp, path)

    def _remember(self, key: str, result: MetricDepthResult) -> None:
        if not self.cache_size:
            return
        self._cache[key] = result
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    @staticmethod
    def norm_to_pixel(point_norm: list[float], size: tuple[int, int]) -> list[float]:
        w, h = size
        return [float(point_norm[0]) / 999.0 * (w - 1), float(point_norm[1]) / 999.0 * (h - 1)]

    @staticmethod
    def pixel_to_norm(point_pixel: list[float], size: tuple[int, int]) -> list[float]:
        w, h = size
        return [
            0.0 if w <= 1 else float(point_pixel[0]) / (w - 1) * 999.0,
            0.0 if h <= 1 else float(point_pixel[1]) / (h - 1) * 999.0,
        ]

    @staticmethod
    def sample_point(
        result: MetricDepthResult,
        point_norm: list[float],
        window_size: int,
        reduction: Literal["center", "mean", "median"],
    ) -> dict[str, Any]:
        h, w = result.depth.shape
        x = int(round(max(0.0, min(999.0, float(point_norm[0]))) / 999.0 * (w - 1)))
        y = int(round(max(0.0, min(999.0, float(point_norm[1]))) / 999.0 * (h - 1)))
        half = window_size // 2
        patch = result.depth[max(0, y - half) : min(h, y + half + 1), max(0, x - half) : min(w, x + half + 1)]
        valid = patch[np.isfinite(patch)]
        if valid.size == 0:
            raise ValueError("Point window contains no finite depth.")
        if reduction == "center":
            depth_m = float(result.depth[y, x])
            if not math.isfinite(depth_m):
                depth_m = float(np.median(valid))
        elif reduction == "mean":
            depth_m = float(np.mean(valid))
        else:
            depth_m = float(np.median(valid))

        fx, fy = float(result.intrinsics[0, 0]), float(result.intrinsics[1, 1])
        cx, cy = float(result.intrinsics[0, 2]), float(result.intrinsics[1, 2])
        range_m = depth_m * math.sqrt(1.0 + ((x - cx) / fx) ** 2 + ((y - cy) / fy) ** 2)
        confidence = None if result.confidence is None else float(result.confidence[y, x])
        return {
            "point_depth_map": [x, y],
            "depth_m": depth_m,
            "range_m": range_m,
            "confidence": confidence,
        }

    def config(self) -> dict[str, Any]:
        return {
            "repo_root": str(REPO_ROOT),
            "official_repo": str(OFFICIAL_REPO),
            "model_dir": str(self.model_dir),
            "device": self.device,
            "process_res": self.process_res,
            "cache_size": self.cache_size,
            "disk_cache_dir": str(self.disk_cache_dir),
            "deterministic_metric_alignment": True,
        }


def now_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
