from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from agent_framework.benchmarks.bopask import (
    chamfer_score,
    normalize_answer,
    normalized_dtw_distance,
    normalize_question,
    normalize_value,
    parse_points,
    point_in_mask_observation,
    trajectory_observation_metrics,
    valid_normalized_points,
)


def test_bopask_parses_all_coordinate_formats() -> None:
    assert parse_points('<points x="12" y="34">point1</points>') == [[12.0, 34.0]]
    assert parse_points('<points x1="12" y1="34" x2="56" y2="78">path</points>') == [
        [12.0, 34.0],
        [56.0, 78.0],
    ]
    assert parse_points('{"bbox": [[1, 2], [3, 4]]}') == [[1.0, 2.0], [3.0, 4.0]]
    assert parse_points("start: [5, 6], end: [7, 8]") == [[5.0, 6.0], [7.0, 8.0]]


def test_bopask_spacetools_geometry_metrics() -> None:
    square = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    assert chamfer_score(square, square) == 1.0
    assert chamfer_score([[0.0, 0.0]], [[0.15, 0.0]]) == 0.0


def test_trajectory_observation_is_order_sensitive() -> None:
    target = [[0.0, 0.0], [0.5, 0.0], [1.0, 0.0]]
    reversed_path = list(reversed(target))
    assert chamfer_score(reversed_path, target) == 1.0
    assert normalized_dtw_distance(target, target) == 0.0
    assert normalized_dtw_distance(reversed_path, target) > 0.0
    metrics = trajectory_observation_metrics(reversed_path, target)
    assert metrics["endpoint_error"] == 1.0
    assert metrics["ordered_score"] < 1.0


def test_object_rearrangement_point_in_mask_matches_unordered_slots(tmp_path) -> None:
    masks = []
    for name, center_x in (("left", 20), ("right", 80)):
        path = tmp_path / f"{name}.png"
        image = Image.new("L", (100, 100), 0)
        ImageDraw.Draw(image).ellipse((center_x - 8, 42, center_x + 8, 58), fill=255)
        image.save(path)
        masks.append(str(path))
    target = [[202.0, 500.0], [807.0, 500.0]]
    exact = point_in_mask_observation(list(reversed(target)), target, masks)
    missing = point_in_mask_observation([target[0]], target, masks)
    assert exact["available"] is True
    assert exact["accuracy"] == 1.0
    assert missing["accuracy"] == 0.5


def test_versioned_object_rearrangement_masks_support_observation_metric() -> None:
    available = 0
    path = Path("data/eval/BOPASK/subsets/Object-Rearrangement.jsonl")
    for row in map(json.loads, path.open(encoding="utf-8")):
        target = parse_points(row["answer"])
        observation = point_in_mask_observation(target, target, row.get("masks") or [])
        if observation.get("available"):
            available += 1
            assert observation["accuracy"] == 1.0
    # Five Home records have incomplete masks and are explicitly excluded from
    # this auxiliary metric rather than silently counted as failures.
    assert available == 57


def test_bopask_conversion_uses_one_normalized_coordinate_space() -> None:
    assert normalize_value(1919, 1920) == 999
    assert normalize_answer('{"bbox": [[960, 540]]}', 1920, 1080) == '{"bbox": [[500, 500]]}'
    question = normalize_question(
        "What is the 2-D pixel path? The x and y coordinates of your output must obey the width and height "
        "of the image and thus x should be between (0,1920) and y should be between (0,1080)."
    )
    assert "pixel" not in question.lower()
    assert "normalized" not in question.lower()
    assert "0 to 999" not in question


def test_versioned_bopask_cases_are_all_normalized() -> None:
    total = 0
    case_ids = set()
    task_counts = {}
    for path in Path("data/eval/BOPASK/subsets").glob("*.jsonl"):
        count = 0
        for line in path.open(encoding="utf-8"):
            row = json.loads(line)
            total += 1
            count += 1
            assert row["case_id"] == f"{row['source']}:{row['source_index']}"
            assert row["case_id"] not in case_ids
            assert Path(row["source_file"]).is_file()
            case_ids.add(row["case_id"])
            if row["question_type"] not in {"trajectory", "object_rearrangement"}:
                continue
            question = row["prompt"][-1]["value"]
            points = parse_points(row["answer"])
            assert row["coordinate_space"] == "normalized_0_999"
            assert "pixel" not in question.lower()
            assert "normalized" not in question.lower()
            assert "0 to 999" not in question
            assert points and valid_normalized_points(points)
            if row["question_type"] == "trajectory":
                assert question.endswith("Output only: path: [[x1, y1], [x2, y2], ...].")
                assert row["answer"].startswith("path: [[")
                assert "<points" not in row["answer"]
            elif row["question_type"] == "object_rearrangement":
                assert "Output only: object markers: [[x1, y1], ...]." in question
                assert row["answer"].startswith("object markers: [[")
                assert "object_markers" not in row["answer"]
        task_counts[path.stem] = count
    assert total == 230
    assert task_counts == {
        "Object-Rearrangement": 62,
        "Trajectory": 168,
    }
