import base64
import io
import json

from PIL import Image

from .qwen_grounding_point_2d import decode_ground_truth, parse_point_from_response


def _mask_image(mask_base64):
    if mask_base64.startswith("data:image/"):
        mask_base64 = mask_base64.split(",", 1)[-1]
    raw = base64.b64decode(mask_base64)
    return Image.open(io.BytesIO(raw)).convert("L")


def _point_to_pixel(point, image):
    width, height = image.size
    x = int(round(point[0] / 1000.0 * (width - 1)))
    y = int(round(point[1] / 1000.0 * (height - 1)))
    x = max(0, min(width - 1, x))
    y = max(0, min(height - 1, y))
    return x, y


def compute_score(solution_str, ground_truth, **kwargs):
    ground_truth = decode_ground_truth(ground_truth)
    pred = parse_point_from_response(solution_str)
    if pred is None:
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }

    image = _mask_image(ground_truth["mask"])
    x, y = _point_to_pixel(pred, image)
    score = 1.0 if image.getpixel((x, y)) > 0 else 0.0
    return {
        "score": score,
        "acc": score,
        "pred": json.dumps(pred, ensure_ascii=False),
        "answer_format": "point_2d",
        "format_score": 1.0,
    }
