from __future__ import annotations

import ast
import json
import re
from typing import Any


ANSWER_RE = re.compile(r"\bpoint\s*([12])\b", flags=re.IGNORECASE)
CLOSER_POINT_RE = re.compile(
    r"\bpoint\s*([12])\b(?:(?!\bpoint\s*[12]\b)[^.!?\n]){0,120}\b(?:is\s+)?(?:closer|nearer)\b",
    flags=re.IGNORECASE,
)
FARTHER_POINT_RE = re.compile(
    r"\bpoint\s*([12])\b(?:(?!\bpoint\s*[12]\b)[^.!?\n]){0,120}\b(?:is\s+)?(?:farther|further|more\s+distant)\b",
    flags=re.IGNORECASE,
)
STANDALONE_ANSWER_RE = re.compile(
    r"^\s*(?:final\s+answer|answer)?\s*[:：]?\s*point\s*([12])\s*[.。]?\s*$",
    flags=re.IGNORECASE,
)
FINAL_PHRASE_RE = re.compile(
    r"\b(?:final\s+answer|the\s+answer\s+is|answer\s*[:：])\b[^.!?\n]{0,80}\bpoint\s*([12])\b",
    flags=re.IGNORECASE,
)
COORD_RE = re.compile(r"[\(\[]\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*[\)\]]")
THINK_END_RE = re.compile(r"</\s*think\s*>", flags=re.IGNORECASE)
THINK_START_RE = re.compile(r"<\s*think\s*>", flags=re.IGNORECASE)


def load_ground_truth(ground_truth: Any) -> dict[str, Any]:
    if isinstance(ground_truth, dict):
        return ground_truth
    if isinstance(ground_truth, str):
        text = ground_truth.strip()
        if text.startswith("{"):
            try:
                obj = json.loads(text)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
        if text.lower() in {"point1", "point2"}:
            return {"answer": text.lower(), "relation": "closer"}
    return {"answer": str(ground_truth).strip().lower(), "relation": "closer"}


def after_think(text: str) -> str:
    end_matches = list(THINK_END_RE.finditer(text or ""))
    if end_matches:
        return text[end_matches[-1].end():].strip()
    start_matches = list(THINK_START_RE.finditer(text or ""))
    if start_matches:
        return text[start_matches[-1].end():].strip()
    return text or ""


def parse_point_literal(value: Any) -> list[float] | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except Exception:
            return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            return [float(value[0]), float(value[1])]
        except Exception:
            return None
    return None


def same_point(coord: list[float], point: list[float] | None) -> bool:
    if not point:
        return False
    x, y = coord
    return (
        abs(float(point[0]) - x) <= 1e-3
        and abs(float(point[1]) - y) <= 1e-3
    ) or (
        abs(float(point[1]) - x) <= 1e-3
        and abs(float(point[0]) - y) <= 1e-3
    )


def parse_coordinate_answer(text: str, row: dict[str, Any]) -> str | None:
    point1 = parse_point_literal(row.get("point1_norm") or row.get("point1"))
    point2 = parse_point_literal(row.get("point2_norm") or row.get("point2"))
    if not point1 or not point2:
        return None
    candidates = COORD_RE.findall(text or "")
    if not candidates:
        return None
    coord = [float(v) for v in candidates[-1]]
    if same_point(coord, point1):
        return "point1"
    if same_point(coord, point2):
        return "point2"
    return None


def parse_explicit_answer(text: str) -> str | None:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for line in reversed(lines[-8:]):
        match = STANDALONE_ANSWER_RE.match(line)
        if match:
            return f"point{match.group(1)}"
    matches = FINAL_PHRASE_RE.findall((text or "")[-1000:])
    if matches:
        return f"point{matches[-1]}"
    return None


def parse_relation_answer(text: str, row: dict[str, Any]) -> str | None:
    relation = row.get("relation")
    pattern = FARTHER_POINT_RE if relation == "farther" else CLOSER_POINT_RE
    matches = list(pattern.finditer(text or ""))
    if matches:
        return f"point{matches[-1].group(1)}"
    return None


def parse_point_answer_with_format(text: str, row: dict[str, Any]) -> tuple[str | None, str]:
    explicit = parse_explicit_answer(text)
    if explicit:
        return explicit, "point_label"
    relation_label = parse_relation_answer(text, row)
    if relation_label:
        return relation_label, "relation_point"
    matches = ANSWER_RE.findall(text or "")
    if matches:
        return f"point{matches[-1]}", "point_label"
    coordinate = parse_coordinate_answer(text, row)
    if coordinate:
        return coordinate, "point_2d"
    return None, "none"


def parse_point_answer(text: str, row: dict[str, Any]) -> str | None:
    prediction, _ = parse_point_answer_with_format(text, row)
    return prediction


def extract_prediction_with_format(text: str, row: dict[str, Any]) -> tuple[str | None, str]:
    tail = after_think(text or "")
    prediction, answer_format = parse_point_answer_with_format(tail, row)
    if prediction:
        return prediction, answer_format
    return parse_point_answer_with_format(text or "", row)


def extract_prediction(text: str, row: dict[str, Any]) -> str | None:
    prediction, _ = extract_prediction_with_format(text, row)
    return prediction


def compute_score(
    solution_str: str,
    ground_truth: Any,
    extra_info: dict[str, Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    gt = load_ground_truth(ground_truth)
    if extra_info:
        gt = {**extra_info, **gt}
    answer = str(gt.get("answer", "")).strip().lower()
    if answer not in {"point1", "point2"}:
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }
    prediction, answer_format = extract_prediction_with_format(solution_str or "", gt)
    acc = float(prediction == answer)
    format_score = 1.0 if prediction else 0.0
    return {
        "score": acc,
        "acc": acc,
        "pred": prediction or "",
        "answer_format": answer_format,
        "format_score": format_score,
    }
