import math

import pytest

from verl.utils.reward_score import default_compute_score
from verl.utils.reward_score.bopask import chamfer_score, parse_points, to_unit_coordinates


@pytest.mark.parametrize("data_source", ["BOPASK-Trajectory", "BOPASK-Object-Rearrangement"])
def test_registered_data_sources(data_source):
    result = default_compute_score(data_source, "path: [[100, 200], [300, 400]]", "[[100, 200], [300, 400]]")
    assert result["score"] == 1.0
    assert result == {
        "score": 1.0,
        "acc": 1.0,
        "pred": "[[100.0, 200.0], [300.0, 400.0]]",
        "answer_format": "points",
        "format_score": 1.0,
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('<points x1="10" y1="20" x2="30.5" y2="40">', [[10.0, 20.0], [30.5, 40.0]]),
        ("path: [[10, 20], [-30.5, +40]]", [[10.0, 20.0], [-30.5, 40.0]]),
        ('{"object_markers": [[10, 20, 1], [30, 40, 2]]}', [[10.0, 20.0], [30.0, 40.0]]),
    ],
)
def test_parse_points_matches_benchmark_formats(text, expected):
    assert parse_points(text) == expected


def test_only_final_answer_after_thinking_is_scored():
    solution = "<think>wrong [[900, 900]]</THINK>\npath: [[100, 200]]"
    assert parse_points(solution) == [[100.0, 200.0]]


def test_symmetric_chamfer_matches_canonical_formula():
    prediction = to_unit_coordinates([[100.0, 100.0], [250.0, 100.0]])
    target = to_unit_coordinates([[100.0, 100.0]])
    # pred->target mean = .075, target->pred mean = 0, symmetric distance = .0375.
    assert chamfer_score(prediction, target) == pytest.approx(0.75)


def test_score_reaches_zero_at_threshold():
    result = default_compute_score("BOPASK-Trajectory", "[[250, 100]]", "[[100, 100]]")
    assert math.isclose(result["score"], 0.0, abs_tol=1e-12)


@pytest.mark.parametrize(
    "solution",
    [
        "",
        "no coordinates",
        "<think>[[100, 100]]</think>none",
        '[["BOSCH", 100]]',
        '{"points": [["BOSCH", 100]]}',
        "[[NaN, 100]]",
    ],
)
def test_malformed_or_empty_prediction_scores_zero(solution):
    result = default_compute_score("BOPASK-Object-Rearrangement", solution, "[[100, 100]]")
    assert result["score"] == 0.0
    assert result["format_score"] == 0.0


def test_one_invalid_json_point_invalidates_the_entire_prediction():
    solution = '[["BOSCH", "100"], ["200", "300"], [null, 400]]'
    result = default_compute_score("BOPASK-Trajectory", solution, "[[200, 300]]")
    assert parse_points(solution) == []
    assert result["score"] == 0.0
    assert result["acc"] == 0.0
    assert result["format_score"] == 0.0


def test_oversized_json_integer_scores_zero_instead_of_crashing():
    solution = "[[" + "9" * 5000 + ", 100]]"
    result = default_compute_score("BOPASK-Trajectory", solution, "[[100, 100]]")
    assert parse_points(solution) == []
    assert result["score"] == 0.0
    assert result["acc"] == 0.0
    assert result["format_score"] == 0.0
