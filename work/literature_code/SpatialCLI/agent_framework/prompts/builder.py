from __future__ import annotations

import json

from agent_framework.prompts.templates import QWEN_TOOL_CALL_INSTRUCTION
from agent_framework.tools.base import ToolSpec


def build_system_prompt(tool_specs: list[ToolSpec]) -> str:
    if not tool_specs:
        return ""
    blocks = [
        "You have the following tools available.",
        "",
        "Tool call format:",
        QWEN_TOOL_CALL_INSTRUCTION,
        "",
        "Tool list:",
        "<tools>",
        json.dumps([tool_schema(spec) for spec in tool_specs], ensure_ascii=False, indent=2),
        "</tools>",
        "",
        "Examples:",
    ]
    for spec in tool_specs:
        blocks.extend(tool_example_block(spec))
    return "\n".join(blocks).strip()


def tool_schema(spec: ToolSpec) -> dict:
    parameters = json.loads(json.dumps(spec.parameters))
    properties = parameters.setdefault("properties", {})
    properties.setdefault(
        "image_indices",
        {
            "type": "array",
            "items": {"type": "integer", "minimum": 1},
            "minItems": 1,
            "uniqueItems": True,
            "description": (
                "Optional 1-based image/frame numbers. Omit to use the only image in a single-image task "
                "or all images jointly in a multi-image task."
            ),
        },
    )
    return {
        "name": spec.name,
        "description": (
            spec.description.strip()
            + " In a multi-image or sampled-video task, omit image_indices to use all images, or provide "
            "one or more 1-based image/frame numbers to select a subset."
        ),
        "parameters": parameters,
    }


def tool_example_block(spec: ToolSpec) -> list[str]:
    lines = [f"Example for {spec.name}:"]
    if spec.example_description.strip():
        lines.append(spec.example_description.strip())
    lines.extend(
        [
            "<tool_call>",
            json.dumps(spec.example, ensure_ascii=False),
            "</tool_call>",
        ]
    )
    if spec.example_observation is not None:
        lines.extend(
            [
                "The tool may return:",
                json.dumps(spec.example_observation, ensure_ascii=False),
            ]
        )
    lines.append("")
    return lines
