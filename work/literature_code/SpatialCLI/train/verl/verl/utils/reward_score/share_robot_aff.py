import json

from .qwen_grounding_bbox_2d import compute_ciou, decode_ground_truth, parse_bbox_from_response, _valid_bbox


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
