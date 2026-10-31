from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_framework.benchmarks.base import BenchmarkCase
from agent_framework.benchmarks.registry import get_benchmark
from agent_framework.benchmarks.offline_cases import OfflineMCQAdapter, parse_mcq_answer
from agent_framework.core.loop import select_tool_image, select_tool_images
from agent_framework.core.messages import user_prompt_message
from agent_framework.run_eval_queue import OBSERVATION_BENCHMARKS, STABLE_GAIN_BENCHMARKS, ordered_queue


def test_registry_contains_paper_benchmarks():
    names = [
        "SpatialCLI-Bench",
        "MindCube",
        "MMSI-Bench-Motion-Cam",
        "MMSI-Bench-Pos-Cam-Cam",
        "BOPASK-Trajectory",
        "BOPASK-Object-Rearrangement",
    ]
    assert [get_benchmark(name).name for name in names] == names


def test_spatialcli_bench_adapter_reads_six_choice_records(tmp_path):
    root = tmp_path / "SpatialCLI-Bench"
    root.mkdir()
    row = {
        "prompt": [
            {"type": "image", "value": "/tmp/one.jpg"},
            {"type": "text", "value": "Which relation?\nA: one\nB: two\nC: three\nD: four\nE: five\nF: six"},
        ],
        "answer": "F",
        "candidates": ["one", "two", "three", "four", "five", "six"],
        "required_capabilities": "GDP",
        "difficulty_bucket": "medium",
    }
    (root / "full.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    adapter = get_benchmark("SpatialCLI-Bench")
    case = adapter.load_cases(tmp_path)[0]
    assert len(case.images) == 1
    assert adapter.score(case, '{"answer":"F"}')["score"] == 100.0


def test_benchmark_tiers_contain_only_retained_benchmarks():
    assert STABLE_GAIN_BENCHMARKS[:2] == ("SpatialCLI-Bench", "DA-2K")
    assert OBSERVATION_BENCHMARKS == ()


def test_spatialcli_bench_full_export_count():
    assert len(get_benchmark("SpatialCLI-Bench").load_cases(Path("data/eval"))) == 516


@pytest.mark.parametrize("name", ["BOPASK-Grasp", "BOPASK-Pose"])
def test_registry_rejects_removed_bopask_tasks(name):
    with pytest.raises(ValueError, match="Unknown benchmark"):
        get_benchmark(name)


def test_exported_multi_image_jsonl_and_mcq_score(tmp_path):
    row = {
        "prompt": [
            {"type": "text", "value": "View one"},
            {"type": "image", "value": "/tmp/one.jpg"},
            {"type": "text", "value": "View two"},
            {"type": "image", "value": "/tmp/two.jpg"},
            {"type": "text", "value": "Which? A: left B: right"},
        ],
        "answer": "B",
        "A": "left",
        "B": "right",
    }
    (tmp_path / "MindCube.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    adapter = get_benchmark("MindCube")
    case = adapter.load_cases(tmp_path)[0]
    assert case.images == ["/tmp/one.jpg", "/tmp/two.jpg"]
    assert [part["type"] for part in case.prompt] == ["text", "image", "text", "image", "text"]
    assert adapter.score(case, "The answer is B.")["score"] == 100.0


def test_multimodal_message_and_tool_image_selection():
    prompt = [
        {"type": "text", "value": "first"},
        {"type": "image", "value": "/tmp/a.jpg"},
        {"type": "image", "value": "/tmp/b.jpg"},
        {"type": "text", "value": "question"},
    ]
    message = user_prompt_message(prompt)
    assert [part["type"] for part in message["content"]] == ["text", "image_url", "image_url", "text"]
    assert select_tool_image(["a", "b"], 2) == ("b", 2)
    assert select_tool_image(["a", "b"], 99) == ("b", 2)
    assert select_tool_images(["a", "b"], None) == (["a", "b"], [1, 2])
    assert select_tool_images(["a", "b", "c"], [3, 1, 3]) == (["c", "a"], [3, 1])


def test_mcq_parser_uses_final_answer_tail():
    assert parse_mcq_answer("Reasoning mentions A. Final answer: C", {"A": "x", "B": "y", "C": "z"}) == "C"


def test_mcq_summary_uses_nested_official_question_type():
    adapter = OfflineMCQAdapter()
    case = BenchmarkCase(
        index=0,
        image="x",
        question="q",
        raw={"A": "left", "B": "right", "answer": "A", "source_metadata": {"question_type": "Camera Object Orientation"}},
    )
    score = adapter.score(case, "A")
    assert score["group"] == "Camera Object Orientation"
    metrics = adapter.summarize([{"score": score}])
    assert metrics["subset_accuracy"] == {"Camera Object Orientation": 100.0}


def test_ordered_queue_keeps_benchmark_order():
    assert ordered_queue([["a0", "a1"], ["b0"], [], ["c0", "c1"]]) == [
        "a0",
        "a1",
        "b0",
        "c0",
        "c1",
    ]
