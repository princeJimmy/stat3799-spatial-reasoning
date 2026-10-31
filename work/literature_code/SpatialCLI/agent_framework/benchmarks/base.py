from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class BenchmarkCase:
    index: int
    image: str
    question: str
    raw: dict[str, Any]
    images: list[str] = field(default_factory=list)
    prompt: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.images and self.image:
            self.images = [self.image]
        if not self.image and self.images:
            self.image = self.images[0]
        if not self.prompt:
            self.prompt = [
                *({"type": "image", "value": path} for path in self.images),
                {"type": "text", "value": self.question},
            ]


class BenchmarkAdapter(Protocol):
    name: str

    def load_cases(self, cases_root: Path, limit: int | None = None) -> list[BenchmarkCase]:
        ...

    def score(self, case: BenchmarkCase, answer: str) -> dict[str, Any]:
        ...
