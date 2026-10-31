import json
from pathlib import Path

from agent_framework.core.output_layout import benchmark_location, output_layout, result_dir
from agent_framework.core.result_writer import write_summary
from agent_framework.utils.json_utils import read_jsonl


def test_task_subsets_live_below_their_benchmark_family():
    root = Path("outputs/direct/qwen8b")
    assert result_dir(
        root,
        "BOPASK-Trajectory",
        mode="agent",
        enable_thinking=True,
        tools=["query_pose"],
    ) == root / "BOPASK" / "subsets" / "Trajectory" / "agent-thinking-pose"
    assert result_dir(
        root,
        "MMSI-Bench-Motion-Cam",
        mode="direct",
        enable_thinking=False,
    ) == root / "MMSI-Bench" / "subsets" / "Motion-Cam" / "direct-non-thinking"


def test_layout_metadata_matches_the_output_directory_components():
    assert output_layout(
        "MMSI-Bench-Pos-Cam-Cam", mode="direct", enable_thinking=False
    ) == {
        "version": 1,
        "benchmark_family": "MMSI-Bench",
        "scope": "subset",
        "subset": "Pos-Cam-Cam",
        "setting": "direct-non-thinking",
    }


def test_full_run_materializes_each_score_group_for_viewing(tmp_path):
    prediction = tmp_path / "MindCube" / "full" / "direct-non-thinking" / "MindCube.jsonl"
    rows = [
        {"index": 0, "score": {"score": 1.0, "valid_prediction": True, "group": "among"}, "agent": {}},
        {"index": 1, "score": {"score": 0.0, "valid_prediction": True, "group": "rotation"}, "agent": {}},
        {"index": 2, "score": {"score": 1.0, "valid_prediction": True, "group": "among"}, "agent": {}},
    ]
    write_summary(
        prediction,
        rows,
        wall_s=3.0,
        extra={
            "dataset": "MindCube",
            "output_layout": output_layout("MindCube", mode="direct", enable_thinking=False),
        },
    )
    among = tmp_path / "MindCube" / "subsets" / "among" / "direct-non-thinking"
    assert [row["index"] for row in read_jsonl(among / "MindCube.jsonl")] == [0, 2]
    summary = json.loads((among / "summary.json").read_text())
    assert summary["output_layout"]["scope"] == "subset"
    assert summary["derived_from_full"] == str(prediction)
