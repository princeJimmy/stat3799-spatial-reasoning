# Copyright 2026 Bytedance Ltd. and/or its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import re
from typing import Any


THINK_END_RE = re.compile(r"</\s*think\s*>", flags=re.IGNORECASE)
YES_NO_RE = re.compile(r"\b(yes|no)\b", flags=re.IGNORECASE)


def after_thinking(text: str) -> str:
    """Return the same final-answer region used by SpatialCLI."""
    return THINK_END_RE.split(text or "")[-1]


def extract_answer(text: str) -> str | None:
    matches = YES_NO_RE.findall(after_thinking(text))
    return matches[-1].lower() if matches else None


def normalize_ground_truth(ground_truth: Any) -> str | None:
    if isinstance(ground_truth, dict):
        ground_truth = ground_truth.get("answer") or ground_truth.get("target")
    value = str(ground_truth or "").strip().lower()
    return value if value in {"yes", "no"} else None


def compute_score(solution_str: str, ground_truth: Any, **_: Any) -> dict[str, Any]:
    prediction = extract_answer(solution_str)
    target = normalize_ground_truth(ground_truth)
    acc = float(prediction is not None and target is not None and prediction == target)
    return {
        "score": acc,
        "acc": acc,
        "pred": prediction or "",
        "answer_format": "yes_no" if prediction else "none",
        "format_score": float(prediction is not None),
    }
