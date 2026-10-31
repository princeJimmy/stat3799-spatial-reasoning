import json

from .qwen_grounding_point_2d import decode_ground_truth, parse_point_from_response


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

    x1, y1, x2, y2 = [float(x) for x in ground_truth["box"]]
    valid_box = 0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 1000
    score = 1.0 if valid_box and x1 <= pred[0] <= x2 and y1 <= pred[1] <= y2 else 0.0
    return {
        "score": score,
        "acc": score,
        "pred": json.dumps(pred, ensure_ascii=False),
        "answer_format": "point_2d",
        "format_score": 1.0,
    }
