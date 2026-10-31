import re
import string


LETTERS = "ABCDEFGHIJ"
FORMAT_SCORES = {
    "json_object": 1.0,
    "answer_field": 0.9,
    "answer_colon": 0.8,
    "single_letter": 0.5,
}

JSON_OBJECT_RE = re.compile(
    rf'^\{{"answer": "([{LETTERS}])"\}}$',
    re.IGNORECASE,
)
ANSWER_FIELD_RE = re.compile(
    rf'^"answer": "([{LETTERS}])"$',
    re.IGNORECASE,
)
MALFORMED_ANSWER_RE = re.compile(
    rf"(?mi)^\s*\{{?[\"']?answer[\"']?: [\"']?([{LETTERS}])[\"']?\}}?\s*$",
    re.IGNORECASE,
)
ANSWER_KEY_RE = re.compile(r"\banswer\b", re.IGNORECASE)
SINGLE_LETTER_RE = re.compile(
    rf"^\s*[*_`>（）\[\]【】\(\)]*\s*([{LETTERS}])\s*[*_`（）\[\]【】\(\)]*\s*$",
    re.IGNORECASE,
)
OPTION_PREFIX_RE = re.compile(
    rf"^\s*[*_`>（）\[\]【】\(\)]*\s*([{LETTERS}])\s*[\.\)、:：]\s+",
    re.IGNORECASE,
)


def _final_answer_region(solution_str):
    """Ignore chain-of-thought before the final </think> tag when present."""
    if not isinstance(solution_str, str):
        return solution_str
    if "</think>" in solution_str:
        return solution_str.rsplit("</think>", 1)[-1]
    return solution_str


def _normalize_choice(value):
    if value is None:
        return None
    value = str(value).strip()
    if len(value) == 1 and value.isalpha():
        return value.upper()
    return None


def extract_answer(solution_str):
    """Extract the final MCQ choice and the matched answer format."""
    if not isinstance(solution_str, str):
        return None, None

    solution_str = _final_answer_region(solution_str)
    stripped = solution_str.strip()
    for format_name, pattern in (
        ("json_object", JSON_OBJECT_RE),
        ("answer_field", ANSWER_FIELD_RE),
    ):
        matches = pattern.findall(stripped)
        if matches:
            return matches[-1].upper(), format_name

    matches = MALFORMED_ANSWER_RE.findall(solution_str)
    if matches:
        return matches[-1].upper(), "answer_colon"

    if ANSWER_KEY_RE.search(solution_str):
        return None, None

    stripped_punctuation = string.punctuation + "，。！？；：、（）【】“”‘’"
    tokens = [token.strip(stripped_punctuation) for token in solution_str.split()]
    tokens = [token for token in tokens if token]
    if tokens and len(tokens[-1]) == 1 and tokens[-1].upper() in LETTERS:
        return tokens[-1].upper(), "single_letter"

    tail_lines = [line for line in solution_str.splitlines()[-6:] if line.strip()]
    for line in reversed(tail_lines):
        match = SINGLE_LETTER_RE.fullmatch(line)
        if match:
            return match.group(1).upper(), "single_letter"
        match = OPTION_PREFIX_RE.match(line)
        if match:
            return match.group(1).upper(), "single_letter"

    return None, None


def compute_score(solution_str, ground_truth, format_score=0.0, score=1.0, **kwargs):
    if isinstance(ground_truth, dict):
        gt_target = ground_truth.get("target")
    else:
        gt_target = ground_truth

    answer, answer_format = extract_answer(solution_str)
    gt_answer = _normalize_choice(gt_target)
    acc = float(answer is not None and gt_answer is not None and answer == gt_answer)
    graded_score = FORMAT_SCORES.get(answer_format, format_score) if acc else format_score
    if score != 1.0:
        graded_score *= score

    return {
        "score": graded_score,
        "acc": acc,
        "pred": answer or "",
        "answer_format": answer_format or "none",
        "format_score": FORMAT_SCORES.get(answer_format, 0.0),
    }
