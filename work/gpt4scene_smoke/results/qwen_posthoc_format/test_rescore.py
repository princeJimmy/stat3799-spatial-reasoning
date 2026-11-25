"""Offline examples for the paired official and revision-three scoring paths."""

import pytest

from rescore import score_answer


@pytest.mark.parametrize(
    "answer, target, official, extended",
    [
        ("12", 12, 12, 12),
        ("Twenty-one.", 21, None, 21),
        ("2\tmeters", 2, None, 2),
        ("  2 meters", 2, None, 2),
        ("2 to 3", 2, 2, None),
        ("2-3", 2, None, None),
        ("two point five", 2.5, None, None),
        ("I cannot determine the distance.", 2, None, None),
    ],
)
def test_numeric_tokens_and_ranges(answer, target, official, extended):
    scores, parsed = score_answer(answer, "object_abs_distance", target)
    assert parsed == {"original": official, "numeric": extended}
    assert scores == {"original": float(official == target), "numeric": float(extended == target)}


def test_explicit_refusal_overrides_a_parsable_answer():
    scores, parsed = score_answer("Three", "object_counting", 3, refused=True)
    assert parsed == {"original": None, "numeric": None}
    assert scores == {"original": 0, "numeric": 0}


def test_recognized_number_word_can_earn_partial_mra_credit():
    scores, parsed = score_answer("fifteen", "object_size_estimation", 20)
    assert parsed == {"original": None, "numeric": 15}
    assert scores == {"original": 0, "numeric": pytest.approx(0.6)}


@pytest.mark.parametrize(
    "content, expected_parse, expected_score",
    [
        ("b. Turn right.", "B", 1),
        ("c. Turn left.", "C", 0),
        ("B. Starting at the sink, the first", "B", 1),
        ("Starting at the sink, the first", None, 0),
    ],
)
def test_choice_scoring_uses_the_returned_content_even_if_incomplete(
    content, expected_parse, expected_score
):
    scores, parsed = score_answer(content, "route_planning", "B")
    assert parsed == {"original": expected_parse, "numeric": expected_parse}
    assert scores == {"original": expected_score, "numeric": expected_score}
