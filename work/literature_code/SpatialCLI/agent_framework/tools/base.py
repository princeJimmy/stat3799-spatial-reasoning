from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolSpec:
    tool_id: str
    name: str
    signature: str
    description: str
    parameters: dict[str, Any]
    example: dict[str, Any]
    example_description: str = ""
    example_observation: dict[str, Any] | None = None
    supports_multiple_images: bool = False


@dataclass
class ToolResult:
    ok: bool
    model_text: str
    raw: dict[str, Any] = field(default_factory=dict)
    model_image: str | None = None
    error: dict[str, Any] | None = None


class Tool(Protocol):
    spec: ToolSpec

    def call(
        self,
        *,
        image: str | list[str],
        arguments: dict[str, Any],
        metadata: dict[str, Any] | None = None,
    ) -> ToolResult:
        ...
