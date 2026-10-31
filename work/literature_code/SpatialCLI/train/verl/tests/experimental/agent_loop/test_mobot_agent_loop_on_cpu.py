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

import asyncio
import hashlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml

from verl.experimental.agent_loop.agent_loop import route_agent_names
from verl.experimental.agent_loop.mobot_agent_loop import MoBotAgentLoop, append_tool_budget, mobot_system_prompt
from verl.experimental.agent_loop.tool_agent_loop import AgentState, ToolAgentLoop
from verl.experimental.reward_loop.reward_manager.naive import select_reward_response
from verl.tools.schemas import OpenAIFunctionToolSchema, ToolResponse
from verl.utils.reward_score.mcq_answer import compute_score


def test_data_source_agent_routing_uses_exact_match_and_fallback():
    routed = route_agent_names(
        np.array(["MindCube-Train-JSON", "DA-2K", "MindCubeBench-JSON"], dtype=object),
        default_agent_loop="single_turn_agent",
        data_source_agent_loops={
            "MindCube-Train-JSON": "mobot_agent",
            "MindCubeBench-JSON": "mobot_agent",
        },
    )
    assert routed.tolist() == ["mobot_agent", "single_turn_agent", "mobot_agent"]


def test_budget_notice_counts_down_and_exhausts():
    assert "at most 4 more tool calls" in append_tool_budget('{"result":[]}', 4)
    assert "no more tool calls are allowed" in append_tool_budget("", 0)


def test_mobot_prompt_uses_xml_protocol_and_examples():
    schema = SimpleNamespace(
        model_dump=lambda **_: {
            "function": {
                "name": "query_pose",
                "description": "pose description",
                "parameters": {"type": "object", "properties": {}},
            }
        }
    )
    prompt = mobot_system_prompt([SimpleNamespace(tool_schema=schema)])
    assert "<tool_call>" in prompt
    assert '"name": "query_pose"' in prompt
    assert "camera motion" in prompt


def test_mobot_prompt_matches_persisted_agentic_mobot_prompt_token_for_token():
    config_path = Path(__file__).parents[3] / "verl" / "tools" / "config" / "mobot_tool_config.yaml"
    config = yaml.safe_load(config_path.read_text())
    tools = [
        SimpleNamespace(tool_schema=OpenAIFunctionToolSchema.model_validate(item["tool_schema"]))
        for item in config["tools"]
    ]

    prompt = mobot_system_prompt(tools)

    assert len(prompt) == 9050
    assert hashlib.sha256(prompt.encode()).hexdigest() == (
        "78e71ae2fc2b75e9dbf99b4bdda2a32f022abb0c62a45487c58f4538d623815c"
    )


def test_reward_grades_only_final_agent_answer():
    trajectory = '<tool_call>{"name":"query_pose","arguments":{"query":"camera motion"}}</tool_call>'
    final = '{"answer": "C"}'
    assert compute_score(trajectory + final, "C")["score"] < 1.0
    selected = select_reward_response(trajectory + final, {"reward_response": final})
    assert compute_score(selected, "C")["score"] == 1.0


def test_reward_response_falls_back_for_direct_rollout():
    assert select_reward_response('{"answer": "B"}', {}) == '{"answer": "B"}'


def test_mobot_loop_enforces_one_shared_budget(monkeypatch):
    async def fake_parent_call(self, tool_call, tools_kwargs, agent_data):
        return ToolResponse(text="ok"), 0.75, {"called": True}

    monkeypatch.setattr(ToolAgentLoop, "_call_tool", fake_parent_call)
    loop = object.__new__(MoBotAgentLoop)
    loop.max_tool_calls = 1
    agent_data = SimpleNamespace(extra_fields={})

    first = asyncio.run(loop._call_tool(SimpleNamespace(), {}, agent_data))
    second = asyncio.run(loop._call_tool(SimpleNamespace(), {}, agent_data))

    assert first[1] == 0.0
    assert "no more tool calls are allowed" in first[0].text
    assert agent_data.extra_fields["mobot_tool_call_count"] == 1
    assert second[2]["budget_exhausted"] is True


def test_same_turn_tool_calls_run_concurrently_but_render_in_call_order(monkeypatch):
    started = []
    finished = []
    rendered_message_batches = []

    async def fake_reserved_call(self, tool_call, tools_kwargs, agent_data, *, remaining):
        started.append(tool_call.name)
        if tool_call.name == "first":
            await asyncio.sleep(0.01)
        finished.append(tool_call.name)
        return ToolResponse(text=f"response:{tool_call.name}:remaining={remaining}"), 0.0, {"called": True}

    async def fake_apply_chat_template(self, messages, **kwargs):
        rendered_message_batches.append((messages, kwargs))
        return [101, 102, 103]

    monkeypatch.setattr(MoBotAgentLoop, "_call_tool_with_reserved_budget", fake_reserved_call)
    monkeypatch.setattr(MoBotAgentLoop, "apply_chat_template", fake_apply_chat_template)
    loop = object.__new__(MoBotAgentLoop)
    loop.max_parallel_calls = 8
    loop.max_tool_calls = 2
    loop.response_length = 32
    agent_data = SimpleNamespace(
        extra_fields={},
        tool_calls=[SimpleNamespace(name="first"), SimpleNamespace(name="second"), SimpleNamespace(name="third")],
        tools_kwargs={},
        metrics={},
        messages=[],
        prompt_ids=[1, 2],
        response_mask=[1],
        response_logprobs=[-0.5],
        tool_rewards=[],
        user_turns=0,
    )

    state = asyncio.run(loop._handle_processing_tools_state(agent_data))

    assert state == AgentState.GENERATING
    assert started == ["first", "second"]
    assert finished == ["second", "first"]
    assert agent_data.extra_fields["mobot_tool_call_count"] == 2
    assert agent_data.tool_calls == []
    assert rendered_message_batches == [
        (
            [
                {"role": "tool", "content": "response:first:remaining=1"},
                {"role": "tool", "content": "response:second:remaining=0"},
            ],
            {"remove_system_prompt": True},
        )
    ]
    assert agent_data.messages == [
        {"role": "tool", "content": "response:first:remaining=1"},
        {"role": "tool", "content": "response:second:remaining=0"},
    ]
    assert agent_data.prompt_ids == [1, 2, 101, 102, 103]
    assert agent_data.response_mask == [1, 0, 0, 0]
    assert agent_data.response_logprobs == [-0.5, 0.0, 0.0, 0.0]
    assert agent_data.tool_rewards == [0.0, 0.0]
    assert agent_data.user_turns == 1
