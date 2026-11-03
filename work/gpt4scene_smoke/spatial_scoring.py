"""Scoring for short-phrase spatial answers (spatial40); offline, no network.

Two scores are reported for every answer, both fixed before inference:

* strict: the existing normalized exact match (run.score_answer).
* lenient (primary): token-set match after normalization. Lowercase/NFKC,
  punctuation removed, function words removed, simple singularization, a small
  synonym table. Correct when the prediction's token set equals a reference's,
  or one is a non-empty subset of the other, or the tokens joined without
  spaces are equal ("night stand" = "nightstand").

UNKNOWN, empty, invalid output and request failures are always wrong.
"""
import re
import unicodedata

import run

SCORING_VERSION = "spatial_phrase_lenient_tokenset_v1"
STOP = frozenset("a an the it its of to is are be on in at side located there that which this "
                 "one ones some by from with and or".split())
SYNONYMS = {"couch": "sofa", "tv": "television", "telly": "television", "trashcan": "trash",
            "garbage": "trash", "wastebasket": "trash", "rubbish": "trash"}


IRREGULAR = {"shelves": "shelf", "knives": "knife", "leaves": "leaf", "people": "person", "feet": "foot"}


def singular(word):
    if word in IRREGULAR:
        return IRREGULAR[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokens(text):
    if not isinstance(text, str):
        return []
    text = unicodedata.normalize("NFKC", text).casefold()
    words = re.findall(r"[a-z0-9]+", text)
    out = []
    for word in words:
        if word in STOP:
            continue
        word = SYNONYMS.get(word, word)
        out.append(singular(word))
    return out


def phrase_match(pred, ref):
    p, r = tokens(pred), tokens(ref)
    if not p or not r:
        return False
    ps, rs = set(p), set(r)
    return ps == rs or ps <= rs or rs <= ps or "".join(p) == "".join(r)


def is_unknown(answer):
    return isinstance(answer, str) and answer.strip().casefold() == "unknown"


def score(answer, refs, status="ok"):
    usable = status == "ok" and isinstance(answer, str) and answer.strip() and not is_unknown(answer)
    if not usable:
        state = "unknown" if status == "ok" and is_unknown(answer) else ("invalid_output" if status == "ok" else "request_failure")
        return {"lenient": False, "strict": False, "answer_status": state}
    strict = bool(run.score_answer(answer, refs)["normalized_em"])
    lenient = strict or any(phrase_match(answer, ref) for ref in refs)
    return {"lenient": lenient, "strict": strict, "answer_status": "ok"}


def same_answer(a, b):
    """Change detection between two model answers (not scoring)."""
    if is_unknown(a) or is_unknown(b):
        return is_unknown(a) and is_unknown(b)
    return tokens(a) == tokens(b) or set(tokens(a)) == set(tokens(b))
