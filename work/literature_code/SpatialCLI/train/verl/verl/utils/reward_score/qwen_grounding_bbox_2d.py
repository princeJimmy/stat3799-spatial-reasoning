import json
import math


def _valid_bbox(bbox):
    if hasattr(bbox, "tolist"):
        bbox = bbox.tolist()
    if not isinstance(bbox, list | tuple) or len(bbox) != 4:
        return None
    if not all(isinstance(x, int | float) and not isinstance(x, bool) for x in bbox):
        return None
    try:
        parsed = [float(x) for x in bbox]
    except (TypeError, ValueError):
        return None
    if any(c < 0 or c > 1000 for c in parsed):
        return None
    if parsed[0] >= parsed[2] or parsed[1] >= parsed[3]:
        return None
    return parsed


def _bbox_from_json_array(parsed):
    if not isinstance(parsed, list) or len(parsed) != 1:
        return None
    item = parsed[0]
    if not isinstance(item, dict) or set(item.keys()) != {"bbox_2d", "label"}:
        return None
    if not isinstance(item["label"], str):
        return None
    return _valid_bbox(item["bbox_2d"])


def _iter_json_arrays(response_str):
    decoder = json.JSONDecoder()
    for start, char in enumerate(response_str):
        if char != "[":
            continue
        try:
            parsed, _ = decoder.raw_decode(response_str[start:])
        except (json.JSONDecodeError, ValueError, OverflowError):
            continue
        yield parsed


def _parse_last_bbox_json(response_str):
    bbox = None
    for parsed in _iter_json_arrays(response_str):
        parsed_bbox = _bbox_from_json_array(parsed)
        if parsed_bbox is not None:
            bbox = parsed_bbox
    return bbox


def _final_answer_region(response_str):
    if not isinstance(response_str, str):
        return response_str
    if "</think>" in response_str:
        return response_str.rsplit("</think>", 1)[-1]
    return response_str


def parse_bbox_from_response(response_str):
    response_str = _final_answer_region(response_str)
    bbox = _parse_last_bbox_json(response_str)
    if bbox is not None:
        return bbox
    return None


def decode_ground_truth(ground_truth):
    if isinstance(ground_truth, str):
        try:
            parsed = json.loads(ground_truth)
        except json.JSONDecodeError:
            return ground_truth
        if isinstance(parsed, dict):
            return parsed
    return ground_truth


def compute_iou(box_a, box_b):
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])

    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    union = area_a + area_b - inter

    if union <= 0:
        return 0.0
    return inter / union


def compute_ciou(box_a, box_b):
    iou = compute_iou(box_a, box_b)

    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    aw = max(0.0, ax2 - ax1)
    ah = max(0.0, ay2 - ay1)
    bw = max(0.0, bx2 - bx1)
    bh = max(0.0, by2 - by1)
    if aw <= 0 or ah <= 0 or bw <= 0 or bh <= 0:
        return 0.0, iou

    acx = (ax1 + ax2) / 2.0
    acy = (ay1 + ay2) / 2.0
    bcx = (bx1 + bx2) / 2.0
    bcy = (by1 + by2) / 2.0
    center_dist = (acx - bcx) ** 2 + (acy - bcy) ** 2

    cx1 = min(ax1, bx1)
    cy1 = min(ay1, by1)
    cx2 = max(ax2, bx2)
    cy2 = max(ay2, by2)
    enclosing_diag = (cx2 - cx1) ** 2 + (cy2 - cy1) ** 2
    distance_penalty = center_dist / enclosing_diag if enclosing_diag > 0 else 0.0

    v = (4.0 / (math.pi**2)) * (math.atan(bw / bh) - math.atan(aw / ah)) ** 2
    alpha = v / (1.0 - iou + v) if v > 0 else 0.0
    ciou = iou - distance_penalty - alpha * v
    return ciou, iou


def compute_score(solution_str, ground_truth, **kwargs):
    ground_truth = decode_ground_truth(ground_truth)
    pred = parse_bbox_from_response(solution_str)
    if pred is None:
        return {
            "score": -1.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }

    gt_box = _valid_bbox(ground_truth["box"])
    if gt_box is None:
        ciou = -1.0
        iou = 0.0
    else:
        ciou, iou = compute_ciou(pred, gt_box)
    return {
        "score": ciou,
        "acc": iou,
        "pred": json.dumps(pred, ensure_ascii=False),
        "answer_format": "bbox_2d",
        "format_score": 1.0,
    }
