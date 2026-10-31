from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_framework.tools.base import Tool, ToolSpec


@dataclass
class ToolRegistry:
    tools: dict[str, Tool]

    @classmethod
    def from_tools(cls, tools: list[Tool]) -> "ToolRegistry":
        by_name: dict[str, Tool] = {}
        for tool in tools:
            if tool.spec.name in by_name:
                raise ValueError(
                    f"Duplicate exposed tool name: {tool.spec.name}. "
                    "Choose only one implementation for a model-visible tool name in one run."
                )
            by_name[tool.spec.name] = tool
        return cls(by_name)

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def specs(self) -> list[ToolSpec]:
        return [tool.spec for tool in self.tools.values()]

    def names(self) -> list[str]:
        return list(self.tools)

    def call(
        self,
        name: str,
        *,
        image: str | list[str],
        arguments: dict[str, Any],
        metadata: dict[str, Any] | None,
    ) -> Any:
        tool = self.get(name)
        if tool is None:
            return None
        return tool.call(image=image, arguments=arguments, metadata=metadata)
