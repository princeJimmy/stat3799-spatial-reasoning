"""Offline paired rescoring of the original 570 B questions on both Qwen models."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent
sys.path.insert(0, str(RESULTS / "gpt4o_vsi_v1"))
import posthoc_format as previous
from posthoc_decomposition import decompose
from report import render

parser = previous.revision_3
science = parser.science
ARMS = {"R": "R_G32", "M": "M_N_32"}
MODES = ("original", "numeric")
SOURCES = {
    "vsi_v2/paired_scores.json": "d7ef933515fd9d0a4c417c3c48e1a5c26974c8b1e7af655b80dea42157272728",
    "vsi_v3/paired_scores.json": "a3dce53371502cc8c65e72011ff31a1bd4ea99799bdd46c63886185975c3e1a1",
    "vsi_v2/local_data/test_pruned.parquet": "b029b219535db754c49b967a1739eb878078796eae3bc8b1252ea9d55cd7f5cc",
    "gpt4o_vsi_v1/predictions_B.json": previous.INPUTS["predictions_B.json"],
    "gpt4o_vsi_v1/POSTHOC_FORMAT.json": "bdd6efb67091b8e63cb6cfbff5f778d9ead08d9ce831f1ce9913317a341450aa",
}


def read_json(name):
    content = (RESULTS / name).read_bytes()
    if hashlib.sha256(content).hexdigest() != SOURCES[name]:
        raise ValueError(f"Source digest differs: {name}")
    return json.loads(content)


def score_answer(answer, task, target, refused=False):
    values = {mode: None if refused else parser.parsed(answer, task, mode) for mode in MODES}
    scores = {mode: science.vsi.score(str(v) if v is not None else "", task, target)
              for mode, v in values.items()}
    return scores, values


def summarize_format(rows):
    counts = defaultdict(Counter)
    invalid, truncated = Counter(), Counter()
    english_ids = set()
    for row in rows:
        task, arm = row["question_type"], row["arm"]
        if all(row["parsed"][mode] is None for mode in MODES):
            invalid[arm] += 1
        if row["truncated"]:
            truncated[arm] += 1
        if task in previous.TASKS:
            label = previous.classify(row)
            counts[arm, task][label] += 1
            if label == "english":
                english_ids.add((row["qid"], arm))
    formats = []
    for task in previous.TASKS:
        for arm in ARMS:
            c = counts[arm, task]
            formats.append(dict(arm=arm, task=task, n=sum(c.values()), english=c["english"],
                                refusals=c["refusal"], other_unparseable=c["other_unparseable"]))
    return (dict(formats=formats, invalid={a: invalid[a] for a in ARMS},
                 truncated={a: truncated[a] for a in ARMS}), english_ids)


def rescore(suite, model, cohort, targets):
    saved = read_json(f"{suite}/paired_scores.json")
    rows = []
    paired = {mode: {} for mode in MODES}
    receipt_manifest = {}
    for arm, condition in ARMS.items():
        visited = set()
        for item in saved[condition]:
            qid, scene, task = item["qid"], item["scene_id"], item["question_type"]
            if qid in visited or cohort.get(qid) != (scene, task):
                raise ValueError(f"Unpaired or repeated question: {model} {condition} {qid}")
            visited.add(qid)
            cell = f"test_{condition}_{scene}_{qid}"
            raw = (RESULTS / suite / "runtime/responses" / (cell + ".json")).read_bytes()
            receipt_manifest[cell] = hashlib.sha256(raw).hexdigest()
            receipt = json.loads(raw)
            if (receipt["cell_id"] != cell or receipt["generation"]["model"] != model
                    or receipt["status"] != "ok" or receipt["answer"] != item["answer"]):
                raise ValueError(f"Receipt disagrees with paired answer: {cell}")
            refused = science.refusal(receipt)
            scores, values = score_answer(receipt["answer"], task, targets[qid], refused)
            if scores["original"] != item["score"]:
                raise ValueError(f"Original score differs for {cell}")
            identity = dict(qid=qid, scene_id=scene, question_type=task)
            rows.append(dict(**identity, answer=item["answer"], arm=arm, status="ok", refused=refused,
                             parsed=values, truncated=receipt["finish_reason"] == "length"))
            for mode in MODES:
                pair = paired[mode].setdefault(qid, {**identity, "scores": {}})
                pair["scores"][arm] = scores[mode]
        if visited != cohort.keys():
            raise ValueError(f"Incomplete question coverage: {model} {condition}")

    formatted, english_ids = summarize_format(rows)
    by_parser = {}
    for mode, pairs in paired.items():
        per_arm = {a: mean(r["scores"][a] for r in pairs.values()) for a in ARMS}
        by_parser[mode] = dict(per_question=list(pairs.values()), effect=dict(
            n=len(pairs), paired_ids=sorted(pairs), **per_arm, difference=per_arm["M"] - per_arm["R"]))
    formatted["decomposition"] = decompose(rows, by_parser, english_ids)
    manifest = "".join(f"{digest}  {cell}.json\n" for cell, digest in sorted(receipt_manifest.items()))
    formatted["receipt_manifest_sha256"] = hashlib.sha256(manifest.encode()).hexdigest()
    formatted["official_scores_reproduced"] = len(rows)
    return formatted


def analyze():
    rows = read_json("gpt4o_vsi_v1/predictions_B.json")["rows"]
    cohort = {r["qid"]: (r["scene_id"], r["question_type"]) for r in rows}
    cells = {(r["qid"], r["arm"]) for r in rows}
    if len(cohort) != 570 or len(rows) != 1140 or cells != {(qid, a) for qid in cohort for a in ARMS}:
        raise ValueError("Unexpected GPT-4o B cohort")
    if any(cohort[r["qid"]] != (r["scene_id"], r["question_type"]) for r in rows):
        raise ValueError("GPT-4o arms disagree on question identity")
    reference = "vsi_v2/local_data/test_pruned.parquet"
    targets = science.calibration_v1.scoped_targets(RESULTS / reference, SOURCES[reference], rows)
    prior = read_json("gpt4o_vsi_v1/POSTHOC_FORMAT.json")
    if prior["input_sha256"]["predictions_B.json"] != SOURCES["gpt4o_vsi_v1/predictions_B.json"]:
        raise ValueError("Unmatched GPT-4o score source")
    gpt, _ = summarize_format(rows)
    gpt["decomposition"] = prior["b_decomposition"]
    models = {"GPT-4o": gpt}
    for suite, model in (("vsi_v2", "qwen3-vl-plus"), ("vsi_v3", "qwen3.6-plus-2026-04-02")):
        models[model] = rescore(suite, model, cohort, targets)
    return dict(posthoc=True, paired_questions=len(cohort), source_sha256=SOURCES, models=models)


if __name__ == "__main__":
    result = analyze()
    files = {"POSTHOC_FORMAT.md": render(result).rstrip() + "\n",
             "POSTHOC_FORMAT.json": json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"}
    checksums = []
    for name, value in files.items():
        payload = value.encode("utf-8")
        (HERE / name).write_bytes(payload)
        checksums.append(f"{hashlib.sha256(payload).hexdigest()}  {name}")
    (HERE / "POSTHOC_FORMAT.sha256").write_text("\n".join(checksums) + "\n", encoding="utf-8")
