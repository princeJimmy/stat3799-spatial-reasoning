"""Reward function for VLN 4-action prediction tasks.

Task: given a navigation prompt with options
    D. Stop / A. Move forward 25 cm / B. Turn left 30 degrees / C. Turn right 30 degrees
the model must predict the next 4 actions as a comma-separated list, e.g.
    "A. Move forward 25 cm, B. Turn left 30 degrees, C. Turn right 30 degrees, D. Stop"

Format scoring (format_score) -- requires EXACTLY 4 actions parsed:
    4 actions, all with complete option text   -> 1.0  (answer_format = "option_text")
    4 actions, but text incomplete (letter+.)  -> 0.5  (answer_format = "lenient_letter")
    any other count (3, 5, 0, ...)             -> 0.0  (answer_format = "none")

Reward scoring (score, the RL reward):
    score = format_score * (prefix_len / 4)
    where prefix_len = length of the longest matching prefix of the 4 actions.
    Once a mismatch is hit, counting stops -- in navigation a wrong action diverges
    the trajectory and subsequent "correct" actions are meaningless.

    => when the action count is not exactly 4, format_score = 0 => score = 0.

acc = 1.0 only when exactly 4 actions are predicted and all 4 match.

Examples (ground truth = ABCD):
    pred "A. Move forward 25 cm, B. Turn left 30 degrees, C. Turn right 30 degrees, D. Stop"
        -> 4 actions, complete text, prefix 4 -> score 1.00, acc 1, fmt 1.0
    pred "A. Move forward 25 cm, B. Turn left 30 degrees, B. Turn left 30 degrees, B. Turn left 30 degrees"
        -> 4 actions, complete text, prefix 2 -> score 0.50, acc 0, fmt 1.0
    pred "A, B, C, D"  (letters only, no option text)
        -> 4 actions, incomplete text, prefix 4 -> score 0.50, acc 1, fmt 0.5
    pred "A. Move forward 25 cm, B. Turn left 30 degrees, C. Turn right 30 degrees, D. Stop, A. Move forward 25 cm"
        -> 5 actions -> fmt 0.0 -> score 0.00, acc 0
    pred "A. Move forward 25 cm, B. Turn left 30 degrees, C. Turn right 30 degrees"
        -> 3 actions -> fmt 0.0 -> score 0.00, acc 0

Return dict mirrors mcq_answer.compute_score:
    score, acc, pred, answer_format, format_score.
"""

import re

OPTION_TEXT_RE = re.compile(
    r"([A-D])\s*\.\s*(?:Stop|Move\s+forward|Turn\s+left|Turn\s+right)",
    re.IGNORECASE,
)
LENIENT_LETTER_RE = re.compile(r"\b([A-D])\s*\.")
ACTION_COUNT = 4

FORMAT_SCORES = {
    "option_text": 1.0,      # 4 actions, all with complete option text
    "lenient_letter": 0.5,   # 4 actions, but at least one lacks option text
    "none": 0.0,             # action count != 4 (or unparseable)
}

THINK_CLOSE = chr(60) + "/" + "think" + chr(62)  # XML-style think close tag


def _final_answer_region(solution_str):
    """Use the text after the last XML-style think close tag if the model emits one."""
    if not isinstance(solution_str, str):
        return ""
    if THINK_CLOSE in solution_str:
        return solution_str.rsplit(THINK_CLOSE, 1)[-1]
    return solution_str


def parse_actions(solution_str):
    """Parse action letters (A-D) from the model response.

    Returns (letters, format):
        letters: list of uppercase letters from the lenient match (letter + dot).
        format:  "option_text" | "lenient_letter" | "none"
            - "option_text"    : exactly 4 actions, all with complete option text
            - "lenient_letter" : exactly 4 actions, but not all have option text
            - "none"           : action count != 4 (or nothing parseable)
    """
    region = _final_answer_region(solution_str)
    if not region:
        return [], "none"

    strict_matches = OPTION_TEXT_RE.findall(region)
    lenient_matches = LENIENT_LETTER_RE.findall(region)

    letters = [m.upper() for m in lenient_matches]

    if len(letters) != ACTION_COUNT:
        return letters, "none"

    # exactly 4 actions parsed -- decide format by how many carry option text
    if len(strict_matches) >= ACTION_COUNT:
        return letters, "option_text"
    return letters, "lenient_letter"


def _normalize_ground_truth(ground_truth):
    """Ground truth may be a 4-letter string like 'CACA', a list of letters,
    or a dict with an 'answer' key. Returns a list of 4 uppercase letters."""
    if isinstance(ground_truth, dict):
        gt = ground_truth.get("answer") or ground_truth.get("ground_truth") or ""
    else:
        gt = ground_truth

    if isinstance(gt, str):
        letters = [c for c in gt if c in "ABCDabcd"]
    elif isinstance(gt, (list, tuple)):
        letters = [str(c).strip() for c in gt if str(c).strip()]
    else:
        letters = []

    return [c.upper() for c in letters]


def compute_score(solution_str, ground_truth, **kwargs):
    """Prefix-match reward for VLN 4-action prediction.

    Args:
        solution_str: model response string.
        ground_truth: 4-letter string (e.g. "ABCD"), list of letters, or dict
            with an "answer" key.

    Returns:
        dict with the same keys as mcq_answer.compute_score:
            score: float in [0, 1], = format_score * (prefix_len / 4). The RL reward.
            acc:   float in {0., 1.}, 1. only if exactly 4 actions and all 4 match.
            pred:  str, the parsed predicted letters concatenated (may be "" or
                   longer/shorter than 4 when format is "none").
            answer_format: "option_text" | "lenient_letter" | "none".
            format_score: float, 1.0 / 0.5 / 0.0 per the format rules.
    """
    gt_letters = _normalize_ground_truth(ground_truth)
    if len(gt_letters) != ACTION_COUNT:
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "",
            "answer_format": "none",
            "format_score": 0.0,
        }

    pred_letters, answer_format = parse_actions(solution_str)
    format_score = FORMAT_SCORES.get(answer_format, 0.0)

    # prefix match only makes sense when exactly 4 actions were predicted
    if answer_format == "none":
        return {
            "score": 0.0,
            "acc": 0.0,
            "pred": "".join(pred_letters),
            "answer_format": answer_format,
            "format_score": 0.0,
        }

    prefix_len = 0
    for i in range(ACTION_COUNT):
        if pred_letters[i] == gt_letters[i]:
            prefix_len += 1
        else:
            break

    score = format_score * (prefix_len / ACTION_COUNT)
    acc = 1.0 if prefix_len == ACTION_COUNT else 0.0

    return {
        "score": float(score),
        "acc": float(acc),
        "pred": "".join(pred_letters),
        "answer_format": answer_format,
        "format_score": float(format_score),
    }
