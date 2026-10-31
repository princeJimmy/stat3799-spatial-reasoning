from __future__ import annotations

import json
import re
from typing import Any


TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.IGNORECASE | re.DOTALL)


def split_thinking(text: str, reasoning: str | None = None) -> tuple[str | None, str]:
    if "</think>" not in (text or ""):
        return (reasoning, text or "") if reasoning else (None, text or "")
    before, after = (text or "").split("</think>", 1)
    before = before.replace("<think>", "").strip()
    return reasoning or before or None, after.strip()


def assistant_history_content(raw_content: str, visible_content: str, thinking_history: str) -> str:
    if thinking_history == "keep_thinking":
        return raw_content or visible_content
    return visible_content


def parse_tool_calls(text: str) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for match in TOOL_CALL_RE.finditer(text or ""):
        raw_inner = match.group(1).strip()
        cleaned = strip_code_fence(raw_inner)
        try:
            data = json.loads(cleaned)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("name")
        arguments = data.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            continue
        calls.append({"name": name.strip(), "arguments": arguments, "raw": match.group(0).strip()})
    return calls


def strip_code_fence(text: str) -> str:
    text = (text or "").strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines:
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()

