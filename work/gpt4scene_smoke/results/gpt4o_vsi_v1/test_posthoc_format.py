"""Synthetic format examples for the post-hoc description."""
import pytest

from posthoc_format import classify


def response(answer, *, refused=False, truncated=False, status="ok"):
    return {
        "answer": answer,
        "refused": refused,
        "truncated": truncated,
        "status": status,
        "question_type": "object_counting",
    }


@pytest.mark.parametrize("answer", [
    "Zero", "nineteen", "NINETY.", "twenty-one", "Ninety-Nine.",
    "\n\tTwO.\tchairs\n", "Two chairs.",
])
def test_accepted_english_first_words(answer):
    assert classify(response(answer)) == "english"


@pytest.mark.parametrize("answer", ["0", "2.5", "3.", "  2\tchairs"])
def test_numerals_are_separate_from_english_words(answer):
    assert classify(response(answer)) == "other_parsed"


@pytest.mark.parametrize("answer", [
    "", "  ", "unrecognizable", "twenty-one,", "five-six", "10-12",
    "Two to three", "two point five", "one hundred",
])
def test_invalid_formats_are_separate_from_english_words(answer):
    assert classify(response(answer)) == "other_unparseable"


def test_sealed_refusal_takes_precedence_over_an_english_answer():
    assert classify(response("Three", refused=True)) == "refusal"
    assert classify(response("I cannot determine this.", refused=True)) == "refusal"


def test_truncation_preserves_the_frozen_parsers_answer():
    assert classify(response("Five", truncated=True)) == "english"
    assert classify(response("5", truncated=True)) == "other_parsed"
    assert classify(response("", truncated=True)) == "other_unparseable"


def test_transport_failure_has_no_model_answer():
    assert classify(response("", status="transport_failure")) == "transport_failure"
