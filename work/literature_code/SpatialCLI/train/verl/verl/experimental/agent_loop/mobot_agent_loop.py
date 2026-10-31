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

"""Budget-aware MoBot ReAct loop for visual agentic reinforcement learning."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from verl.experimental.agent_loop.agent_loop import AgentLoopOutput, ToolListWrap, register
from verl.experimental.agent_loop.tool_agent_loop import AgentData, AgentState, ToolAgentLoop
from verl.utils.profiler import simple_timer


TOOL_EXAMPLES = {
    "query_locate": {
        "call": {"name": "query_locate", "arguments": {"query": "red mug"}},
        "observation": {"count": 1, "result": [{"bbox_2d": [532, 470, 628, 675], "point_2d": [580, 572]}]},
    },
    "query_segment": {
        "call": {"name": "query_segment", "arguments": {"query": "red mug"}},
        "observation": {
            "count": 1,
            "result": [
                {
                    "bbox_2d": [532, 470, 628, 675],
                    "point_2d": [580, 572],
                    "polygon_2d": [[[548, 475], [605, 472], [623, 516], [609, 670]]],
                }
            ],
        },
    },
    "query_depth": {
        "call": {"name": "query_depth", "arguments": {"points": [[320, 480], [700, 510], [510, 260]]}},
        "observation": {
            "result": [
                {"point_2d": [320, 480], "depth_m": 2.41},
                {"point_2d": [700, 510], "depth_m": 4.12},
                {"point_2d": [510, 260], "depth_m": 6.03},
            ]
        },
    },
    "query_pose": {
        "call": {"name": "query_pose", "arguments": {"query": "camera motion"}},
        "observation": {
            "result": [
                {
                    "from_image": 1,
                    "to_image": 2,
                    "position": {"direction": "forward-right", "axes": ["+X", "-Z"]},
                    "view_rotation": {"direction": "right", "axes": ["+Y"], "dominant_axis": "+Y"},
                }
            ]
        },
    },
}


def _match_agentic_mobot_parameter_order(parameters: dict[str, Any]) -> dict[str, Any]:
    """Restore the JSON key order used by SpatialCLI's prompt builder.

    Tool configs are validated through Pydantic before reaching this module.
    Pydantic emits declared fields (notably ``description``) before extra JSON
    Schema constraints, which changes the serialized prompt even though the
    parsed schema is equivalent.  SpatialCLI builds these two properties as
    plain dictionaries, so restore their insertion order for token-level prompt
    parity with its persisted trajectories.
    """
    parameters = dict(parameters)
    properties = parameters.get("properties")
    if not isinstance(properties, dict):
        return parameters

    property_orders = {
        "image_indices": ("type", "items", "minItems", "uniqueItems", "description"),
        "points": ("type", "minItems", "description", "items"),
    }
    ordered_properties = {}
    for name, schema in properties.items():
        if not isinstance(schema, dict) or name not in property_orders:
            ordered_properties[name] = schema
            continue
        order = property_orders[name]
        ordered_properties[name] = {
            **{key: schema[key] for key in order if key in schema},
            **{key: value for key, value in schema.items() if key not in order},
        }
    parameters["properties"] = ordered_properties
    return parameters


def append_tool_budget(text: str, remaining: int) -> str:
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


def mobot_system_prompt(tools: list[Any]) -> str:
    schemas = []
    for tool in tools:
        function = tool.tool_schema.model_dump(exclude_unset=True, exclude_none=True)["function"]
        schema = {
            "name": function["name"],
            "description": function["description"],
            "parameters": _match_agentic_mobot_parameter_order(function["parameters"]),
        }
        schemas.append(schema)
    blocks = [
        "You have the following tools available.",
        "",
        "Tool call format:",
        "For each function call, return a JSON object with function name and arguments within "
        "<tool_call></tool_call> XML tags:",
        "",
        "<tool_call>",
        '{"name": <function-name>, "arguments": <args-json-object>}',
        "</tool_call>",
        "",
        "Tool list:",
        "<tools>",
        json.dumps(schemas, ensure_ascii=False, indent=2),
        "</tools>",
        "",
        "Examples:",
    ]
    for schema in schemas:
        name = schema["name"]
        example = TOOL_EXAMPLES.get(name)
        if not example:
            continue
        blocks.extend(
            [
                f"Example for {name}:",
                "<tool_call>",
                json.dumps(example["call"], ensure_ascii=False),
                "</tool_call>",
                "The tool may return:",
                json.dumps(example["observation"], ensure_ascii=False),
                "",
            ]
        )
    return "\n".join(blocks).strip()


@register("mobot_agent")
class MoBotAgentLoop(ToolAgentLoop):
    """MoBot-compatible all-tools loop with one shared logical call budget."""

    def __init__(self, *args, tools: ToolListWrap | None = None, **kwargs):
        super().__init__(*args, tools=tools, **kwargs)
        self.max_tool_calls = int(self.rollout_config.agent.max_tool_calls)
        self.max_assistant_turns = self.max_tool_calls + 2
        self._mobot_system_prompt = mobot_system_prompt(tools.tools if tools else [])

    async def run(self, sampling_params: dict[str, Any], **kwargs) -> AgentLoopOutput:
        raw_prompt = list(kwargs["raw_prompt"])
        if self._mobot_system_prompt:
            raw_prompt.insert(0, {"role": "system", "content": self._mobot_system_prompt})
        return await super().run(sampling_params, **{**kwargs, "raw_prompt": raw_prompt})

    async def _handle_pending_state(self, agent_data: AgentData, sampling_params: dict[str, Any]) -> AgentState:
        # The canonical MoBot prompt already embeds schemas and examples, so do
        # not let the model chat template inject a second tool declaration.
        agent_data.prompt_ids = await self.apply_chat_template(
            agent_data.messages,
            tools=None,
            images=agent_data.image_data,
            videos=agent_data.video_data,
            audios=agent_data.audio_data,
            mm_processor_kwargs=agent_data.mm_processor_kwargs,
        )
        return AgentState.GENERATING

    async def _handle_generating_state(
        self, agent_data: AgentData, sampling_params: dict[str, Any], ignore_termination: bool = False
    ) -> AgentState:
        state = await super()._handle_generating_state(agent_data, sampling_params, ignore_termination)
        response = self.tokenizer.decode(agent_data.response_ids, skip_special_tokens=True)
        if state == AgentState.TERMINATED:
            agent_data.extra_fields["reward_response"] = response
        return state

    async def _handle_processing_tools_state(self, agent_data: AgentData) -> AgentState:
        """Execute same-turn calls concurrently and render their responses together.

        Calls in one assistant turn cannot depend on each other's observations,
        so they can run concurrently. Budget slots and response ordering still
        follow call order. Rendering the ordered observations in one batch avoids
        empty assistant turns between tool responses.
        """
        calls = list(agent_data.tool_calls[: self.max_parallel_calls])
        if not calls:
            return AgentState.GENERATING

        count = int(agent_data.extra_fields.get("mobot_tool_call_count", 0))
        # Once the execution budget is already exhausted, preserve the offline
        # loop's single limit-error observation so the model can answer again.
        calls_to_run = calls[:1] if count >= self.max_tool_calls else calls[: self.max_tool_calls - count]
        add_messages: list[dict[str, Any]] = []
        try:
            with simple_timer("tool_calls", agent_data.metrics):
                if count >= self.max_tool_calls:
                    responses = [await self._call_tool(calls_to_run[0], agent_data.tools_kwargs, agent_data)]
                else:
                    responses = await asyncio.gather(
                        *(
                            self._call_tool_with_reserved_budget(
                                tool_call,
                                agent_data.tools_kwargs,
                                agent_data,
                                remaining=self.max_tool_calls - count - index - 1,
                            )
                            for index, tool_call in enumerate(calls_to_run)
                        )
                    )
                    agent_data.extra_fields["mobot_tool_call_count"] = count + len(calls_to_run)
        finally:
            agent_data.tool_calls = []

        # asyncio.gather preserves the input task order even when calls finish out of order.
        for tool_response, tool_reward, _ in responses:
            if tool_response.image or tool_response.video:
                raise ValueError("MoBot tools must return text-only observations")
            add_messages.append({"role": "tool", "content": tool_response.text or ""})
            if tool_reward is not None:
                agent_data.tool_rewards.append(tool_reward)

        agent_data.messages.extend(add_messages)
        response_ids = await self.apply_chat_template(add_messages, remove_system_prompt=True)
        if len(agent_data.response_mask) + len(response_ids) >= self.response_length:
            return AgentState.TERMINATED

        agent_data.prompt_ids += response_ids
        agent_data.response_mask += [0] * len(response_ids)
        if agent_data.response_logprobs:
            agent_data.response_logprobs += [0.0] * len(response_ids)
        agent_data.user_turns += 1
        return AgentState.GENERATING

    async def _call_tool_with_reserved_budget(
        self,
        tool_call,
        tools_kwargs: dict[str, Any],
        agent_data: AgentData,
        *,
        remaining: int,
    ):
        """Execute a call whose shared-budget position was reserved before concurrency."""
        response, _tool_reward, metrics = await super()._call_tool(tool_call, tools_kwargs, agent_data)
        return self._budget_response(response.text or "", remaining), 0.0, metrics

    async def _call_tool(self, tool_call, tools_kwargs: dict[str, Any], agent_data: AgentData):
        count = int(agent_data.extra_fields.get("mobot_tool_call_count", 0))
        if count >= self.max_tool_calls:
            message = json.dumps(
                {"error": "max_tool_calls_exceeded", "max_tool_calls": self.max_tool_calls},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            return self._budget_response(message, 0), 0.0, {"budget_exhausted": True}

        response, _tool_reward, metrics = await super()._call_tool(tool_call, tools_kwargs, agent_data)
        count += 1
        agent_data.extra_fields["mobot_tool_call_count"] = count
        remaining = self.max_tool_calls - count
        return self._budget_response(response.text or "", remaining), 0.0, metrics

    @staticmethod
    def _budget_response(text: str, remaining: int):
        from verl.tools.schemas import ToolResponse

        return ToolResponse(text=append_tool_budget(text, remaining))
