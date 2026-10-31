from __future__ import annotations

import re


INSTRUCTION_SPLIT_RE = re.compile(r"\nOutput the point coordinates|\nFor example:|\nOutput ", re.IGNORECASE)
PERSPECTIVE_PREFIX_RE = re.compile(
    r"^(?:from (?:a real-world|the image's) perspective,\s*)?(?:in the image,\s*)?",
    re.IGNORECASE,
)
THERE_IS_PRONOUN_RE = re.compile(
    r"^(?:from (?:a real-world|the image's) perspective,\s*)?"
    r"(?:in the image,\s*)?there is\s+(.+?)\.\s*please\s+(?:point to|locate)\s+it\b",
    re.IGNORECASE,
)
CONTEXT_THEN_TARGET_RE = re.compile(
    r"^(?:in the image,\s*)?there is\s+.+?\.\s*"
    r"(?:from (?:a real-world|the image's) perspective,\s*)?"
    r"(locate|pinpoint|find|point to|identify)\s+(.+)$",
    re.IGNORECASE,
)
CONTEXT_THEN_OBJECT_RE = re.compile(
    r"^(?:in the image,\s*)?there is\s+.+?\.\s*"
    r"(?:pinpoint|locate|select)\s+(?:a\s+)?point\s+(?:to|on)\s+(.+)$",
    re.IGNORECASE,
)
CONSTRAINT_TARGET_RE = re.compile(
    r"^(?:please\s+)?(?:point to|find|pinpoint|locate|select|indicate|give me the position of)\s+"
    r"(.+?following two spatial constraints:\s*.+)$",
    re.IGNORECASE,
)


def clean_grounding_question(text: str) -> str:
    text = text.replace("<image>", " ").strip()
    text = INSTRUCTION_SPLIT_RE.split(text, maxsplit=1)[0]
    question = " ".join(line.strip() for line in text.splitlines() if line.strip())
    question = re.sub(r"\s+", " ", question).strip()
    question = re.sub(
        r"\s*(?:please\s+)?(?:provide|output)\s+(?:its|the)?\s*2d coordinates\.?",
        "",
        question,
        flags=re.IGNORECASE,
    )
    question = re.sub(r"\s*and\s+provide\s+(?:its|the)?\s*2d coordinates\.?", "", question, flags=re.IGNORECASE)
    return question.strip()


def clean_grounding_target(text: str) -> str:
    target = re.sub(r"\s+", " ", text).strip().strip("\"'")
    target = target.rstrip(" .?")
    target = PERSPECTIVE_PREFIX_RE.sub("", target).strip()
    target = re.sub(r"^(?:please\s+)?(?:locate|find|pinpoint|point to|identify)\s+", "", target, flags=re.IGNORECASE).strip()
    target = re.sub(r"^(?:a\s+)?point\s+(?:on|to)\s+", "", target, flags=re.IGNORECASE).strip()
    target = re.sub(
        r"^(?:(?:a\s+few|some|several|any)\s+)?(?:points?|spots?|locations?)\s+(?:within|in|on|at)\s+(?:the\s+)?",
        "",
        target,
        flags=re.IGNORECASE,
    ).strip()
    target = re.sub(r"^(?:all|any)\s+", "", target, flags=re.IGNORECASE).strip()
    target = re.sub(r"\s+in the image$", "", target, flags=re.IGNORECASE).strip()
    return target.rstrip(" .?")


def extract_grounding_target(text: str) -> str:
    question = clean_grounding_question(text)
    if question.lower().startswith("point to:"):
        return clean_grounding_target(question.split(":", 1)[1])

    match = CONSTRAINT_TARGET_RE.match(question)
    if match:
        return clean_grounding_target(match.group(1))

    match = CONTEXT_THEN_TARGET_RE.match(question)
    if match and re.search(r"\b(vacant|empty|free|blank|unoccupied|space|region|area|spot|spots|locations?)\b", match.group(2), re.IGNORECASE):
        return clean_grounding_target(match.group(2))

    match = CONTEXT_THEN_OBJECT_RE.match(question)
    if match:
        return clean_grounding_target(match.group(1))

    match = THERE_IS_PRONOUN_RE.match(question)
    if match:
        return clean_grounding_target(match.group(1))

    normalized = PERSPECTIVE_PREFIX_RE.sub("", question).strip()
    patterns = [
        r"^Locate a single instance that matches the following description:\s*(.+?)(?:\.|\?|$)",
        r"^Locate all the instances that match(?:es)? the following description:\s*(.+?)(?:\.|\?|$)",
        r"^Please locate the text referred as\s*(.+?)(?:\.|\?|$)",
        r"^Locate the region that matches the following description:\s*(.+?)(?:\.|\?|$)",
        r"^Point to all occurrences of (.+?) in the image(?:\.|\?|$)",
        r"^What is the 2D location of (.+?)(?:\.|\?|$)",
        r"^What is the location of (.+?)(?:\.|\?|$)",
        r"^Where is (.+?) located(?:\.|\?|$)",
        r"^Where can I find (.+?)(?:\.|\?|$)",
        r"^Can you point to (.+?)(?:\.|\?|$)",
        r"^Can you find (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Find (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Give me the position of (.+?)(?:\.|\?|$)",
        r"^Cho(?:o|)se the point of (.+?)(?:\.|\?|$)",
        r"^Select (?:a\s+)?point on (.+?)(?:\.|\?|$)",
        r"^Select (?:a\s+few|some|several) points? (?:in|within|on) (.+?)(?:\.|\?|$)",
        r"^Indicate (?:a\s+few|some|several) points? (?:in|within|on) (.+?)(?:\.|\?|$)",
        r"^Locate a point on the (.+?)(?:\.|\?|$)",
        r"^Locate (?:a\s+few|some|several) (?:points?|spots?|locations?) (?:in|within|on) (.+?)(?:\.|\?|$)",
        r"^Locate (?:all\s+)?(?:the\s+)?(.+?) in the image(?:\.|\?|$)",
        r"^Locate (?:all\s+)?(?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Detect a few locations within the (.+?)(?:\.|\?|$)",
        r"^Identify a spot on the (.+?)(?:\.|\?|$)",
        r"^Identify (.+?)(?:\.|\?|$)",
        r"^Please identify (.+?)(?:\.|\?|$)",
        r"^Please point out (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Point out (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Please point to (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Point to (?:the\s+)?(.+?)(?:\.|\?|$)",
        r"^Pinpoint (?:a few locations in|some places in|the)?\s*(.+?)(?:\.|\?|$)",
    ]
    for pattern in patterns:
        match = re.match(pattern, normalized, flags=re.IGNORECASE)
        if match:
            return clean_grounding_target(match.group(1))
    return clean_grounding_target(normalized)


def normalize_grounding_prompt(text: str, prompt_type: str = "point") -> str:
    target = extract_grounding_target(text)
    if prompt_type == "point":
        return f"Point to: {target}."
    if prompt_type in ("box", "box-single"):
        return f"Locate a single instance that matches the following description: {target}."
    if prompt_type == "box-multi":
        return f"Locate all the instances that match the following description: {target}."
    if prompt_type in ("box_v2", "gui-region"):
        return f"Locate the region that matches the following description: {target}."
    if prompt_type == "text":
        return f"Please locate the text referred as {target}."
    if prompt_type == "raw":
        return clean_grounding_question(text)
    raise ValueError(f"Unsupported prompt_type={prompt_type!r}")
