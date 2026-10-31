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
from pathlib import Path
from typing import Any

import torch
from PIL import Image
from torchvision.ops import nms


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REPO = Path(
    os.environ.get(
        "GROUNDINGDINO_REPO",
        REPO_ROOT / "tool_servers" / "third_party" / "GroundingDINO",
    )
)
DEFAULT_MODEL_DIR = Path(
    os.environ.get(
        "GROUNDINGDINO_MODEL_DIR",
        REPO_ROOT / "models" / "specialist_model" / "GroundingDINO",
    )
)
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "DISK_CACHE_DIR",
        REPO_ROOT / "outputs" / "cache" / "groundingdino",
    )
)


def _decode_image(value: str) -> tuple[Image.Image, str]:
    if value.startswith("data:"):
        match = re.match(r"^data:[^;]+;base64,(.*)$", value, flags=re.DOTALL)
        if not match:
            raise ValueError("Invalid image data URL")
        raw = base64.b64decode(match.group(1), validate=False)
    elif Path(value.removeprefix("file://")).is_file():
        raw = Path(value.removeprefix("file://")).read_bytes()
    else:
        try:
            raw = base64.b64decode(value, validate=True)
        except Exception as exc:
            raise FileNotFoundError(value) from exc
    return Image.open(io.BytesIO(raw)).convert("RGB"), hashlib.sha256(raw).hexdigest()


def _install_transformers_compatibility() -> None:
    """Bridge GroundingDINO's transformers-4.x calls on transformers>=5.

    The compatibility is process-local. It avoids modifying the external model
    repository and is harmless on older versions where these methods still use
    the legacy signatures.
    """

    from transformers import BertModel

    if getattr(BertModel, "_spatialcli_groundingdino_compat", False):
        return

    original_extended = BertModel.get_extended_attention_mask

    def get_extended_attention_mask(self, attention_mask, input_shape, device=None, dtype=None):
        del device
        return original_extended(
            self,
            attention_mask,
            input_shape,
            dtype=self.dtype if dtype is None else dtype,
        )

    def get_head_mask(self, head_mask, num_hidden_layers, is_attention_chunked=False):
        if head_mask is None:
            return [None] * num_hidden_layers
        if head_mask.dim() == 1:
            head_mask = head_mask[None, None, :, None, None].expand(num_hidden_layers, -1, -1, -1, -1)
        elif head_mask.dim() == 2:
            head_mask = head_mask[:, None, :, None, None]
        else:
            raise ValueError("head_mask must have dimension 1 or 2")
        head_mask = head_mask.to(dtype=self.dtype)
        return head_mask.unsqueeze(-1) if is_attention_chunked else head_mask

    BertModel.get_extended_attention_mask = get_extended_attention_mask
    BertModel.get_head_mask = get_head_mask
    BertModel._spatialcli_groundingdino_compat = True


def _atomic_json(path: Path, body: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _path_fingerprint(path: Path) -> str:
    if not path.exists():
        return f"{path}:missing"
    paths = [path] if path.is_file() else sorted(path.rglob("*"))
    rows = []
    for child in paths:
        if child.is_file() and child.suffix in {".json", ".py", ".txt", ".pth", ".safetensors"}:
            stat = child.stat()
            name = child.name if path.is_file() else str(child.relative_to(path))
            rows.append((name, stat.st_size, stat.st_mtime_ns))
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


class GroundingDINOWrapper:
    def __init__(
        self,
        *,
        repo: str | Path = DEFAULT_REPO,
        model_dir: str | Path = DEFAULT_MODEL_DIR,
        root: str | Path | None = None,
        box_threshold: float = 0.30,
        text_threshold: float = 0.25,
        nms_iou_threshold: float = 0.50,
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        cache_size: int = 128,
    ) -> None:
        # `root` preserves the previous single-directory API for callers that
        # keep source and weights together. The release layout separates them.
        if root is not None:
            repo = root
            model_dir = root
        self.repo = Path(repo)
        self.model_dir = Path(model_dir)
        self.config_path = self.repo / "groundingdino/config/GroundingDINO_SwinB_cfg.py"
        self.checkpoint_path = self.model_dir / "weights/groundingdino_swinb_cogcoor.pth"
        self.text_encoder_path = self.model_dir / "bert-base-uncased"
        self.box_threshold = box_threshold
        self.text_threshold = text_threshold
        self.nms_iou_threshold = nms_iou_threshold
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_size = max(0, cache_size)
        self._cache: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self._model = None
        self._transform = None
        self._lock = threading.Lock()
        self._model_fingerprint = hashlib.sha256(
            "|".join(
                (
                    _path_fingerprint(self.config_path),
                    _path_fingerprint(self.checkpoint_path),
                    _path_fingerprint(self.text_encoder_path),
                )
            ).encode("utf-8")
        ).hexdigest()

    def _remember(self, key: str, items: list[dict[str, Any]]) -> None:
        if not self.cache_size:
            return
        self._cache[key] = items
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return
        for path in (self.config_path, self.checkpoint_path, self.text_encoder_path):
            if not path.exists():
                raise FileNotFoundError(str(path))
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        _install_transformers_compatibility()
        sys.path.insert(0, str(self.repo))

        import groundingdino.datasets.transforms as transforms
        from groundingdino.models import build_model
        from groundingdino.util.slconfig import SLConfig
        from groundingdino.util.utils import clean_state_dict

        args = SLConfig.fromfile(str(self.config_path))
        args.device = self.device
        args.text_encoder_type = str(self.text_encoder_path)
        model = build_model(args)
        checkpoint = torch.load(self.checkpoint_path, map_location="cpu", weights_only=False)
        incompatible = model.load_state_dict(clean_state_dict(checkpoint["model"]), strict=False)
        unexpected = set(incompatible.unexpected_keys)
        allowed = {"label_enc.weight", "bert.embeddings.position_ids"}
        if incompatible.missing_keys or not unexpected.issubset(allowed):
            raise RuntimeError(f"Unexpected checkpoint mismatch: {incompatible}")
        self._model = model.eval().to(self.device)
        self._transform = transforms.Compose(
            [
                transforms.RandomResize([800], max_size=1333),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ]
        )

    def infer(self, image_value: str, phrase: str) -> tuple[list[dict[str, Any]], bool]:
        image, image_hash = _decode_image(image_value)
        phrase = phrase.lower().strip().rstrip(" .")
        key = hashlib.sha256(
            json.dumps(
                {
                    "image": image_hash,
                    "phrase": phrase,
                    "box_threshold": self.box_threshold,
                    "text_threshold": self.text_threshold,
                    "nms_iou_threshold": self.nms_iou_threshold,
                    "checkpoint": self._model_fingerprint,
                    "version": 1,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        cache_path = self.cache_dir / key[:2] / f"{key}.json"
        with self._lock:
            if key in self._cache:
                items = self._cache.pop(key)
                self._cache[key] = items
                return items, True
        if cache_path.is_file():
            items = json.loads(cache_path.read_text(encoding="utf-8"))["items"]
            with self._lock:
                self._remember(key, items)
            return items, True

        with self._lock:
            if cache_path.is_file():
                items = json.loads(cache_path.read_text(encoding="utf-8"))["items"]
                self._remember(key, items)
                return items, True
            items = self._infer_uncached(image, phrase)
            _atomic_json(cache_path, {"items": items})
            self._remember(key, items)
            return items, False

    def _infer_uncached(self, image: Image.Image, phrase: str) -> list[dict[str, Any]]:
        if self._model is None:
            self.load()
        assert self._model is not None and self._transform is not None
        tensor, _ = self._transform(image, None)
        caption = phrase + "."
        with torch.inference_mode():
            output = self._model(tensor[None].to(self.device), captions=[caption])
        logits = output["pred_logits"].sigmoid()[0].float().cpu()
        boxes = output["pred_boxes"][0].float().cpu()
        scores = logits.max(dim=1).values
        keep = scores > self.box_threshold
        boxes = boxes[keep]
        scores = scores[keep]
        if len(boxes):
            xyxy = torch.empty_like(boxes)
            xyxy[:, 0] = boxes[:, 0] - boxes[:, 2] / 2
            xyxy[:, 1] = boxes[:, 1] - boxes[:, 3] / 2
            xyxy[:, 2] = boxes[:, 0] + boxes[:, 2] / 2
            xyxy[:, 3] = boxes[:, 1] + boxes[:, 3] / 2
            selected = nms(xyxy, scores, self.nms_iou_threshold)
            xyxy = xyxy[selected].clamp(0, 1)
            scores = scores[selected]
        else:
            xyxy = boxes.reshape(0, 4)

        items = []
        for box, score in zip(xyxy, scores):
            coords = [max(0, min(1000, int(round(float(value) * 1000)))) for value in box]
            left, right = sorted((coords[0], coords[2]))
            top, bottom = sorted((coords[1], coords[3]))
            items.append(
                {
                    "bbox": [left, top, right, bottom],
                    "point": [(left + right) // 2, (top + bottom) // 2],
                    "label": phrase,
                    "score": round(float(score), 6),
                }
            )
        items.sort(key=lambda item: (-item["score"], item["bbox"]))
        return items

    def config(self) -> dict[str, Any]:
        return {
            "repo": str(self.root),
            "config": str(self.config_path),
            "checkpoint": str(self.checkpoint_path),
            "text_encoder": str(self.text_encoder_path),
            "device": self.device,
            "box_threshold": self.box_threshold,
            "text_threshold": self.text_threshold,
            "nms_iou_threshold": self.nms_iou_threshold,
            "cache_dir": str(self.cache_dir),
            "cache_size": self.cache_size,
            "model_fingerprint": self._model_fingerprint,
        }


def elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000.0
