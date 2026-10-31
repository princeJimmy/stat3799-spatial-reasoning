import pytest

from agent_framework.run_eval_queue import parse_benchmark_tools


def test_parse_benchmark_tools() -> None:
    assert parse_benchmark_tools("DA-2K=depth; MindCube=pose") == {
        "DA-2K": "depth",
        "MindCube": "pose",
    }


def test_parse_benchmark_tools_allows_empty_tool_list() -> None:
    assert parse_benchmark_tools("DA-2K=") == {"DA-2K": ""}


def test_parse_benchmark_tools_rejects_missing_separator() -> None:
    with pytest.raises(ValueError, match="expected BENCHMARK="):
        parse_benchmark_tools("DA-2K")
