from __future__ import annotations

import ast
import re
from pathlib import Path

from agent_framework.benchmarks.base import BenchmarkCase
from agent_framework.benchmarks.offline_cases import load_prompt_jsonl


ANSWER_RE = re.compile(r"\bpoint\s*([12])\b", flags=re.IGNORECASE)
CLOSER_POINT_RE = re.compile(r"\bpoint\s*([12])\b[^.!?\n]{0,160}\b(?:is\s+)?(?:closer|nearer)\b", flags=re.IGNORECASE)
COORD_RE = re.compile(r"[\(\[]\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*[\)\]]")


class DA2KAdapter:
    name = "DA-2K"
    aliases = {"DA-2K", "da2k", "DA2K"}

    def load_cases(self, cases_root: Path, limit: int | None = None) -> list[BenchmarkCase]:
        path = cases_root / "DA-2K" / "full.jsonl"
        if not path.exists():
            path = cases_root / "DA-2K.jsonl"
        if not path.exists():
            raise FileNotFoundError(f"Offline benchmark data for DA-2K not found: {path}.")
        cases = load_prompt_jsonl(path, limit=limit)
        for case in cases:
            case.raw["answer"] = str(case.raw.get("answer") or case.raw.get("ground_truth") or "").strip().lower()
            case.raw["point1"] = parse_point_literal(case.raw.get("point1"))
            case.raw["point2"] = parse_point_literal(case.raw.get("point2"))
        return cases

    def score(self, case: BenchmarkCase, answer: str) -> dict:
        pred = parse_answer(answer, case)
        gold = case.raw.get("answer")
        return {
            "metric": "exact_point_label_accuracy_percent",
            "score": 100.0 if pred and pred == gold else 0.0,
            "valid_prediction": pred is not None,
            "parsed": {"prediction": pred, "answer": gold},
        }


def parse_answer(text: str, case: BenchmarkCase | None = None) -> str | None:
    text = text or ""
    match = CLOSER_POINT_RE.search(text)
    if match:
        return f"point{match.group(1)}"
    matches = ANSWER_RE.findall(text or "")
    if matches:
        return f"point{matches[-1]}"
    coord_pred = parse_answer_coordinate(text, case)
    if coord_pred:
        return coord_pred
    return None


def parse_answer_coordinate(text: str, case: BenchmarkCase | None) -> str | None:
    if case is None:
        return None
    points = {
        "point1": case.raw.get("point1"),
        "point2": case.raw.get("point2"),
    }
    if not all(isinstance(value, list) and len(value) == 2 for value in points.values()):
        return None
    candidates = COORD_RE.findall(text or "")
    if not candidates:
        return None
    # Prefer coordinates mentioned near closer/nearer; otherwise use the last
    # coordinate mention, which mirrors the existing last pointN fallback.
    best_text = text
    closer_match = re.search(r"[^.\n]{0,160}\b(?:closer|nearer)\b[^.\n]{0,160}", text, flags=re.IGNORECASE)
    if closer_match:
        best_text = closer_match.group(0)
        candidates = COORD_RE.findall(best_text) or candidates
    x, y = [float(v) for v in candidates[-1]]
    for label, point in points.items():
        if abs(float(point[0]) - x) <= 1e-3 and abs(float(point[1]) - y) <= 1e-3:
            return label
    return None


def parse_point_literal(text) -> list[float] | None:
    if isinstance(text, list):
        value = text
    else:
        try:
            value = ast.literal_eval(text or "")
        except Exception:
            return None
    if isinstance(value, list) and len(value) == 2:
        try:
            return [float(value[0]), float(value[1])]
        except Exception:
            return None
    return None
