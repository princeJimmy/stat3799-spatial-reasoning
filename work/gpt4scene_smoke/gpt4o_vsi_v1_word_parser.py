"""Revision 3 numeric parsing for GPT-4o on VSI-Bench."""
from contextlib import contextmanager
import re
from unittest.mock import patch

import gpt4o_vsi_v1_scoring as science


_FROZEN_PARSED = science.parsed
_SMALL = (
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = {word: index for index, word in enumerate(_SMALL)}
for tens, word in enumerate(_TENS, start=2):
    _WORDS[word] = 10 * tens
    for units in range(1, 10):
        _WORDS[f"{word}-{_SMALL[units]}"] = 10 * tens + units

# These patterns detect formats that must stop the pilot. They add no values
# to the accepted number-word table. A valid hyphenated cardinal is one atom.
_NUMBER = "(?:" + "|".join(sorted(_WORDS, key=len, reverse=True)) + "|" + science.parsers.NUM + ")"
_RANGE_SEPARATOR = r"(?:[-–—~～至]|to\b|through\b)"
_RANGE_TAIL = re.compile(r"^" + _RANGE_SEPARATOR + r"\s*" + _NUMBER + r"(?!\w)", re.I)
_RANGE_HEAD = re.compile(r"^(?:(?:between|from)\s+)?" + _NUMBER +
                         r"\s*(?:and\b|" + _RANGE_SEPARATOR + r")\s*" + _NUMBER +
                         r"(?!\w)", re.I)
_MULTI_TAIL = re.compile(r"^(?:(?:point|hundred|thousand|million|billion|trillion)\b|"
                         r"(?:and\s+)?(?:a\s+(?:half|quarter)\b|" + _NUMBER + r"(?!\w)))", re.I)


def _numeric(text, task):
    fields = (text or "").strip().split(maxsplit=1)
    if not fields:
        return None, "unparseable"
    head = fields[0].rstrip(".").lower()
    tail = fields[1].strip() if len(fields) == 2 else ""
    value = science.vsi.parsed_answer(head, task)
    if value is None:
        value = _WORDS.get(head)
    if value is None:
        raw = (text or "").strip()
        if science.parsers.RANGE.match(raw) or _RANGE_HEAD.match(raw):
            return None, "range"
        return None, "unparseable"
    if _RANGE_TAIL.match(tail):
        return None, "range"
    if _MULTI_TAIL.match(tail):
        return None, "multiword_number"
    return value, "ok"


def parsed(text, task, protocol, options=None):
    """Drop-in scoring parser. Both protocols keep their frozen MC behavior."""
    if protocol != "numeric" or science.vsi.is_mc(task):
        return _FROZEN_PARSED(text, task, protocol, options)
    return _numeric(text, task)[0]


def inspect_answer(response, task, options=None):
    """Classify a returned response for the pilot without touching labels."""
    if science.refusal(response):
        return dict(value=None, category="refusal")
    text = response.get("answer") or ""
    if science.vsi.is_mc(task):
        value = _FROZEN_PARSED(text, task, "numeric", options)
        return dict(value=value, category="ok" if value is not None else "unparseable")
    value, category = _numeric(text, task)
    return dict(value=value, category=category)


@contextmanager
def extended_parser():
    """Apply the primary parser when sealing cells; preserve the original mode."""
    with patch.object(science, "parsed", parsed):
        yield
