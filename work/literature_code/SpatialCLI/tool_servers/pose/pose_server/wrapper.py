from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import sys
import threading
import time
import types
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
import requests
import torch
import torch.nn.functional as F
from PIL import Image
from scipy.integrate import trapezoid
from scipy.optimize import curve_fit
from torchvision.transforms import functional as TF


REPO_ROOT = Path(__file__).resolve().parents[3]
VGGT_REPO = Path(os.environ.get("VGGT_REPO", REPO_ROOT / "tool_servers" / "third_party" / "vggt"))
VGGT_CHECKPOINT = Path(
    os.environ.get("VGGT_CHECKPOINT", REPO_ROOT / "models" / "specialist_model" / "vggt" / "model.pt")
)
DA3_REPO = Path(
    os.environ.get("DA3_REPO", REPO_ROOT / "tool_servers" / "third_party" / "Depth-Anything-3")
)
DA3_MODEL_DIR = Path(
    os.environ.get(
        "DA3_MODEL_DIR",
        REPO_ROOT / "models" / "specialist_model" / "depth-anything-v3" / "DA3NESTED-GIANT-LARGE-1.1",
    )
)
ORIENT_REPO = Path(
    os.environ.get("ORIENT_REPO", REPO_ROOT / "tool_servers" / "third_party" / "Orient-Anything-V2")
)
ORIENT_CHECKPOINT = Path(
    os.environ.get(
        "ORIENT_CHECKPOINT",
        REPO_ROOT / "models" / "specialist_model" / "orientation_v2" / "rotmod_realrotaug_best.pt",
    )
)
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "DISK_CACHE_DIR",
        REPO_ROOT / "outputs" / "cache" / "pose",
    )
)


def _path_fingerprint(path: Path) -> str:
    if not path.exists():
        return f"{path}:missing"
    if path.is_file():
        stat = path.stat()
        rows = [(path.name, stat.st_size, stat.st_mtime_ns)]
    else:
        rows = []
        for child in sorted(path.rglob("*")):
            if child.is_file() and child.suffix in {".json", ".pt", ".pth", ".safetensors"}:
                stat = child.stat()
                rows.append((str(child.relative_to(path)), stat.st_size, stat.st_mtime_ns))
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


def _decode_image(value: str) -> tuple[Image.Image, str]:
    if value.startswith("data:"):
        match = re.match(r"^data:[^;]+;base64,(.*)$", value, flags=re.DOTALL)
        if not match:
            raise ValueError("Invalid image data URL.")
        raw = base64.b64decode(match.group(1), validate=False)
    else:
        path = Path(value.removeprefix("file://"))
        if not path.is_file():
            raise FileNotFoundError(str(path))
        raw = path.read_bytes()
    return Image.open(io.BytesIO(raw)).convert("RGB"), hashlib.sha256(raw).hexdigest()


def _preprocess_pil(images: list[Image.Image], target_size: int = 518) -> torch.Tensor:
    tensors = []
    for image in images:
        image = image.convert("RGB")
        width, height = image.size
        scale = target_size / max(width, height)
        new_width = max(14, round(width * scale / 14) * 14)
        new_height = max(14, round(height * scale / 14) * 14)
        resized = image.resize((new_width, new_height), Image.Resampling.BICUBIC)
        tensor = TF.to_tensor(resized)
        left = (target_size - new_width) // 2
        right = target_size - new_width - left
        top = (target_size - new_height) // 2
        bottom = target_size - new_height - top
        tensors.append(F.pad(tensor, (left, right, top, bottom), value=1.0))
    return torch.stack(tensors)


def _camera_centers(extrinsics: np.ndarray) -> np.ndarray:
    rotations = extrinsics[:, :, :3]
    translations = extrinsics[:, :, 3]
    return -np.einsum("nij,nj->ni", np.transpose(rotations, (0, 2, 1)), translations)


def _direction(vec: np.ndarray) -> str:
    x, y, z = (float(v) for v in vec)
    parts = []
    maximum = max(abs(x), abs(y), abs(z), 1e-8)
    # Pose heads can underestimate forward motion when the view also rotates.
    # A 20% secondary-axis tolerance preserves useful diagonal motion instead
    # of collapsing it to a purely lateral label.
    if abs(z) >= 0.20 * maximum:
        parts.append("forward" if z > 0 else "backward")
    if abs(x) >= 0.20 * maximum:
        parts.append("right" if x > 0 else "left")
    if not parts or abs(y) >= 0.8 * maximum:
        parts.append("down" if y > 0 else "up")
    return "-".join(parts)


def _rotation_summary(relative: np.ndarray) -> tuple[list[float], str]:
    pitch = math.degrees(math.atan2(float(relative[2, 1]), float(relative[2, 2])))
    yaw = math.degrees(math.atan2(float(relative[0, 2]), float(relative[2, 2])))
    roll = math.degrees(math.atan2(float(relative[1, 0]), float(relative[1, 1])))
    values = np.asarray([pitch, yaw, roll], dtype=np.float64)
    axis = int(np.argmax(np.abs(values)))
    if float(np.max(np.abs(values))) < 2.0:
        direction = "none"
    elif axis == 0:
        direction = "down" if pitch > 0 else "up"
    elif axis == 1:
        direction = "right" if yaw > 0 else "left"
    else:
        direction = "clockwise" if roll > 0 else "counterclockwise"
    return [round(yaw, 2), round(pitch, 2), round(roll, 2)], direction


def summarize_camera_motion(extrinsics: np.ndarray) -> list[dict[str, Any]]:
    centers = _camera_centers(extrinsics)
    rows = []
    for index in range(len(extrinsics) - 1):
        rotation0 = extrinsics[index, :, :3]
        rotation1 = extrinsics[index + 1, :, :3]
        delta = rotation0 @ (centers[index + 1] - centers[index])
        norm = float(np.linalg.norm(delta))
        normalized = delta / norm if norm > 1e-8 else np.zeros(3, dtype=np.float64)
        ypr, rotation_direction = _rotation_summary(rotation1 @ rotation0.T)
        rows.append(
            {
                "from_image": index + 1,
                "to_image": index + 2,
                "translation_direction": "none" if norm <= 1e-8 else _direction(normalized),
                "translation_xyz": [round(float(v), 3) for v in normalized],
                "rotation_direction": rotation_direction,
                "rotation_yaw_pitch_roll_deg": ypr,
            }
        )
    return rows


def _signed_axis(axis: str, value: float) -> str:
    return ("+" if value > 0 else "-") + axis


def compact_camera_motion(extrinsics: np.ndarray) -> list[dict[str, Any]]:
    """Return concise semantic and signed-axis camera-motion summaries."""
    centers = _camera_centers(extrinsics)
    summaries = summarize_camera_motion(extrinsics)
    compact = []
    for index, summary in enumerate(summaries):
        delta = extrinsics[index, :, :3] @ (centers[index + 1] - centers[index])
        norm = float(np.linalg.norm(delta))

        raw_x, raw_y, raw_z = (float(value) for value in summary["translation_xyz"])
        translation = {"X": raw_x, "Y": -raw_y, "Z": -raw_z}
        translation_max = max(abs(value) for value in translation.values())
        if norm < 0.002:
            position = {"direction": "same-position", "axes": []}
        else:
            position = {
                "direction": summary["translation_direction"],
                "axes": [
                    _signed_axis(axis, value)
                    for axis, value in translation.items()
                    if abs(value) >= 0.20 * max(translation_max, 1e-8)
                ],
            }

        yaw, pitch, roll = (float(value) for value in summary["rotation_yaw_pitch_roll_deg"])
        rotation = {"X": pitch, "Y": yaw, "Z": roll}
        rotation_max = max(abs(value) for value in rotation.values())
        dominant = max(rotation, key=lambda axis: abs(rotation[axis]))
        view_rotation = {
            "direction": summary["rotation_direction"],
            "axes": [
                _signed_axis(axis, value)
                for axis, value in rotation.items()
                if abs(value) >= max(2.0, 0.20 * rotation_max)
            ],
            "dominant_axis": _signed_axis(dominant, rotation[dominant]) if rotation_max >= 2.0 else "none",
        }
        compact.append(
            {
                "from_image": index + 1,
                "to_image": index + 2,
                "position": position,
                "view_rotation": view_rotation,
            }
        )
    return compact


def _fit_symmetry(logits: torch.Tensor) -> int | None:
    distribution = torch.sigmoid(logits).detach().float().cpu().numpy()
    x = np.linspace(0, 2 * np.pi, 360)
    distribution = distribution / (trapezoid(distribution, x) + 1e-8)

    def density(alpha: float, values: np.ndarray, mu: float, kappa: float) -> np.ndarray:
        return np.exp(kappa * np.cos(alpha * (values - mu))) / (2 * np.pi)

    fits = []
    for alpha in (1.0, 2.0, 4.0):
        try:
            fn = lambda values, mu, kappa: density(alpha, values, mu, kappa)
            params, _ = curve_fit(fn, x, distribution, p0=[x[int(np.argmax(distribution))], 1.0])
            residual = distribution - fn(x, *params)
            total = np.sum((distribution - np.mean(distribution)) ** 2)
            r2 = 1.0 - float(np.sum(residual**2) / (total + 1e-8))
            fits.append((r2, alpha, float(params[1])))
        except Exception:
            fits.append((0.0, alpha, 0.0))
    r2, alpha, kappa = max(fits)
    minimum_kappa = {1.0: 0.6, 2.0: 0.5, 4.0: 0.25}[alpha]
    return int(alpha) if r2 >= 0.45 and kappa >= minimum_kappa else None


class PoseWrapper:
    def __init__(
        self,
        *,
        camera_backend: str = "da3",
        use_ray_pose: bool = True,
        process_res: int = 504,
        locate_url: str = "http://127.0.0.1:9018/v1/grounding/locate",
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        cache_size: int = 128,
    ) -> None:
        if camera_backend not in {"vggt", "da3"}:
            raise ValueError("camera_backend must be vggt or da3")
        self.camera_backend = camera_backend
        self.use_ray_pose = use_ray_pose
        self.process_res = process_res
        self.locate_url = locate_url
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_size = max(0, cache_size)
        self._cache: OrderedDict[str, tuple[str, list[dict[str, Any]], str]] = OrderedDict()
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.bfloat16 if self.device == "cuda" else torch.float32
        self._vggt = None
        self._da3 = None
        self._orient = None
        self._lock = threading.Lock()
        self._model_fingerprints = {
            "vggt": _path_fingerprint(VGGT_CHECKPOINT),
            "da3": _path_fingerprint(DA3_MODEL_DIR),
            "orient": _path_fingerprint(ORIENT_CHECKPOINT),
        }

    def _remember(self, key: str, value: tuple[str, list[dict[str, Any]], str]) -> None:
        if not self.cache_size:
            return
        self._cache[key] = value
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    @property
    def loaded(self) -> dict[str, bool]:
        return {"vggt": self._vggt is not None, "da3": self._da3 is not None, "orient": self._orient is not None}

    def _load_vggt(self):
        if self._vggt is None:
            sys.path.insert(0, str(VGGT_REPO))
            from vggt.models.vggt import VGGT

            model = VGGT()
            model.load_state_dict(torch.load(VGGT_CHECKPOINT, map_location="cpu"))
            self._vggt = model.eval().to(self.device)
        return self._vggt

    def _load_da3(self):
        if self._da3 is None:
            sys.path.insert(0, str(DA3_REPO / "src"))
            module = types.ModuleType("depth_anything_3.utils.export")
            module.export = lambda *_args, **_kwargs: None
            sys.modules.setdefault("depth_anything_3.utils.export", module)
            from depth_anything_3.api import DepthAnything3

            self._da3 = DepthAnything3.from_pretrained(str(DA3_MODEL_DIR)).to(self.device).eval()
        return self._da3

    def _load_orient(self):
        if self._orient is None:
            sys.path.insert(0, str(VGGT_REPO))
            sys.path.insert(0, str(ORIENT_REPO))
            from vision_tower import VGGT_OriAny_Ref

            model = VGGT_OriAny_Ref(out_dim=900, dtype=self.dtype, nopretrain=True)
            model.load_state_dict(torch.load(ORIENT_CHECKPOINT, map_location="cpu"))
            self._orient = model.eval().to(self.device)
        return self._orient

    def infer(self, images: list[str], query: str) -> tuple[str, list[dict[str, Any]], bool, str]:
        decoded = [_decode_image(value) for value in images]
        pil_images = [item[0] for item in decoded]
        hashes = [item[1] for item in decoded]
        kind = "camera" if query.strip().lower() in {"camera", "camera pose", "camera motion", "viewpoint motion"} else "object"
        key_value = json.dumps(
            {
                "images": hashes,
                "query": query,
                "kind": kind,
                "backend": self.camera_backend,
                "ray": self.use_ray_pose,
                "process_res": self.process_res,
                "model_fingerprints": self._model_fingerprints,
                "locate_url": self.locate_url if kind == "object" else None,
                "version": 5,
            },
            sort_keys=True,
        )
        key = hashlib.sha256(key_value.encode("utf-8")).hexdigest()
        cache_path = self.cache_dir / key[:2] / f"{key}.json"
        raw_cache_path = self.cache_dir / key[:2] / f"{key}.npz"
        with self._lock:
            if key in self._cache:
                cached_kind, result, backend = self._cache.pop(key)
                self._cache[key] = (cached_kind, result, backend)
                return cached_kind, result, True, backend
        if cache_path.is_file():
            body = json.loads(cache_path.read_text(encoding="utf-8"))
            with self._lock:
                self._remember(key, (kind, body["result"], body["backend"]))
            return kind, body["result"], True, body["backend"]
        with self._lock:
            if cache_path.is_file():
                body = json.loads(cache_path.read_text(encoding="utf-8"))
                self._remember(key, (kind, body["result"], body["backend"]))
                return kind, body["result"], True, body["backend"]
            if kind == "camera":
                result, raw = self._camera(pil_images)
                backend = self.camera_backend
            else:
                result = self._object(images, pil_images, query)
                raw = None
                backend = "orient_anything_v2"
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            if raw is not None:
                raw_tmp = raw_cache_path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
                with raw_tmp.open("wb") as handle:
                    np.savez_compressed(handle, **raw)
                os.replace(raw_tmp, raw_cache_path)
            tmp = cache_path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "result": result,
                        "backend": backend,
                        "raw_matrices": str(raw_cache_path) if raw is not None else None,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, cache_path)
            self._remember(key, (kind, result, backend))
            return kind, result, False, backend

    def _camera(self, images: list[Image.Image]) -> tuple[list[dict[str, Any]], dict[str, np.ndarray]]:
        if len(images) < 2:
            raise ValueError("Camera motion requires at least two jointly processed images.")
        if self.camera_backend == "vggt":
            model = self._load_vggt()
            tensor = _preprocess_pil(images).to(self.device)
            sys.path.insert(0, str(VGGT_REPO))
            from vggt.utils.pose_enc import pose_encoding_to_extri_intri

            with torch.inference_mode(), torch.autocast("cuda", dtype=self.dtype, enabled=self.device == "cuda"):
                prediction = model(tensor)
            extrinsics, intrinsics = pose_encoding_to_extri_intri(prediction["pose_enc"], tensor.shape[-2:])
            array = extrinsics[0].float().cpu().numpy()
            intrinsics_array = intrinsics[0].float().cpu().numpy()
        else:
            model = self._load_da3()
            torch.manual_seed(0)
            prediction = model.inference(
                image=images,
                process_res=self.process_res,
                use_ray_pose=self.use_ray_pose,
            )
            if prediction.extrinsics is None:
                raise RuntimeError("DA3 returned no camera extrinsics.")
            array = np.asarray(prediction.extrinsics, dtype=np.float32)
            intrinsics_array = np.asarray(prediction.intrinsics, dtype=np.float32)
        compact = compact_camera_motion(array)
        return compact, {"extrinsics": array, "intrinsics": intrinsics_array}

    def _object(self, image_values: list[str], images: list[Image.Image], query: str) -> list[dict[str, Any]]:
        model = self._load_orient()
        rows = []
        for image_index, (image_value, image) in enumerate(zip(image_values, images), 1):
            response = requests.post(
                self.locate_url,
                json={
                    "image": image_value,
                    "phrase": query,
                    "prompt_type": "box_multi",
                    "mode": "slow",
                    "do_sample": False,
                    "temperature": 0.0,
                },
                timeout=1800,
            )
            response.raise_for_status()
            locate = response.json()
            if not locate.get("ok"):
                raise RuntimeError(f"Locate failed: {locate.get('error')}")
            for item in ((locate.get("result") or {}).get("items") or []):
                bbox = item.get("bbox")
                if not bbox:
                    continue
                width, height = image.size
                x1, y1, x2, y2 = bbox
                left = int(max(0, math.floor(x1 / 1000.0 * width)))
                top = int(max(0, math.floor(y1 / 1000.0 * height)))
                right = int(min(width, math.ceil(x2 / 1000.0 * width)))
                bottom = int(min(height, math.ceil(y2 / 1000.0 * height)))
                pad_x = max(2, int((right - left) * 0.1))
                pad_y = max(2, int((bottom - top) * 0.1))
                crop = image.crop((max(0, left - pad_x), max(0, top - pad_y), min(width, right + pad_x), min(height, bottom + pad_y)))
                tensor = _preprocess_pil([crop]).to(self.device).unsqueeze(0)
                with torch.inference_mode():
                    logits = model(tensor).reshape(-1, 900)[0]
                azimuth = int(torch.argmax(logits[:360]).item())
                elevation = int(torch.argmax(logits[360:540]).item()) - 90
                roll = int(torch.argmax(logits[540:900]).item()) - 180
                row: dict[str, Any] = {
                    "image_index": image_index,
                    "bbox_2d": [int(v) for v in bbox],
                    "azimuth_deg": azimuth,
                    "elevation_deg": elevation,
                    "roll_deg": roll,
                }
                symmetry = _fit_symmetry(logits[:360])
                if symmetry is not None:
                    row["symmetry_order"] = symmetry
                rows.append(row)
        return rows

    def config(self) -> dict[str, Any]:
        return {
            "camera_backend": self.camera_backend,
            "use_ray_pose": self.use_ray_pose,
            "process_res": self.process_res,
            "locate_url": self.locate_url,
            "cache_dir": str(self.cache_dir),
            "cache_size": self.cache_size,
            "model_fingerprints": self._model_fingerprints,
            "vggt_checkpoint": str(VGGT_CHECKPOINT),
            "da3_model_dir": str(DA3_MODEL_DIR),
            "orient_checkpoint": str(ORIENT_CHECKPOINT),
        }


def now_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
