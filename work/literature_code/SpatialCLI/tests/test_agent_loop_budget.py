from __future__ import annotations

from dataclasses import dataclass

from agent_framework.core.loop import AgentRunConfig, SimpleAgentLoop, append_tool_budget
from agent_framework.core.tool_registry import ToolRegistry
from agent_framework.tools.base import ToolResult, ToolSpec


@dataclass
class FakeTool:
    spec = ToolSpec(
        tool_id="fake",
        name="query_fake",
        signature="query_fake()",
        description="Return a fake observation.",
        parameters={"type": "object", "properties": {}},
        example={},
    )

    def call(self, *, image, arguments, metadata=None):
        return ToolResult(ok=True, model_text='{"value":1}')


def llm_response(content: str) -> dict:
    return {
        "ok": True,
        "status_code": 200,
        "latency_ms": 1.0,
        "content": content,
        "reasoning": None,
        "finish_reason": "stop",
        "usage": {},
        "error": None,
    }


def test_append_tool_budget_text() -> None:
    assert append_tool_budget("result", remaining=2).endswith(
        "[Tool-call budget: at most 2 more tool calls may be made.]"
    )
    assert append_tool_budget("result", remaining=0).endswith(
        "[Tool-call budget exhausted: no more tool calls are allowed. "
        "Answer the question immediately using the available information.]"
    )


def test_loop_appends_decreasing_budget_to_tool_messages(monkeypatch) -> None:
    requests = []
    responses = iter(
        [
            llm_response('<tool_call>{"name":"query_fake","arguments":{}}</tool_call>'),
            llm_response('<tool_call>{"name":"query_fake","arguments":{}}</tool_call>'),
            llm_response("done"),
        ]
    )

    def fake_chat_completion(**kwargs):
        requests.append(kwargs["messages"])
        return next(responses)

    monkeypatch.setattr("agent_framework.core.loop.call_chat_completion", fake_chat_completion)
    config = AgentRunConfig(
        base_url="http://unused/v1",
        model="default",
        sampling_params={},
        mode="agent",
        max_tool_calls=2,
    )
    agent = SimpleAgentLoop(config=config, tools=ToolRegistry.from_tools([FakeTool()]))
    result = agent.run(image="unused.png", question="test")

    first_tool_message = next(message for message in requests[1] if message["role"] == "tool")
    assert first_tool_message["content"].endswith(
        "[Tool-call budget: at most 1 more tool call may be made.]"
    )
    second_tool_message = [message for message in requests[2] if message["role"] == "tool"][-1]
    assert second_tool_message["content"].endswith(
        "[Tool-call budget exhausted: no more tool calls are allowed. "
        "Answer the question immediately using the available information.]"
    )
    assert result["final_answer"] == "done"
    assert result["num_tool_calls"] == 2
    assert result["trajectory"][0]["observations"][0]["model_text"] == '{"value":1}'
    assert result["trajectory"][0]["observations"][0]["tool_calls_remaining"] == 1
    assert result["trajectory"][1]["observations"][0]["tool_calls_remaining"] == 0


def test_multiple_calls_in_one_turn_use_actual_remaining_budget(monkeypatch) -> None:
    requests = []
    responses = iter(
        [
            llm_response(
                '<tool_call>{"name":"query_fake","arguments":{}}</tool_call>'
                '<tool_call>{"name":"query_fake","arguments":{}}</tool_call>'
            ),
            llm_response("done"),
        ]
    )

    def fake_chat_completion(**kwargs):
        requests.append(kwargs["messages"])
        return next(responses)

    monkeypatch.setattr("agent_framework.core.loop.call_chat_completion", fake_chat_completion)
    config = AgentRunConfig(
        base_url="http://unused/v1",
        model="default",
        sampling_params={},
        mode="agent",
        max_tool_calls=2,
    )
    agent = SimpleAgentLoop(config=config, tools=ToolRegistry.from_tools([FakeTool()]))
    result = agent.run(image="unused.png", question="test")

    tool_messages = [message for message in requests[1] if message["role"] == "tool"]
    assert len(tool_messages) == 2
    assert "at most 1 more tool call" in tool_messages[0]["content"]
    assert "budget exhausted" in tool_messages[1]["content"]
    assert [item["tool_calls_remaining"] for item in result["trajectory"][0]["observations"]] == [1, 0]


def test_loop_can_return_xml_tool_results_as_user_messages(monkeypatch) -> None:
    requests = []
    responses = iter(
        [
            llm_response('<tool_call>{"name":"query_fake","arguments":{}}</tool_call>'),
            llm_response("done"),
        ]
    )

    def fake_chat_completion(**kwargs):
        requests.append(kwargs["messages"])
        return next(responses)

    monkeypatch.setattr("agent_framework.core.loop.call_chat_completion", fake_chat_completion)
    config = AgentRunConfig(
        base_url="http://unused/v1",
        model="default",
        sampling_params={},
        mode="agent",
        max_tool_calls=1,
        tool_result_role="user",
    )
    agent = SimpleAgentLoop(config=config, tools=ToolRegistry.from_tools([FakeTool()]))
    result = agent.run(image="unused.png", question="test")

    observation = next(
        message
        for message in requests[1]
        if message["role"] == "user" and isinstance(message["content"], str)
    )
    assert observation["role"] == "user"
    assert observation["content"].startswith("[Tool result for query_fake]\n")
    assert "tool_call_id" not in observation
    assert result["final_answer"] == "done"
    assert result["tool_result_role"] == "user"


def test_agent_benchmark_prompt_prefix_is_appended(monkeypatch) -> None:
    requests = []

    def fake_chat_completion(**kwargs):
        requests.append(kwargs["messages"])
        return llm_response("point2")

    monkeypatch.setattr("agent_framework.core.loop.call_chat_completion", fake_chat_completion)
    monkeypatch.setenv("AGENT_PROMPT_PREFIXES", '{"DA-2K":"coordinate contract"}')
    config = AgentRunConfig(
        base_url="http://unused/v1",
        model="default",
        sampling_params={},
        mode="agent",
    )
    agent = SimpleAgentLoop(config=config, tools=ToolRegistry.from_tools([FakeTool()]))
    result = agent.run(image="unused.png", question="test", metadata={"benchmark": "DA-2K"})

    user_message = next(message for message in requests[0] if message["role"] == "user")
    user_texts = [part["text"] for part in user_message["content"] if part["type"] == "text"]
    assert user_texts == ["test", "coordinate contract"]
    assert result["final_answer"] == "point2"
