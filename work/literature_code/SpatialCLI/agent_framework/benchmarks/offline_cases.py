from __future__ import annotations

import ast
import json
import re
import statistics
import string
from pathlib import Path
from typing import Any

from agent_framework.benchmarks.base import BenchmarkCase


CHOICE_RE = re.compile(r"(?:answer|option|choice)\s*(?:is|:)?\s*[\(\[]?([A-J])\b", re.IGNORECASE)
STANDALONE_CHOICE_RE = re.compile(r"(?<![A-Za-z])([A-J])(?![A-Za-z])", re.IGNORECASE)
NUMBER_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


class OfflineJSONLAdapter:
    name = ""
    aliases: set[str] = set()
    jsonl_names: tuple[str, ...] = ()
    jsonl_paths: tuple[str, ...] = ()

    def load_cases(self, cases_root: Path, limit: int | None = None) -> list[BenchmarkCase]:
        local = self._find_jsonl(cases_root)
        if local is None:
            expected = ", ".join(f"{name}.jsonl" for name in (self.jsonl_names or (self.name,)))
            raise FileNotFoundError(
                f"Offline benchmark data for {self.name} not found under {cases_root}. "
                f"Expected one of: {expected}."
            )
        return load_prompt_jsonl(local, limit=limit)

    def _find_jsonl(self, cases_root: Path) -> Path | None:
        for relative in self.jsonl_paths:
            path = cases_root / relative
            if path.exists():
                return path
        for name in self.jsonl_names or (self.name,):
            path = cases_root / name / "full.jsonl"
            if path.exists():
                return path
            # Compatibility for external/test fixtures. The checked-in case
            # store itself uses only the directory layout above.
            path = cases_root / f"{name}.jsonl"
            if path.exists():
                return path
        return None


class OfflineMCQAdapter(OfflineJSONLAdapter):
    def score(self, case: BenchmarkCase, answer: str) -> dict[str, Any]:
        choices = choices_from_row(case.raw)
        prediction = parse_mcq_answer(answer, choices)
        gold = parse_mcq_answer(str(case.raw.get("answer") or ""), choices)
        return {
            "metric": "exact_choice_accuracy_percent",
            "score": 100.0 if prediction is not None and prediction == gold else 0.0,
            "valid_prediction": prediction is not None,
            "group": benchmark_group(case.raw),
            "source": case.raw.get("source"),
            "parsed": {"prediction": prediction, "answer": gold},
        }

    def summarize(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        grouped: dict[str, list[float]] = {}
        values: list[float] = []
        for row in rows:
            score = row.get("score") or {}
            value = score.get("score")
            if not isinstance(value, (int, float)):
                continue
            values.append(float(value))
            group = score.get("group")
            if group is not None:
                grouped.setdefault(str(group), []).append(float(value))
        group_accuracy = {key: statistics.mean(group) for key, group in grouped.items()}
        return {
            "metric": "accuracy",
            "overall": statistics.mean(values) if values else None,
            # Keep the historical field and also name it explicitly as a
            # subset report for full benchmark runs.
            "group_accuracy": group_accuracy,
            "subset_accuracy": group_accuracy,
        }


class NamedOfflineMCQAdapter(OfflineMCQAdapter):
    """Small runtime adapter used for task subsets stored below one benchmark."""

    def __init__(self, *, name: str, aliases: set[str], jsonl_path: str) -> None:
        self.name = name
        self.aliases = aliases
        self.jsonl_paths = (jsonl_path,)


def benchmark_group(row: dict[str, Any]) -> str | None:
    """Return the official task/subset label regardless of export nesting."""
    nested = [row]
    for key in ("source_metadata", "metadata"):
        value = row.get(key)
        if isinstance(value, dict):
            nested.append(value)
    for container in nested:
        for key in ("category", "question_type", "task", "subset", "split"):
            value = container.get(key)
            if value is not None and str(value).strip():
                return str(value)
    for container in nested:
        value = container.get("source")
        if value is not None and str(value).strip():
            return str(value)
    return None


def load_prompt_jsonl(path: Path, limit: int | None = None) -> list[BenchmarkCase]:
    cases: list[BenchmarkCase] = []
    with path.open("r", encoding="utf-8") as f:
        for position, line in enumerate(f):
            if limit is not None and len(cases) >= limit:
                break
            row = json.loads(line)
            prompt = normalize_prompt(row.get("prompt") or row.get("source_prompt") or [])
            images = [str(part["value"]) for part in prompt if part["type"] == "image"]
            if not images:
                continue
            question = "\n".join(str(part["value"]) for part in prompt if part["type"] == "text").strip()
            cases.append(
                BenchmarkCase(
                    index=position,
                    image=images[0],
                    images=images,
                    question=question,
                    prompt=prompt,
                    raw=row,
                )
            )
    return cases


def normalize_prompt(prompt: list[dict[str, Any]]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for part in prompt:
        kind = str(part.get("type") or "").lower()
        value = part.get("value")
        if kind == "image_url":
            if value is None and isinstance(part.get("image_url"), dict):
                value = part["image_url"].get("url")
            kind = "image"
        if kind in {"image", "text"} and value:
            normalized.append({"type": kind, "value": str(value)})
    return normalized


def choices_from_row(row: dict[str, Any]) -> dict[str, str]:
    choices = {
        key: str(row[key])
        for key in string.ascii_uppercase[:10]
        if row.get(key) is not None and str(row.get(key)).lower() != "nan"
    }
    if choices:
        return choices
    candidates = row.get("candidates") or row.get("options")
    if isinstance(candidates, str):
        try:
            candidates = ast.literal_eval(candidates)
        except (SyntaxError, ValueError):
            candidates = []
    if isinstance(candidates, dict):
        return {str(key).upper(): str(value) for key, value in candidates.items()}
    if isinstance(candidates, (list, tuple)):
        return {string.ascii_uppercase[i]: str(value) for i, value in enumerate(candidates[:10])}
    return {}


def parse_mcq_answer(text: str, choices: dict[str, str]) -> str | None:
    text = after_thinking(text or "").strip()
    valid = set(choices) if choices else set(string.ascii_uppercase[:10])
    tagged = re.findall(r"<answer[^>]*>\s*([A-J])\b", text, flags=re.IGNORECASE)
    if tagged and tagged[-1].upper() in valid:
        return tagged[-1].upper()
    explicit = CHOICE_RE.findall(text)
    if explicit and explicit[-1].upper() in valid:
        return explicit[-1].upper()
    stripped = text.upper().strip(".()[]{}: ")
    if stripped in valid:
        return stripped
    tail = text[-800:]
    letters = [letter.upper() for letter in STANDALONE_CHOICE_RE.findall(tail) if letter.upper() in valid]
    if letters:
        return letters[-1]
    lowered = text.lower().strip()
    exact = [key for key, value in choices.items() if lowered == value.lower().strip()]
    if len(exact) == 1:
        return exact[0]
    mentioned = [key for key, value in choices.items() if value.strip() and value.lower().strip() in tail.lower()]
    return mentioned[0] if len(mentioned) == 1 else None


def parse_number(text: str) -> float | None:
    numbers = NUMBER_RE.findall(after_thinking(text or ""))
    return float(numbers[-1]) if numbers else None


def mean_relative_accuracy(prediction: float, target: float) -> float:
    error = abs(prediction - target) if target == 0 else abs((prediction - target) / target)
    thresholds = [0.50 + 0.05 * i for i in range(10)]
    return sum(error <= (1.0 - threshold) for threshold in thresholds) / len(thresholds)


def after_thinking(text: str) -> str:
    return re.split(r"</\s*think\s*>", text, flags=re.IGNORECASE)[-1]
