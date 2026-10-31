from __future__ import annotations

import base64
import hashlib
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

from .schemas import ErrorInfo, LocateRequest, LocateResponse, LocateResult, ModelOutput, RequestInfo, TimingInfo


REPO_ROOT = Path(__file__).resolve().parents[3]


def default_locate_root() -> Path:
    return Path(
        os.environ.get(
            "LOCATEANYTHING_ROOT",
            REPO_ROOT / "tool_servers" / "third_party" / "LocateAnything",
        )
    )


DEFAULT_LOCATE_ROOT = default_locate_root()
DEFAULT_MODEL_PATH = Path(os.environ.get("MODEL", REPO_ROOT / "models" / "specialist_model" / "locateanything"))
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "DISK_CACHE_DIR",
        REPO_ROOT / "outputs" / "cache" / "locateanything",
    )
)
REF_RE = re.compile(r"<ref>(.*?)</ref>", re.DOTALL)


def _image_content_hash(value: str) -> str:
    if value.startswith("data:"):
        encoded = value.split(",", 1)[1]
        raw = base64.b64decode(encoded, validate=False)
    else:
        path = Path(value.removeprefix("file://"))
        if path.is_file():
            raw = path.read_bytes()
        else:
            try:
                raw = base64.b64decode(value, validate=True)
            except Exception as exc:
                raise FileNotFoundError(value) from exc
    return hashlib.sha256(raw).hexdigest()


def _model_fingerprint(path: Path) -> str:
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


def _atomic_json(path: Path, body: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def clamp_1000(value: float | int) -> int:
    return max(0, min(1000, int(round(float(value)))))


def norm1000_to_pixel(value: int, size: int) -> float:
    if size <= 0:
        return 0.0
    # Match LocateAnything/scripts/common/locateanything_runtime.py::parse_answer.
    return float(value) / 1000.0 * float(size)


def extract_ref_label(answer: str | None) -> str | None:
    if not answer:
        return None
    match = REF_RE.search(answer)
    if not match:
        return None
    label = re.sub(r"\s+", " ", match.group(1)).strip()
    return label or None


def qwen_json_item(label: str | None, key: str, coord: list[int]) -> list[dict[str, Any]]:
    item: dict[str, Any] = {key: coord}
    if label:
        item["label"] = label
    return [item]


def image_label(image: str) -> str:
    if image.startswith("data:image"):
        digest = hashlib.sha1(image[:256].encode("utf-8", "ignore")).hexdigest()[:12]
        return f"data_url:{digest}:len={len(image)}"
    if len(image) > 256 and not os.path.exists(image):
        digest = hashlib.sha1(image[:256].encode("utf-8", "ignore")).hexdigest()[:12]
        return f"base64:{digest}:len={len(image)}"
    return image


def classify_exception(exc: BaseException) -> str:
    if isinstance(exc, FileNotFoundError):
        return "image_not_found"
    text = f"{type(exc).__name__}: {exc}".lower()
    if "no such file" in text or "does not exist" in text or "not found" in text:
        return "image_not_found"
    if "unsupported image" in text or "cannot identify image" in text or "base64" in text:
        return "bad_image"
    if "out of memory" in text or ("cuda" in text and "memory" in text):
        return "cuda_oom"
    return "internal_error"


def looks_like_missing_path(image: str) -> bool:
    if image.startswith("data:image"):
        return False
    if os.path.exists(image):
        return False
    suffixes = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
    return image.startswith(("/", "./", "../")) or image.lower().endswith(suffixes)


def build_prompt(phrase: str | None, prompt: str | None, prompt_type: str | None) -> str:
    if prompt:
        return prompt.strip()
    assert phrase is not None
    target = phrase.strip().strip("\"'").rstrip(" .?")
    if prompt_type == "point":
        return f"Point to: {target}."
    if prompt_type == "box_multi":
        return f"Locate all the instances that match the following description: {target}."
    if prompt_type == "box_v2":
        return f"Locate the region that matches the following description: {target}."
    if prompt_type == "raw":
        return target
    return f"Locate a single instance that matches the following description: {target}."


@dataclass
class RuntimeConfig:
    locate_root: Path = DEFAULT_LOCATE_ROOT
    model: Path = DEFAULT_MODEL_PATH
    device: str = "cuda"
    dtype: str = "bfloat16"
    cache_dir: Path = DEFAULT_CACHE_DIR
    cache_size: int = 128


class LocateAnythingRuntime:
    def __init__(self, config: RuntimeConfig):
        self.config = config
        self.worker: dict[str, Any] | None = None
        self._runtime_module_loaded = False
        self.cache_dir = Path(config.cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_size = max(0, config.cache_size)
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.model_fingerprint = _model_fingerprint(config.model)

    def _remember(self, key: str, result: dict[str, Any]) -> None:
        if not self.cache_size:
            return
        self._cache[key] = result
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    def config_summary(self) -> dict[str, Any]:
        return {
            "cache_dir": str(self.cache_dir),
            "cache_size": self.cache_size,
            "model_fingerprint": self.model_fingerprint,
        }

    @property
    def loaded(self) -> bool:
        return self.worker is not None

    def _load_runtime_module(self) -> None:
        if self._runtime_module_loaded:
            return
        scripts_dir = self.config.locate_root / "scripts"
        candidates = (scripts_dir / "common", scripts_dir)
        runtime_dir = next(
            (path for path in candidates if (path / "locateanything_runtime.py").is_file()),
            None,
        )
        if runtime_dir is None:
            raise FileNotFoundError(f"LocateAnything runtime not found under: {scripts_dir}")
        sys.path.insert(0, str(runtime_dir))
        self._runtime_module_loaded = True

    def load(self) -> None:
        if self.worker is not None:
            return
        self._load_runtime_module()
        from locateanything_runtime import load_worker  # type: ignore

        self.worker = load_worker(str(self.config.model), device=self.config.device, dtype=self.config.dtype)

    def locate(self, req: LocateRequest, queue_ms: float | None = None) -> LocateResponse:
        started = time.perf_counter()
        prompt = build_prompt(req.phrase, req.prompt, req.prompt_type)
        try:
            if looks_like_missing_path(req.image):
                raise FileNotFoundError(req.image)
            key = hashlib.sha256(
                json.dumps(
                    {
                        "image": _image_content_hash(req.image),
                        "model": self.model_fingerprint,
                        "prompt": prompt,
                        "prompt_type": req.prompt_type,
                        "mode": req.mode or "slow",
                        "max_new_tokens": req.max_new_tokens,
                        "n_future_tokens": req.n_future_tokens,
                        "temperature": req.temperature,
                        "do_sample": req.do_sample,
                        "top_p": req.top_p,
                        "repetition_penalty": req.repetition_penalty,
                        "version": 1,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            cache_path = self.cache_dir / key[:2] / f"{key}.json"
            with self._lock:
                cached = key in self._cache
                if cached:
                    result = self._cache.pop(key)
                    self._cache[key] = result
                elif cache_path.is_file():
                    result = json.loads(cache_path.read_text(encoding="utf-8"))["result"]
                    self._remember(key, result)
                    cached = True
                else:
                    if self.worker is None:
                        self.load()
                    assert self.worker is not None
                    self._load_runtime_module()
                    result = self._predict(
                        self.worker,
                        req.image,
                        prompt,
                        mode=req.mode or "slow",
                        max_new_tokens=req.max_new_tokens,
                        n_future_tokens=req.n_future_tokens,
                        temperature=req.temperature,
                        do_sample=req.do_sample,
                        top_p=req.top_p,
                        repetition_penalty=req.repetition_penalty,
                    )
                    _atomic_json(cache_path, {"result": result})
                    self._remember(key, result)
                    cached = False
            return self._format_success(req, prompt, result, queue_ms, started, cached=cached)
        except Exception as exc:
            latency_ms = (time.perf_counter() - started) * 1000.0
            error_type = classify_exception(exc)
            return LocateResponse(
                ok=False,
                request=RequestInfo(
                    id=req.request_id,
                    prompt=prompt,
                    phrase=req.phrase,
                    mode=req.mode,
                    prompt_type=req.prompt_type,
                    metadata={
                        **req.metadata,
                        "image": image_label(req.image),
                        "exception_class": type(exc).__name__,
                        "generation_config": {
                            "max_new_tokens": req.max_new_tokens,
                            "n_future_tokens": req.n_future_tokens,
                            "temperature": req.temperature,
                            "do_sample": req.do_sample,
                            "top_p": req.top_p,
                            "repetition_penalty": req.repetition_penalty,
                        },
                    },
                ),
                timing=TimingInfo(latency_ms=latency_ms, queue_ms=queue_ms),
                error=ErrorInfo(type=error_type, message=f"{type(exc).__name__}: {exc}"),
            )

    def _predict(
        self,
        worker: dict[str, Any],
        image: Any,
        prompt: str,
        mode: str,
        max_new_tokens: int,
        n_future_tokens: int,
        temperature: float,
        do_sample: bool,
        top_p: float,
        repetition_penalty: float,
    ) -> dict[str, Any]:
        import torch
        from locateanything_runtime import image_from_any, parse_answer  # type: ignore

        model = worker["model"]
        tokenizer = worker["tokenizer"]
        processor = worker["processor"]
        device = worker["device"]
        dtype = worker["dtype"]

        pil_image = image_from_any(image)
        messages = [{"role": "user", "content": [{"type": "image", "image": pil_image}, {"type": "text", "text": prompt}]}]
        text = processor.py_apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        images, videos = processor.process_vision_info(messages)
        inputs = processor(text=[text], images=images, videos=videos, return_tensors="pt").to(device)

        if device.startswith("cuda"):
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        with torch.inference_mode():
            response = model.generate(
                pixel_values=inputs["pixel_values"].to(dtype),
                input_ids=inputs["input_ids"],
                attention_mask=inputs["attention_mask"],
                image_grid_hws=inputs.get("image_grid_hws"),
                tokenizer=tokenizer,
                max_new_tokens=max_new_tokens,
                n_future_tokens=n_future_tokens,
                use_cache=True,
                generation_mode=mode,
                temperature=temperature,
                do_sample=do_sample,
                top_p=top_p,
                repetition_penalty=repetition_penalty,
                verbose=False,
            )
        if device.startswith("cuda"):
            torch.cuda.synchronize()
        latency = time.perf_counter() - t0

        answer = response[0] if isinstance(response, tuple) else response
        return {
            "answer": answer,
            "latency_s": latency,
            "mode": mode,
            "generation_config": {
                "max_new_tokens": max_new_tokens,
                "n_future_tokens": n_future_tokens,
                "temperature": temperature,
                "do_sample": do_sample,
                "top_p": top_p,
                "repetition_penalty": repetition_penalty,
            },
            "parsed": parse_answer(answer, *pil_image.size),
            "image_size": list(pil_image.size),
        }

    def _format_success(
        self,
        req: LocateRequest,
        prompt: str,
        result: dict[str, Any],
        queue_ms: float | None,
        started: float,
        cached: bool = False,
    ) -> LocateResponse:
        image_size = result.get("image_size") or [None, None]
        width = int(image_size[0]) if image_size and image_size[0] else None
        height = int(image_size[1]) if image_size and image_size[1] else None
        latency_ms = (time.perf_counter() - started) * 1000.0
        timing = TimingInfo(
            latency_ms=latency_ms,
            queue_ms=queue_ms,
            model_ms=0.0 if cached else (
                float(result["latency_s"]) * 1000.0 if isinstance(result.get("latency_s"), (int, float)) else None
            ),
        )
        request_info = RequestInfo(
            id=req.request_id,
            prompt=prompt,
            phrase=req.phrase,
            mode=req.mode,
            prompt_type=req.prompt_type,
            image_size=[width, height] if width and height else result.get("image_size"),
            metadata={
                **req.metadata,
                "image": image_label(req.image),
                "generation_config": result.get("generation_config"),
            },
        )
        raw_answer = result.get("answer")

        if req.prompt_type == "raw":
            return LocateResponse(
                ok=True,
                request=request_info,
                model_output=ModelOutput(raw_answer=raw_answer),
                timing=timing,
                cached=cached,
            )

        runtime_parsed = result.get("parsed") or {}
        boxes = runtime_parsed.get("boxes") or []
        points = runtime_parsed.get("points") or []

        bbox = None
        point_out = None
        bbox_pixel = None
        point_pixel = None
        error = None
        normalized_json = None
        items = None
        label = extract_ref_label(raw_answer)

        if req.prompt_type == "point":
            if len(points) != 1 or boxes:
                error = ErrorInfo(
                    type="parse_mismatch",
                    message=f"Expected exactly one point output for prompt_type=point, got {len(points)} point(s) and {len(boxes)} bbox(es).",
                )
            else:
                point = points[0]
                point_out = [
                    clamp_1000(point.get("x_norm", point.get("x", 0))),
                    clamp_1000(point.get("y_norm", point.get("y", 0))),
                ]
                normalized_json = qwen_json_item(label, "point_2d", point_out)
                if width and height:
                    point_pixel = [
                        float(point.get("x", norm1000_to_pixel(point_out[0], width))),
                        float(point.get("y", norm1000_to_pixel(point_out[1], height))),
                    ]
        elif req.prompt_type == "box_multi":
            if points:
                error = ErrorInfo(
                    type="parse_mismatch",
                    message=f"Expected bbox outputs for prompt_type=box_multi, got {len(points)} point(s).",
                )
            else:
                items = []
                for box in boxes:
                    x1 = clamp_1000(box.get("x1_norm", box.get("x1", 0)))
                    y1 = clamp_1000(box.get("y1_norm", box.get("y1", 0)))
                    x2 = clamp_1000(box.get("x2_norm", box.get("x2", x1)))
                    y2 = clamp_1000(box.get("y2_norm", box.get("y2", y1)))
                    left, right = sorted((x1, x2))
                    top, bottom = sorted((y1, y2))
                    box_norm = [left, top, right, bottom]
                    items.append(
                        {
                            "bbox": box_norm,
                            "point": [(left + right) // 2, (top + bottom) // 2],
                            "label": label or req.phrase,
                        }
                    )
                normalized_json = [
                    {"bbox_2d": item["bbox"], "point_2d": item["point"], "label": item.get("label")}
                    for item in items
                ]
        elif req.prompt_type in {"box", "box_v2"}:
            if len(boxes) != 1 or points:
                error = ErrorInfo(
                    type="parse_mismatch",
                    message=f"Expected exactly one bbox output for prompt_type={req.prompt_type}, got {len(points)} point(s) and {len(boxes)} bbox(es).",
                )
            else:
                box = boxes[0]
                x1 = clamp_1000(box.get("x1_norm", box.get("x1", 0)))
                y1 = clamp_1000(box.get("y1_norm", box.get("y1", 0)))
                x2 = clamp_1000(box.get("x2_norm", box.get("x2", x1)))
                y2 = clamp_1000(box.get("y2_norm", box.get("y2", y1)))
                left, right = sorted((x1, x2))
                top, bottom = sorted((y1, y2))
                bbox = [left, top, right, bottom]
                normalized_json = qwen_json_item(label, "bbox_2d", bbox)
                if width and height:
                    bbox_pixel = [
                        float(box.get("x1", norm1000_to_pixel(left, width))),
                        float(box.get("y1", norm1000_to_pixel(top, height))),
                        float(box.get("x2", norm1000_to_pixel(right, width))),
                        float(box.get("y2", norm1000_to_pixel(bottom, height))),
                    ]
        else:
            error = ErrorInfo(type="parse_mismatch", message=f"Unsupported prompt_type for strict parsing: {req.prompt_type}.")

        return LocateResponse(
            ok=error is None,
            request=request_info,
            result=None if error else LocateResult(
                bbox=bbox,
                point=point_out,
                bbox_pixel=bbox_pixel,
                point_pixel=point_pixel,
                qwen_json=normalized_json,
                items=items if req.prompt_type == "box_multi" else None,
            ),
            model_output=ModelOutput(raw_answer=raw_answer),
            timing=timing,
            error=error,
            cached=cached,
        )
