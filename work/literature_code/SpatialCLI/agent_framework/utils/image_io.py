from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from agent_framework.utils.coords import normalize_image_url


def load_mask(mask_source: Any) -> Image.Image | None:
    if not mask_source:
        return None
    if isinstance(mask_source, str):
        if len(mask_source) < 4096 and mask_source.startswith(("/", "./", "../")):
            path = Path(mask_source)
            if path.exists():
                return Image.open(path).convert("L")
        try:
            return Image.open(io.BytesIO(base64.b64decode(mask_source))).convert("L")
        except Exception:
            return None
    return None


def draw_bbox_norm(image_path: str, bbox_norm: list[Any], output_path: Path, label: str = "target") -> str | None:
    try:
        img = Image.open(image_path.replace("file://", "")).convert("RGB")
        width, height = img.size
        x1, y1, x2, y2 = [float(v) for v in bbox_norm]
        box = [
            x1 / 1000.0 * width,
            y1 / 1000.0 * height,
            x2 / 1000.0 * width,
            y2 / 1000.0 * height,
        ]
        left, top, right, bottom = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
        draw = ImageDraw.Draw(img)
        for offset in range(4):
            draw.rectangle([left - offset, top - offset, right + offset, bottom + offset], outline=(255, 128, 0))
        draw.text((left, max(0, top - 14)), label, fill=(255, 128, 0))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path)
        return str(output_path)
    except Exception:
        return None


def draw_point_norm(image_path: str, point_norm: list[Any], output_path: Path, label: str = "target") -> str | None:
    try:
        img = Image.open(image_path.replace("file://", "")).convert("RGB")
        width, height = img.size
        x, y = [float(v) for v in point_norm]
        px = x / 1000.0 * width
        py = y / 1000.0 * height
        draw = ImageDraw.Draw(img)
        radius = max(6, round(min(width, height) / 90))
        color = (255, 64, 64)
        line_w = max(3, radius // 3)
        draw.ellipse((px - radius, py - radius, px + radius, py + radius), outline=color, width=line_w)
        draw.line((px - radius * 2, py, px + radius * 2, py), fill=color, width=max(2, line_w - 1))
        draw.line((px, py - radius * 2, px, py + radius * 2), fill=color, width=max(2, line_w - 1))
        draw.text((px + radius + 2, max(0, py - radius - 2)), label, fill=color)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path)
        return str(output_path)
    except Exception:
        return None


def image_part(path_or_url: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": normalize_image_url(path_or_url)}}


def text_part(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}
