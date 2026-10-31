"""Synthetic-only tests fixing count-scoring rules before new API inference."""
import unittest
from unittest.mock import patch

import count_scoring_v2 as scoring


class CountScoringV2Tests(unittest.TestCase):
    def test_digits_and_noun_phrases_are_compatible(self):
        for text, count in [("0", 0), ("2 bookshelves", 2), ("three black office chairs", 3),
                            ("There are 4 chairs.", 4), ("  TWO  ", 2), ("0002 chairs", 2),
                            ("4 chairs around the table", 4)]:
            with self.subTest(text=text):
                self.assertEqual(scoring.parse_reference_count(text)["count"], count)

    def test_word_grammar_is_explicit_and_defined(self):
        for text, count in [("nineteen chairs", 19), ("twenty-one chairs", 21),
                            ("ninety nine", 99), ("one hundred", 100),
                            ("one hundred and two", 102), ("nine hundred ninety-nine", 999)]:
            with self.subTest(text=text):
                self.assertEqual(scoring.parse_reference_count(text)["count"], count)

    def test_never_extracts_integer_substrings_from_unsupported_quantities(self):
        bad = ["-1", "−1", "−two", "+two", "+1", "minus one", "negative one", "1.5", "1/2", "one ½",
               "1 / 2", "one half", "two thirds", "1,000", "2%", "2-3", "2–3", "one-two",
               "one to two", "two or three", "two and three", "2 chairs and 3 tables",
               "one thousand", "a hundred", "twenty zero", "one hundred and zero",
               "one hundred and", "2-seat chair", "one-piece desk", "2D", "ID 2", "number 2",
               "two on each of 2 sides", "two chairs on the second floor", "2nd chair",
               "about two", "around 2", "around two", "at least 2", "no more than 2", "≤2", "2 / x"]
        for text in bad:
            with self.subTest(text=text):
                self.assertIsNone(scoring.parse_reference_count(text)["count"])

    def test_nouns_and_implicit_zero_or_one_are_never_guessed(self):
        for text in ["chairs", "a chair", "none", "no chairs", "both", "small"]:
            with self.subTest(text=text):
                self.assertIsNone(scoring.parse_reference_count(text)["count"])

    def test_conflicting_counts_are_retained_not_voted_or_resolved(self):
        result = scoring.reference_counts(["2", "two chairs", "4 chairs"])
        self.assertEqual(result["counts"], [2, 4])
        self.assertTrue(result["conflict"])
        self.assertEqual(result["reference_stratum"], "conflicting")
        self.assertTrue(scoring.score_count("2", ["2", "4"])["correct"])
        self.assertTrue(scoring.score_count("4", ["2", "4"])["correct"])
        self.assertFalse(scoring.score_count("3", ["2", "4"])["correct"])

    def test_partial_parse_and_unscorable_sets_are_explicit(self):
        partial = scoring.reference_counts(["two chairs", "chairs"])
        self.assertTrue(partial["partial_parse"])
        self.assertEqual(partial["reference_stratum"], "consistent")
        self.assertEqual(partial["parsed_reference_count"], 1)
        self.assertFalse(partial["no_explicit_count"])
        for refs in [[], ["chairs"], ["2 or 3"], [None]]:
            with self.subTest(refs=refs):
                result = scoring.score_count("2", refs)
                self.assertFalse(result["correct"])
                self.assertEqual(result["reference_stratum"], "unscorable")
                self.assertEqual(result["denominator_weight"], 1)
                self.assertTrue(result["no_explicit_count"])

    def test_numeric_model_output_only_canonicalized(self):
        for answer in ["2", " 2 ", "0002", 2]:
            with self.subTest(answer=answer):
                score = scoring.score_count(answer, ["two bookshelves"])
                self.assertTrue(score["correct"])
                self.assertEqual(score["canonical_answer"], 2)
        for answer in ["two", "2 bookshelves", "2.0", "-2", "2 or 3", True, 2.0, None, ""]:
            with self.subTest(answer=answer):
                score = scoring.score_count(answer, ["2"])
                self.assertFalse(score["correct"])
                self.assertEqual(score["answer_status"], "invalid_output")

    def test_unknown_and_failures_always_zero_and_stay_in_denominator(self):
        for answer, status, expected in [("UNKNOWN", "ok", "unknown"),
                                         ("unknown", "ok", "unknown"),
                                         ("2", "invalid_output", "invalid_output"),
                                         ("2", "http_error", "request_failure"),
                                         ("2", "blocked_initial", "request_failure")]:
            with self.subTest(answer=answer, status=status):
                result = scoring.score_count(answer, ["2"], status)
                self.assertFalse(result["correct"])
                self.assertEqual(result["answer_status"], expected)
                self.assertEqual(result["denominator_weight"], 1)

    def test_reference_api_does_not_treat_text_as_list_of_characters(self):
        for refs in ["2 chairs", None, {"answer": "2"}]:
            with self.subTest(refs=refs), self.assertRaises(TypeError):
                scoring.reference_counts(refs)

    def test_scoring_is_offline_and_does_not_mutate_references(self):
        refs = ["two chairs", "four chairs", "chairs"]
        with patch("socket.socket.connect", side_effect=AssertionError("No network allowed")):
            score = scoring.score_count("2", refs)
        self.assertTrue(score["correct"])
        self.assertEqual(refs, ["two chairs", "four chairs", "chairs"])


if __name__ == "__main__":
    unittest.main()
