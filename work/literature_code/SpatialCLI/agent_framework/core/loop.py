from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any

from agent_framework.core.llm import call_chat_completion
from agent_framework.core.messages import sanitize_messages, tool_result_message, user_prompt_message
from agent_framework.core.tool_call_parser import assistant_history_content, parse_tool_calls, split_thinking
from agent_framework.core.tool_registry import ToolRegistry
from agent_framework.prompts.builder import build_system_prompt
from agent_framework.utils.json_utils import compact_json


@dataclass
class AgentRunConfig:
    base_url: str
    model: str
    sampling_params: dict[str, Any]
    timeout: float = 1800.0
    mode: str = "agent"
    max_tool_calls: int = 5
    thinking_history: str = "strip_thinking"
    tool_result_role: str = "tool"


class SimpleAgentLoop:
    def __init__(self, *, config: AgentRunConfig, tools: ToolRegistry | None = None):
        self.config = config
        self.tools = tools or ToolRegistry({})

    def run(
        self,
        *,
        image: str | list[str],
        question: str,
        metadata: dict[str, Any] | None = None,
        prompt: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        metadata = metadata or {}
        images = [image] if isinstance(image, str) else list(image)
        if not images:
            raise ValueError("At least one image is required.")
        prompt = prompt or [
            *({"type": "image", "value": path} for path in images),
            {"type": "text", "value": question},
        ]
        if self.config.mode == "direct" or not self.tools.names():
            return self._run_direct(prompt=prompt, started=started, metadata=metadata)
        # Environment-scoped compatibility prompts keep stored benchmark cases
        # unchanged while allowing an external model run to declare coordinate
        # and answer-format contracts explicitly.
        try:
            prefixes = json.loads(os.getenv("AGENT_PROMPT_PREFIXES", "{}"))
        except json.JSONDecodeError:
            prefixes = {}
        benchmark = str(metadata.get("benchmark") or "")
        prefix = prefixes.get(benchmark) if isinstance(prefixes, dict) else None
        if isinstance(prefix, str) and prefix.strip():
            prompt = [*prompt, {"type": "text", "value": prefix.strip()}]
        messages: list[dict[str, Any]] = []
        system_prompt = build_system_prompt(self.tools.specs())
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append(user_prompt_message(prompt))
        transcript = sanitize_messages(messages)
        trajectory: list[dict[str, Any]] = []
        final_answer = ""
        stop_reason = "unknown"
        executed_tool_calls = 0
        limit_error_sent = False
        max_assistant_turns = max(1, self.config.max_tool_calls + 2)

        for assistant_turn in range(max_assistant_turns):
            llm = call_chat_completion(
                base_url=self.config.base_url,
                model=self.config.model,
                messages=messages,
                sampling_params=self.config.sampling_params,
                timeout=self.config.timeout,
            )
            raw = llm.get("content") or ""
            reasoning, visible = split_thinking(raw, llm.get("reasoning"))
            parsed_calls = parse_tool_calls(visible)
            ignored_calls = [call for call in parsed_calls if self.tools.get(call["name"]) is None]
            calls = [call for call in parsed_calls if self.tools.get(call["name"]) is not None]
            step: dict[str, Any] = {
                "assistant_turn": assistant_turn,
                "llm_request_messages": sanitize_messages(messages),
                "llm_sampling_params": self.config.sampling_params,
                "llm": {
                    "ok": llm.get("ok"),
                    "status_code": llm.get("status_code"),
                    "latency_ms": llm.get("latency_ms"),
                    "finish_reason": llm.get("finish_reason"),
                    "usage": llm.get("usage"),
                    "error": llm.get("error"),
                },
                "raw_output": raw,
                "raw_reasoning": reasoning,
                "visible_output": visible,
                "tool_calls": calls,
                "ignored_tool_calls": ignored_calls,
            }
            trajectory.append(step)
            assistant_message = {
                "role": "assistant",
                "content": assistant_history_content(raw, visible, self.config.thinking_history),
            }
            messages.append(assistant_message)
            transcript.append({"role": "assistant", "content": raw, **({"reasoning": reasoning} if reasoning else {})})

            if not llm.get("ok"):
                final_answer = visible
                stop_reason = "llm_error"
                break
            if not calls:
                final_answer = visible
                stop_reason = "final"
                break
            if executed_tool_calls >= self.config.max_tool_calls:
                error_payload = {"error": "max_tool_calls_exceeded", "max_tool_calls": self.config.max_tool_calls}
                tool_msg = tool_result_message(
                    calls[0]["name"],
                    f"tool_limit_{assistant_turn}",
                    append_tool_budget(compact_json(error_payload), remaining=0),
                    role=self.config.tool_result_role,
                )
                messages.append(tool_msg)
                transcript.append(tool_msg)
                step["tool_limit_error"] = error_payload
                if limit_error_sent:
                    final_answer = visible
                    stop_reason = "max_tool_calls_exceeded"
                    break
                limit_error_sent = True
                continue

            step_observations: list[dict[str, Any]] = []
            for call_idx, call in enumerate(calls):
                if executed_tool_calls >= self.config.max_tool_calls:
                    break
                tool = self.tools.get(call["name"])
                call_id = f"{call['name']}_{assistant_turn}_{call_idx}"
                arguments = dict(call.get("arguments") or {})
                requested_images = arguments.pop("image_indices", None)
                legacy_image_index = arguments.pop("image_index", None)
                if requested_images is None and legacy_image_index is not None:
                    requested_images = [legacy_image_index]
                selected_images, image_indices = select_tool_images(images, requested_images)
                tool_metadata = {
                    **metadata,
                    "image_indices": image_indices,
                    "num_images": len(images),
                }
                if len(image_indices) == 1:
                    tool_metadata["image_index"] = image_indices[0]
                result = call_tool_with_images(
                    tool=tool,
                    images=selected_images,
                    image_indices=image_indices,
                    arguments=arguments,
                    metadata=tool_metadata,
                )
                executed_tool_calls += 1
                remaining_tool_calls = max(0, self.config.max_tool_calls - executed_tool_calls)
                result_msg = tool_result_message(
                    tool.spec.name,
                    call_id,
                    append_tool_budget(result.model_text, remaining=remaining_tool_calls),
                    result.model_image,
                    role=self.config.tool_result_role,
                )
                messages.append(result_msg)
                transcript.append(result_msg)
                step_observations.append(
                    {
                        "call": call,
                        "image_indices": image_indices,
                        **({"image_index": image_indices[0]} if len(image_indices) == 1 else {}),
                        "ok": result.ok,
                        "model_text": result.model_text,
                        "model_image": result.model_image,
                        "raw": result.raw,
                        "error": result.error,
                        "tool_calls_remaining": remaining_tool_calls,
                    }
                )
            step["observations"] = step_observations

        else:
            final_answer = final_answer or ""
            stop_reason = "assistant_turn_limit"

        return {
            "mode": "agent",
            "final_answer": (final_answer or "").strip(),
            "stop_reason": stop_reason,
            "transcript_messages": transcript,
            "trajectory": trajectory,
            "num_tool_calls": executed_tool_calls,
            "max_tool_calls": self.config.max_tool_calls,
            "thinking_history": self.config.thinking_history,
            "tool_result_role": self.config.tool_result_role,
            "latency_ms": (time.perf_counter() - started) * 1000.0,
        }

    def _run_direct(
        self,
        *,
        prompt: list[dict[str, Any]],
        started: float,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Intentionally environment-scoped: external-model prompt probes can
        # attach benchmark-specific clarifications without changing stored cases.
        try:
            prefixes = json.loads(os.getenv("DIRECT_PROMPT_PREFIXES", "{}"))
        except json.JSONDecodeError:
            prefixes = {}
        benchmark = str((metadata or {}).get("benchmark") or "")
        prefix = prefixes.get(benchmark) if isinstance(prefixes, dict) else None
        if isinstance(prefix, str) and prefix.strip():
            prompt = [*prompt, {"type": "text", "value": prefix.strip()}]
        messages = [user_prompt_message(prompt)]
        llm = call_chat_completion(
            base_url=self.config.base_url,
            model=self.config.model,
            messages=messages,
            sampling_params=self.config.sampling_params,
            timeout=self.config.timeout,
        )
        raw = llm.get("content") or ""
        reasoning, visible = split_thinking(raw, llm.get("reasoning"))
        return {
            "mode": "direct",
            "final_answer": visible.strip(),
            "stop_reason": "final" if llm.get("ok") else "llm_error",
            "transcript_messages": [
                *sanitize_messages(messages),
                {"role": "assistant", "content": raw, **({"reasoning": reasoning} if reasoning else {})},
            ],
            "trajectory": [
                {
                    "assistant_turn": 0,
                    "llm_request_messages": sanitize_messages(messages),
                    "llm_sampling_params": self.config.sampling_params,
                    "llm": {
                        "ok": llm.get("ok"),
                        "status_code": llm.get("status_code"),
                        "latency_ms": llm.get("latency_ms"),
                        "finish_reason": llm.get("finish_reason"),
                        "usage": llm.get("usage"),
                        "error": llm.get("error"),
                    },
                    "raw_output": raw,
                    "raw_reasoning": reasoning,
                    "visible_output": visible,
                }
            ],
            "num_tool_calls": 0,
            "thinking_history": self.config.thinking_history,
            "latency_ms": (time.perf_counter() - started) * 1000.0,
        }


def append_tool_budget(text: str, *, remaining: int) -> str:
    remaining = max(0, int(remaining))
    if remaining == 0:
        notice = (
            "[Tool-call budget exhausted: no more tool calls are allowed. "
            "Answer the question immediately using the available information.]"
        )
    else:
        noun = "call" if remaining == 1 else "calls"
        notice = f"[Tool-call budget: at most {remaining} more tool {noun} may be made.]"
    return f"{text.rstrip()}\n\n{notice}" if text.strip() else notice


def select_tool_image(images: list[str], requested: Any) -> tuple[str, int]:
    try:
        index = int(requested) if requested is not None else 1
    except (TypeError, ValueError):
        index = 1
    index = min(max(index, 1), len(images))
    return images[index - 1], index


def select_tool_images(images: list[str], requested: Any) -> tuple[list[str], list[int]]:
    """Select one or more images while preserving the model's requested order.

    Omitted selection means every image. The old scalar image_index behavior is
    accepted internally for saved trajectories, although only image_indices is
    exposed in new tool schemas.
    """
    if requested is None:
        indices = list(range(1, len(images) + 1))
    else:
        values = requested if isinstance(requested, list) else [requested]
        indices = []
        for value in values:
            try:
                index = int(value)
            except (TypeError, ValueError):
                continue
            index = min(max(index, 1), len(images))
            if index not in indices:
                indices.append(index)
        if not indices:
            indices = list(range(1, len(images) + 1))
    return [images[index - 1] for index in indices], indices


def call_tool_with_images(
    *,
    tool: Any,
    images: list[str],
    image_indices: list[int],
    arguments: dict[str, Any],
    metadata: dict[str, Any],
):
    """Execute one logical tool call on selected images.

    Geometry tools can opt into joint multi-image inference. Existing
    single-image tools are called once per selected image and their compact JSON
    observations are merged into one result without changing the ReAct loop.
    """
    if tool.spec.supports_multiple_images:
        return tool.call(image=images, arguments=arguments, metadata=metadata)
    if len(images) == 1:
        return tool.call(image=images[0], arguments=arguments, metadata=metadata)

    from agent_framework.tools.base import ToolResult

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    raw_calls: list[dict[str, Any]] = []
    all_ok = True
    decoder = json.JSONDecoder()
    for image, image_index in zip(images, image_indices):
        per_image_metadata = {**metadata, "image_index": image_index, "image_indices": [image_index]}
        observation = tool.call(image=image, arguments=arguments, metadata=per_image_metadata)
        all_ok = all_ok and observation.ok
        raw_calls.append({"image_index": image_index, "raw": observation.raw, "error": observation.error})
        try:
            payload, _ = decoder.raw_decode(observation.model_text.lstrip())
        except (json.JSONDecodeError, TypeError):
            payload = {}
        items = payload.get("result") if isinstance(payload, dict) else None
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    results.append({"image_index": image_index, **item})
        if not observation.ok:
            errors.append({"image_index": image_index, "error": observation.error or payload.get("error")})

    compact: dict[str, Any] = {"count": len(results), "result": results}
    if errors:
        compact["errors"] = errors
    return ToolResult(
        ok=all_ok,
        model_text=compact_json(compact),
        raw={"per_image": raw_calls},
        error={"type": "partial_or_complete_failure", "items": errors} if errors else None,
    )
