#!/usr/bin/env python3
"""Prospective count-only scoring. This module has no inference or network code.

Reference extraction is deliberately syntactic: exactly one explicit nonnegative
integer/cardinal expression must occur in a reference. It never infers counts
from singular/plural nouns, "none", "a", object IDs, or visual interpretation.
The caller must keep reference text outside inference and open it only after the
planned inference records are terminal. Old experiment scores are not modified.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

SCORING_VERSION = "explicit_nonnegative_cardinal_any_reference_v2"
SCORING_POLICY = (
    "Main score: a valid numeric-only answer matches any explicitly parsed public "
    "reference count. All frozen questions stay in the denominator, including "
    "UNKNOWN, invalid output, request failure and unscorable reference sets. "
    "Different parsed counts are retained and flagged, never resolved by vote. "
    "Report consistent-among-parseable references, conflicting references and "
    "unscorable sets separately; partial parsing is flagged independently."
)

_SMALL_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_SMALL = {word: number for number, word in enumerate(_SMALL_WORDS)}
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(),
                 range(20, 100, 10)))
# Unsupported scales are tokenized so "one thousand" cannot be misread as 1.
_NUMBER_WORDS = set(_SMALL) | set(_TENS) | {"hundred", "thousand", "million", "billion"}
_CARDINAL = re.compile(
    r"(?<![\w])(?:[0-9]+|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")(?![\w])"
)
_ORDINAL = re.compile(
    r"\b(?:[0-9]+(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|"
    r"eighth|ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|"
    r"seventeenth|eighteenth|nineteenth|twentieth|thirtieth|fortieth|fiftieth|"
    r"sixtieth|seventieth|eightieth|ninetieth|hundredth)\b"
)
_NONEXACT = re.compile(
    r"\b(?:minus|negative|plus|approximately|approx|about|roughly|nearly|"
    r"almost|half|halves|quarter|quarters|thirds|fourths|fifths|sixths|sevenths|"
    r"eighths|ninths|tenths)\b|\b(?:at least|at most|more than|less than|"
    r"fewer than|up to|no more than|no fewer than|between)\b"
)


def _under_hundred(words: list[str]) -> int | None:
    if len(words) == 1:
        return _SMALL.get(words[0], _TENS.get(words[0]))
    if len(words) == 2 and words[0] in _TENS and words[1] in _SMALL:
        unit = _SMALL[words[1]]
        if 1 <= unit <= 9:
            return _TENS[words[0]] + unit
    return None


def _word_count(words: list[str]) -> int | None:
    """Fixed grammar: 0..99, or one..nine hundred [and] one..ninety-nine."""
    direct = _under_hundred(words)
    if direct is not None:
        return direct
    if len(words) < 2 or words[1] != "hundred" or not 1 <= _SMALL.get(words[0], -1) <= 9:
        return None
    hundreds = _SMALL[words[0]] * 100
    rest = words[2:]
    if not rest:
        return hundreds
    if rest[0] == "and":
        rest = rest[1:]
    remainder = _under_hundred(rest)
    return hundreds + remainder if remainder is not None and 1 <= remainder <= 99 else None


def parse_reference_count(text: Any) -> dict[str, Any]:
    """Return one count or an explicit failure reason; do not guess semantics.

    Accepted numeric literals are ASCII digits with no sign, decimal, fraction,
    thousands separator, percent or attached unit/identifier. English compounds
    may use spaces or hyphens (twenty-one), and a hundred may contain "and".
    Unsupported number syntax rejects the whole reference, never a substring.
    """
    if not isinstance(text, str):
        return {"count": None, "status": "unparseable", "reason": "reference_not_text"}
    value = text.strip().casefold()
    matches = list(_CARDINAL.finditer(value))
    if not matches:
        return {"count": None, "status": "unparseable", "reason": "no_explicit_cardinal"}
    # Block syntaxes that would otherwise leave a misleading integer substring.
    if re.search(r"[+\-−]\s*[0-9]|[0-9]\s*[.,/]\s*[0-9]|[0-9]\s*%", value):
        return {"count": None, "status": "unparseable", "reason": "signed_fractional_or_formatted_number"}
    around_number = re.search(r"\baround\s+(?:[0-9]|" + "|".join(_NUMBER_WORDS) + r")\b", value)
    if re.search(r"[≤≥<>≈¼½¾⅐-⅞]", value) or _NONEXACT.search(value) or around_number:
        return {"count": None, "status": "unparseable", "reason": "nonexact_or_fractional_expression"}
    if _ORDINAL.search(value):
        return {"count": None, "status": "unparseable", "reason": "ordinal_or_additional_quantity"}
    # Numeric IDs/dimensions are not accepted as stand-alone quantities. This
    # check is intentionally conservative and does not interpret the question.
    if re.search(r"\b(?:id|number|no\.)\s*#?\s*[0-9]", value):
        return {"count": None, "status": "unparseable", "reason": "identifier_expression"}
    groups: list[list[re.Match[str]]] = []
    for match in matches:
        if groups:
            gap = value[groups[-1][-1].end():match.start()]
            if re.fullmatch(r"(?:\s+|[-\s]*and[-\s]*|[-\s]+)", gap):
                groups[-1].append(match)
                continue
        groups.append([match])
    if len(groups) != 1:
        return {"count": None, "status": "unparseable", "reason": "multiple_cardinal_expressions"}
    group = groups[0]
    start, end = group[0].start(), group[-1].end()
    # E.g. "one-piece", "2-seat" and "2 / x" are not count-only syntax.
    if re.search(r"[+\-−–—/]\s*$", value[:start]) or re.match(r"\s*[-–—/]", value[end:]):
        return {"count": None, "status": "unparseable", "reason": "range_or_attached_unit"}
    if re.fullmatch(r"\s+and\s*[.!?]?", value[end:]):
        return {"count": None, "status": "unparseable", "reason": "incomplete_cardinal_expression"}
    expression = value[start:end]
    if re.fullmatch(r"[0-9]+", expression):
        try:
            count = int(expression)
        except ValueError:
            return {"count": None, "status": "unparseable", "reason": "integer_literal_too_long"}
    else:
        count = _word_count(expression.replace("-", " ").split())
    if count is None:
        return {"count": None, "status": "unparseable", "reason": "unsupported_cardinal_grammar"}
    return {"count": count, "status": "parsed", "reason": "one_explicit_cardinal"}


def reference_counts(refs: Sequence[Any]) -> dict[str, Any]:
    """Keep every public reference, including parse failures and disagreements."""
    if isinstance(refs, (str, bytes)) or not isinstance(refs, Sequence):
        raise TypeError("refs must be a sequence of reference texts")
    records = [dict(index=index, text=text, **parse_reference_count(text))
               for index, text in enumerate(refs)]
    counts = sorted({item["count"] for item in records if item["count"] is not None})
    parsed = sum(item["count"] is not None for item in records)
    conflict = len(counts) > 1
    return {
        "scoring_version": SCORING_VERSION,
        "counts": counts,
        "conflict": conflict,
        "reference_stratum": "conflicting" if conflict else "consistent" if counts else "unscorable",
        "partial_parse": 0 < parsed < len(records),
        "no_explicit_count": not counts,
        "reference_count": len(records),
        "parsed_reference_count": parsed,
        "per_reference": records,
    }


def parse_answer(answer: Any, status: str = "ok") -> dict[str, Any]:
    """Enforce numeric-only model answers; request/output failures never match."""
    if status != "ok":
        category = "invalid_output" if status == "invalid_output" else "request_failure"
        return {"canonical_answer": None, "answer_status": category}
    if isinstance(answer, str):
        clean = answer.strip()
        if clean.casefold() == "unknown":
            return {"canonical_answer": None, "answer_status": "unknown"}
        if re.fullmatch(r"[0-9]+", clean):
            try:
                return {"canonical_answer": int(clean), "answer_status": "ok"}
            except ValueError:
                pass
    elif isinstance(answer, int) and not isinstance(answer, bool) and answer >= 0:
        return {"canonical_answer": answer, "answer_status": "ok"}
    return {"canonical_answer": None, "answer_status": "invalid_output"}


def score_count(answer: Any, refs: Sequence[Any], status: str = "ok") -> dict[str, Any]:
    """A per-question score with fixed denominator weight, never implicit fallback."""
    result = reference_counts(refs)
    result.update(parse_answer(answer, status))
    result["correct"] = bool(result["answer_status"] == "ok" and result["canonical_answer"] in result["counts"])
    result["denominator_weight"] = 1
    return result
