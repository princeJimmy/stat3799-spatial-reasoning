#!/usr/bin/env python3
import base64
import io
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import torch
from PIL import Image
from transformers import AutoConfig, AutoModel, AutoProcessor, AutoTokenizer


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MODEL = str(REPO_ROOT / "models" / "specialist_model" / "locateanything")
DEFAULT_HF_MODULES_CACHE = str(REPO_ROOT / "outputs" / "cache" / "hf_modules")


POINT_OR_BOX_RE = re.compile(r"<box><(\d+)><(\d+)(?:><(\d+)><(\d+))?></box>")


@dataclass
class LocateRecord:
    index: int
    image: str
    prompt: str
    raw_prompt: str
    ground_truth: Any = None
    source: str | None = None


def set_hf_modules_cache(path: str | None = None) -> None:
    os.environ.setdefault("HF_MODULES_CACHE", path or DEFAULT_HF_MODULES_CACHE)


def force_sdpa_config(config: Any) -> Any:
    for obj in (config, getattr(config, "text_config", None), getattr(config, "vision_config", None)):
        if obj is None:
            continue
        obj._attn_implementation = "sdpa"
        if hasattr(obj, "attn_implementation"):
            obj.attn_implementation = "sdpa"
    return config


def load_worker(model_path: str = DEFAULT_MODEL, device: str = "cuda", dtype: str = "bfloat16") -> dict[str, Any]:
    set_hf_modules_cache()
    torch.set_float32_matmul_precision("high")
    torch_dtype = getattr(torch, dtype)

    config = AutoConfig.from_pretrained(model_path, trust_remote_code=True)
    force_sdpa_config(config)

    tokenizer = AutoTokenizer.from_pretrained(
        model_path,
        trust_remote_code=True,
        fix_mistral_regex=True,
    )
    processor = AutoProcessor.from_pretrained(
        model_path,
        trust_remote_code=True,
        fix_mistral_regex=True,
    )
    model_kwargs = {"config": config, "trust_remote_code": True}
    try:
        model = AutoModel.from_pretrained(model_path, dtype=torch_dtype, **model_kwargs)
    except TypeError:
        model = AutoModel.from_pretrained(model_path, torch_dtype=torch_dtype, **model_kwargs)

    model = model.to(device).eval()
    return {"model": model, "tokenizer": tokenizer, "processor": processor, "device": device, "dtype": torch_dtype}


def image_from_any(image: str | Image.Image) -> Image.Image:
    if isinstance(image, Image.Image):
        return image.convert("RGB")
    if image.startswith("data:image"):
        image = image.split(",", 1)[1]
        return Image.open(io.BytesIO(base64.b64decode(image))).convert("RGB")
    if os.path.exists(image):
        return Image.open(image).convert("RGB")
    try:
        return Image.open(io.BytesIO(base64.b64decode(image))).convert("RGB")
    except Exception as exc:
        raise ValueError(f"Unsupported image input: {image[:80]}") from exc


def clean_grounding_question(text: str) -> str:
    text = text.replace("<image>", " ").strip()
    text = re.split(r"\nOutput the point coordinates|\nFor example:|\nOutput ", text, maxsplit=1)[0]
    question = " ".join(line.strip() for line in text.splitlines() if line.strip())
    question = re.sub(r"\s+", " ", question).strip()
    return re.sub(r"\s*Please provide (?:its|the) 2D coordinates\.?", "", question, flags=re.IGNORECASE).strip()


def clean_grounding_target(text: str) -> str:
    return text.strip().strip("\"'").rstrip(" .?")


def extract_grounding_target(text: str) -> str:
    question = clean_grounding_question(text)
    if question.lower().startswith("point to:"):
        return clean_grounding_target(question.split(":", 1)[1])

    patterns = [
        r"^Locate a single instance that matches the following description:\s*(.+?)(?:\.|\?|$)",
        r"^Locate all the instances that match(?:es)? the following description:\s*(.+?)(?:\.|\?|$)",
        r"^Please locate the text referred as\s*(.+?)(?:\.|\?|$)",
        r"^Locate the region that matches the following description:\s*(.+?)(?:\.|\?|$)",
        r"Point to all occurrences of (.+?) in the image(?:\.|\?|$)",
        r"What is the 2D location of (.+?)(?:\.|\?|$)",
        r"What is the location of (.+?)(?:\.|\?|$)",
        r"Where is (.+?) located(?:\.|\?|$)",
        r"Where can I find (.+?)(?:\.|\?|$)",
        r"Can you point to (.+?)(?:\.|\?|$)",
        r"Can you find (.+?)(?:\.|\?|$)",
        r"Find (.+?)(?:\.|\?|$)",
        r"Give me the position of (.+?)(?:\.|\?|$)",
        r"Choose the point of (.+?)(?:\.|\?|$)",
        r"Can you find the (.+?)(?:\.|\?|$)",
        r"Locate a point on the (.+?)(?:\.|\?|$)",
        r"Locate the (.+?) in the image(?:\.|\?|$)",
        r"Detect a few locations within the (.+?)(?:\.|\?|$)",
        r"Identify a spot on the (.+?)(?:\.|\?|$)",
        r"Identify (.+?)(?:\.|\?|$)",
        r"Please identify (.+?)(?:\.|\?|$)",
        r"Please point out (.+?)(?:\.|\?|$)",
        r"Point to (.+?)(?:\.|\?|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, question, flags=re.IGNORECASE)
        if match:
            return clean_grounding_target(match.group(1))
    return clean_grounding_target(question)


def normalize_grounding_prompt(text: str, prompt_type: str = "point") -> str:
    question = clean_grounding_question(text)
    if question.lower().startswith("point to:"):
        target = clean_grounding_target(question.split(":", 1)[1])
    else:
        target = extract_grounding_target(question)

    if prompt_type == "point":
        return f"Point to: {target}."
    if prompt_type in ("box", "box-single"):
        return f"Locate a single instance that matches the following description: {target}."
    if prompt_type == "box-multi":
        return f"Locate all the instances that match the following description: {target}."
    if prompt_type in ("box_v2", "gui-region"):
        return f"Locate the region that matches the following description: {target}."
    if prompt_type == "text":
        return f"Please locate the text referred as {target}."
    if prompt_type == "raw":
        return question
    raise ValueError(f"Unsupported prompt_type={prompt_type!r}")


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, list):
        return value
    return [value]


def extract_record(
    row: dict[str, Any],
    index: int,
    source: str | None = None,
    normalize_prompt: bool = True,
    prompt_type: str = "point",
) -> LocateRecord | None:
    images = _as_list(row.get("images"))
    if not images:
        return None
    first_image = images[0]
    image_path = first_image.get("image") if isinstance(first_image, dict) else first_image
    if not image_path or not isinstance(image_path, str):
        return None

    messages = row.get("messages", row.get("prompt", row.get("source_messages")))
    user_text = None
    for message in _as_list(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            user_text = message.get("content")
            break
    if not user_text:
        return None
    prompt = normalize_grounding_prompt(user_text, prompt_type=prompt_type) if normalize_prompt else user_text.replace("<image>", "").strip()

    ground_truth = row.get("ground_truth")
    if ground_truth is None and isinstance(row.get("reward_model"), dict):
        ground_truth = row["reward_model"].get("ground_truth")
    if ground_truth is None and isinstance(row.get("extra_info"), dict):
        ground_truth = row["extra_info"].get("answer")

    record_index = row.get("_sample_original_index", index)
    try:
        record_index = int(record_index)
    except (TypeError, ValueError):
        record_index = index
    record_source = row.get("_sample_source_file", source)

    return LocateRecord(index=record_index, image=image_path, prompt=prompt, raw_prompt=user_text, ground_truth=ground_truth, source=record_source)


def iter_jsonl(
    path: str,
    limit: int | None = None,
    offset: int = 0,
    normalize_prompt: bool = True,
    prompt_type: str = "point",
) -> Iterable[LocateRecord]:
    yielded = 0
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i < offset:
                continue
            if not line.strip():
                continue
            rec = extract_record(json.loads(line), i, source=path, normalize_prompt=normalize_prompt, prompt_type=prompt_type)
            if rec is None or not os.path.exists(rec.image):
                continue
            yield rec
            yielded += 1
            if limit is not None and yielded >= limit:
                break


def iter_parquet(
    path: str,
    limit: int | None = None,
    offset: int = 0,
    normalize_prompt: bool = True,
    prompt_type: str = "point",
) -> Iterable[LocateRecord]:
    import pandas as pd

    df = pd.read_parquet(path, engine="pyarrow")
    yielded = 0
    for i in range(offset, len(df)):
        row = df.iloc[i].to_dict()
        reward_model = row.get("reward_model")
        if isinstance(reward_model, dict) and reward_model.get("ground_truth", {}).get("type") not in (None, "point"):
            continue
        if len(_as_list(row.get("images"))) != 1:
            continue
        rec = extract_record(row, i, source=path, normalize_prompt=normalize_prompt, prompt_type=prompt_type)
        if rec is None or not os.path.exists(rec.image):
            continue
        yield rec
        yielded += 1
        if limit is not None and yielded >= limit:
            break


def iter_records(
    path: str,
    limit: int | None = None,
    offset: int = 0,
    normalize_prompt: bool = True,
    prompt_type: str = "point",
) -> Iterable[LocateRecord]:
    if path.endswith(".jsonl"):
        yield from iter_jsonl(path, limit=limit, offset=offset, normalize_prompt=normalize_prompt, prompt_type=prompt_type)
    elif path.endswith(".parquet"):
        yield from iter_parquet(path, limit=limit, offset=offset, normalize_prompt=normalize_prompt, prompt_type=prompt_type)
    else:
        raise ValueError(f"Unsupported input suffix: {path}")


def parse_answer(answer: str, width: int | None = None, height: int | None = None) -> dict[str, Any]:
    points = []
    boxes = []
    for match in POINT_OR_BOX_RE.finditer(answer):
        vals = [int(x) for x in match.groups() if x is not None]
        if len(vals) == 2:
            x, y = vals
            item = {"x_norm": x, "y_norm": y}
            if width and height:
                item.update({"x": x / 1000 * width, "y": y / 1000 * height})
            points.append(item)
        elif len(vals) == 4:
            x1, y1, x2, y2 = vals
            item = {"x1_norm": x1, "y1_norm": y1, "x2_norm": x2, "y2_norm": y2}
            if width and height:
                item.update({"x1": x1 / 1000 * width, "y1": y1 / 1000 * height, "x2": x2 / 1000 * width, "y2": y2 / 1000 * height})
            boxes.append(item)
    return {"points": points, "boxes": boxes}


@torch.inference_mode()
def predict(
    worker: dict[str, Any],
    image: str | Image.Image,
    prompt: str,
    mode: str = "slow",
    max_new_tokens: int = 128,
    n_future_tokens: int = 6,
    verbose: bool = False,
) -> dict[str, Any]:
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
        temperature=0.0,
        do_sample=False,
        top_p=1.0,
        repetition_penalty=1.0,
        verbose=verbose,
    )
    if device.startswith("cuda"):
        torch.cuda.synchronize()
    latency = time.perf_counter() - t0

    answer = response[0] if isinstance(response, tuple) else response
    parsed = parse_answer(answer, *pil_image.size)
    return {
        "answer": answer,
        "latency_s": latency,
        "mode": mode,
        "parsed": parsed,
        "image_size": list(pil_image.size),
    }
