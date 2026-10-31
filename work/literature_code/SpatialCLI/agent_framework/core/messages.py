from __future__ import annotations

from typing import Any

from agent_framework.utils.coords import normalize_image_url
from agent_framework.utils.image_io import image_part, text_part


def user_prompt_message(prompt: list[dict[str, Any]]) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for part in prompt:
        kind = part.get("type")
        value = str(part.get("value") or "")
        if kind == "image" and value:
            content.append(image_part(value))
        elif kind == "text" and value:
            content.append(text_part(value))
    return {"role": "user", "content": content}


def tool_result_message(
    name: str,
    call_id: str,
    text: str,
    image: str | None = None,
    *,
    role: str = "tool",
) -> dict[str, Any]:
    if role not in {"tool", "user"}:
        raise ValueError(f"Unsupported tool result role: {role}")
    if role == "user":
        text = f"[Tool result for {name}]\n{text}"
    if image:
        content: Any = [text_part(text), {"type": "image_url", "image_url": {"url": normalize_image_url(image)}}]
    else:
        content = text
    if role == "user":
        return {"role": "user", "content": content}
    return {"role": "tool", "name": name, "tool_call_id": call_id, "content": content}


def sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        item = dict(msg)
        content = item.get("content")
        if isinstance(content, list):
            item["content"] = [
                part
                for part in content
                if not (isinstance(part, dict) and part.get("type") in {"image", "image_url", "video"})
            ]
        out.append(item)
    return out
