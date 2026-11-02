#!/usr/bin/env python3
"""Isolated offline analysis of preregistered analysis_v2 requests.

This module never loads credentials, imports a request runner, calls a model,
reads the original validation annotation, or changes historical results.
Official scorer code and resources are copied byte-for-byte to the new output
directory because the upstream PTB tokenizer creates temporary files beside its
JAR. Only the final response ``answer`` is scored; reasoning is not loaded into
analysis rows.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import types

import numpy as np
from scipy.stats import binomtest

# Historical local modules are read-only even when this file is invoked without
# python -B. Their imported bytecode must not be written into the old tree.
_previous_bytecode = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    import run as original_run
    from improve_v1_rules import classify
finally:
    sys.dont_write_bytecode = _previous_bytecode


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/analysis_v2"
STATS = OUT / "statistics"
BASE = ROOT / "results/baseline_v1"
FINALBASE = BASE / "resume_20261102_01/final"
IMPROVE = ROOT / "results/improve_v1"
UPSTREAM = ROOT.parent / "literature_code/GPT4Scene-and-VLN-R1/evaluate/utils"
SEED = 0
RESAMPLES = 1000
BINARY_METRICS = ("strict_em", "EM1", "EM1_refined", "EM1_corrected")
OFFICIAL_METRICS = ("EM1", "EM1_refined", "Bleu_1", "Bleu_2", "Bleu_3", "Bleu_4", "METEOR", "ROUGE_L", "CIDEr")
COMPARISONS = {
    "no_bev": {"stage": "test", "plan": "test_request_plan.json", "expected_n": 500},
    "frames16": {"stage": "test", "plan": "test_request_plan.json", "expected_n": 500},
    "thinking": {"stage": "dev", "plan": "thinking_request_plan.json", "expected_n": 200},
}
DEPENDENCY_FILES = (
    "bleu/bleu.py", "bleu/bleu_scorer.py", "cider/cider.py", "cider/cider_scorer.py",
    "meteor/meteor.py", "meteor/meteor-1.5.jar", "meteor/data/paraphrase-en.gz",
    "rouge/rouge.py", "tokenizer/ptbtokenizer.py", "tokenizer/stanford-corenlp-3.4.1.jar",
)
METRIC_NOTES = {
    "strict_em": "Unchanged symmetric run.score_answer normalization and exact match.",
    "EM1": "Unchanged official EM@1: official prediction cleaning, original references.",
    "EM1_refined": "Unchanged official whitespace-free bidirectional substring match; not semantic accuracy.",
    "EM1_corrected": "Additional exact EM: official prediction cleaning; clean_answer applied to each reference.",
    "language_metrics": "Unchanged upstream calc_scanqa_score and pycocoevalcap 1.2; raw metric scales, including CIDEr.",
    "bootstrap": "1000 paired question resamples, NumPy default_rng(0), percentile 95% CI; identical indices in both arms. CIDEr corpus IDF recomputed in every resample. Not a scene-cluster CI.",
    "by_type": "Question types use unchanged improve_v1_rules.classify; by-type full official metrics are point estimates. Overall metrics have bootstrap score and paired-delta intervals.",
    "reasoning": "Only response.answer is scored. reasoning_content and raw response bodies are not analysis inputs.",
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path = Path(path)
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError("Analysis writes must remain inside results/analysis_v2")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def row_key(row):
    return str(row["scene_id"]), str(row["qid"])


def unique_index(rows, label):
    result = {}
    for row in rows:
        key = row_key(row)
        if key in result:
            raise ValueError(f"Duplicate question in {label}: {key}")
        result[key] = row
    return result


def prediction_clean(answer, clean_answer):
    """Exactly the prediction path in upstream calc_scanqa_score."""
    if len(answer) > 1:
        if answer[-1] == ".":
            answer = answer[:-1]
        answer = answer[0].lower() + answer[1:]
    return clean_answer(answer)


def corrected_em1(answer, references, clean_answer):
    pred = prediction_clean(answer, clean_answer)
    cleaned_references = [clean_answer(ref) for ref in references]
    return int(bool(pred) and pred in cleaned_references)


def score_binary(rows, clean_answer, answer_match):
    scored = []
    for row in rows:
        item = dict(row)
        pred = prediction_clean(row["answer"], clean_answer)
        item["strict_em"] = original_run.score_answer(row["answer"], row["ref_captions"])["normalized_em"]
        item["EM1"], item["EM1_refined"] = map(int, answer_match(pred, row["ref_captions"]))
        item["EM1_corrected"] = corrected_em1(row["answer"], row["ref_captions"], clean_answer)
        scored.append(item)
    return scored


def align_rows(baseline_rows, new_rows):
    baseline = unique_index(baseline_rows, "baseline")
    new = unique_index(new_rows, "new condition")
    keys = sorted(baseline.keys() & new.keys())
    return [baseline[key] for key in keys], [new[key] for key in keys]


def assert_paired(baseline_rows, new_rows):
    if not baseline_rows or len(baseline_rows) != len(new_rows):
        raise ValueError("A nonempty equally sized paired sample is required")
    if [row_key(row) for row in baseline_rows] != [row_key(row) for row in new_rows]:
        raise ValueError("Paired arms have different question identities or order")
    unique_index(baseline_rows, "paired baseline")
    unique_index(new_rows, "paired new condition")


def paired_binary(baseline_rows, new_rows, metric):
    assert_paired(baseline_rows, new_rows)
    if any(row[metric] not in (0, 1) for row in [*baseline_rows, *new_rows]):
        raise ValueError("McNemar requires binary scores")
    table = collections.Counter((int(a[metric]), int(z[metric])) for a, z in zip(baseline_rows, new_rows))
    n01, n10 = table[0, 1], table[1, 0]
    return {
        "n": len(baseline_rows), "both_correct": table[1, 1], "baseline_only_correct": n10,
        "new_only_correct": n01, "both_wrong": table[0, 0], "delta": (n01 - n10) / len(baseline_rows),
        "mcnemar_exact_two_sided_p": float(binomtest(n01, n01 + n10, .5).pvalue) if n01 + n10 else 1.,
    }


def resample_indices(n, resamples=RESAMPLES, seed=SEED):
    if n <= 0 or resamples <= 0:
        raise ValueError("Positive sample size and resample count required")
    return np.random.default_rng(seed).integers(0, n, size=(resamples, n))


def ci95(values):
    return [float(value) for value in np.percentile(np.asarray(values, dtype=float), [2.5, 97.5])]


def paired_scalar_bootstrap(baseline, new, indices):
    baseline = np.asarray(baseline, dtype=float)
    new = np.asarray(new, dtype=float)
    if baseline.ndim != 1 or baseline.shape != new.shape or indices.shape[1] != len(baseline):
        raise ValueError("Scalar arrays and paired bootstrap indices do not align")
    old_samples, new_samples = baseline[indices].mean(axis=1), new[indices].mean(axis=1)
    return {
        "baseline": ci95(old_samples), "new": ci95(new_samples), "delta": ci95(new_samples - old_samples),
    }


def usage_summary(rows):
    inputs, outputs = [], []
    for row in rows:
        usage = row.get("usage")
        if not isinstance(usage, dict):
            continue
        if isinstance(usage.get("prompt_tokens"), (int, float)):
            inputs.append(usage["prompt_tokens"])
        if isinstance(usage.get("completion_tokens"), (int, float)):
            outputs.append(usage["completion_tokens"])
    return {
        "paired_n": len(rows), "input_token_usage_known_n": len(inputs),
        "average_input_tokens": float(np.mean(inputs)) if inputs else None,
        "output_token_usage_known_n": len(outputs),
        "average_output_tokens": float(np.mean(outputs)) if outputs else None,
        "note": "Means use common-successful paired rows with known usage; output usage may include provider-billed thinking tokens, but thinking text is never scored.",
    }


def analysis_row(case, response, source):
    """Whitelist final-answer fields so reasoning cannot enter the scoring row."""
    if response.get("status") != "ok" or not isinstance(response.get("answer"), str):
        raise ValueError("Expected a successful response with a string final answer")
    return {
        "scene_id": case["scene_id"], "qid": case["qid"], "obj_id": case.get("obj_id"),
        "prompt": case["prompt"], "ref_captions": list(case["ref_captions"]),
        "question_type": classify(case["prompt"]), "answer": response["answer"],
        "usage": response.get("usage"), "source_response": str(source),
        "response_id": response.get("response_id"), "finish_reason": response.get("finish_reason"),
    }


def validate_input_provenance(plan):
    """Check the pre-request snapshot of code, dependencies and cached arms."""
    path = OUT / "input_provenance.json"
    frozen_hashes = [digest for name, digest in plan.get("source_sha256", {}).items() if Path(name).resolve() == path.resolve()]
    expected = frozen_hashes[0] if len(frozen_hashes) == 1 else None
    if expected is None or not path.is_file() or sha(path) != expected:
        raise ValueError("Input provenance is missing or differs from its frozen request plan")
    provenance = read(path)
    files = provenance.get("files")
    if provenance.get("schema_version") != 1 or not isinstance(files, dict) or not files:
        raise ValueError("Unsupported or empty input provenance")
    for source, digest in files.items():
        source = Path(source)
        # The provenance concerns experiment assets/code, never runtime secrets.
        if (not source.is_absolute() or source.name == ".env" or source.name.startswith(".env.")
                or source.name in {"credentials", "id_rsa", "id_ed25519"} or source.suffix == ".pem"):
            raise ValueError(f"Unexpected provenance file: {source}")
        if not source.is_file() or sha(source) != digest:
            raise ValueError(f"Frozen input provenance mismatch: {source}")
    return {"file": str(path), "sha256": expected, "files_verified": len(files)}


def load_comparison(name):
    spec = COMPARISONS[name]
    plan_path = OUT / spec["plan"]
    plan = read(plan_path)
    sidecar = plan_path.with_suffix(".sha256.json")
    if not sidecar.is_file() or read(sidecar)["sha256"] != sha(plan_path):
        raise ValueError(f"Frozen request plan checksum mismatch: {plan_path}")
    provenance_validation = validate_input_provenance(plan)
    prereg = Path(plan["prereg_file"])
    if sha(prereg) != plan["prereg_sha256"]:
        raise ValueError("Pre-registration differs from its frozen request plan")
    cells = [cell for cell in plan["cells"] if cell["config"] == name]
    if len(cells) != spec["expected_n"]:
        raise ValueError(f"{name}: expected {spec['expected_n']} frozen plan cells, found {len(cells)}")
    unique_index(cells, name + " plan")
    if len({cell["cell_id"] for cell in cells}) != len(cells):
        raise ValueError("Duplicate cell IDs")
    source_path = BASE / "eval_set.json" if spec["stage"] == "test" else IMPROVE / "dev_set.json"
    if Path(plan["split_file"]).resolve() != source_path.resolve() or sha(source_path) != plan["split_sha256"]:
        raise ValueError("Frozen split path or hash mismatch")
    cases = unique_index(read(source_path), "frozen question split")
    if {row_key(cell) for cell in cells} != set(cases):
        raise ValueError(f"{name} plan does not match the complete frozen question split")
    baseline_source = FINALBASE / "scores_P.json" if spec["stage"] == "test" else IMPROVE / "responses"
    baseline_records = unique_index(read(baseline_source)["rows"], "authoritative merged baseline P") if spec["stage"] == "test" else None
    baseline_rows, new_rows, exclusions = [], [], []
    new_status, baseline_status = collections.Counter(), collections.Counter()
    pending = 0
    for cell in cells:
        key = row_key(cell)
        case = cases[key]
        if cell.get("stage") != spec["stage"]:
            raise ValueError(f"Unexpected stage for {cell['cell_id']}")
        path = OUT / "responses" / (cell["cell_id"] + ".json")
        if not path.is_file():
            response, state = None, "pending_no_terminal_response"
            pending += 1
        else:
            response = read(path)
            if (row_key(response) != key or response.get("config") != name
                    or response.get("stage") != spec["stage"]
                    or response.get("cell_id") != cell["cell_id"]
                    or response.get("cell_sha256") != cell["cell_sha256"]):
                raise ValueError(f"Response identity mismatch: {path}")
            state = response.get("status", "missing_status")
            if state == "ok" and not isinstance(response.get("answer"), str):
                state = "invalid_final_answer"
        new_status[state] += 1
        if state == "ok":
            new_rows.append(analysis_row(case, response, path))
        else:
            exclusions.append({"arm": "new", "scene_id": key[0], "qid": key[1], "cell_id": cell["cell_id"], "status": state, "response_file": str(path) if path.is_file() else None})
        if baseline_records is not None:
            old = baseline_records.get(key)
            old_path = baseline_source
            old_state = "ok" if old is not None else "missing_baseline"
        else:
            old_path = baseline_source / f"dev_P0_{case['scene_id']}_{case['qid']}.json"
            old = read(old_path) if old_path.is_file() else None
            old_state = old.get("status", "missing_status") if old is not None else "missing_baseline"
        if old_state == "ok" and not isinstance(old.get("answer"), str):
            old_state = "invalid_final_answer"
        baseline_status[old_state] += 1
        if old_state == "ok":
            baseline_rows.append(analysis_row(case, dict(old, status="ok"), old_path))
        else:
            exclusions.append({"arm": "baseline", "scene_id": key[0], "qid": key[1], "status": old_state, "response_file": str(old_path)})
    paired_old, paired_new = align_rows(baseline_rows, new_rows)
    denominator = {
        "comparison": name, "split": spec["stage"], "planned_n": len(cells),
        "new_status_counts": dict(new_status), "baseline_status_counts": dict(baseline_status),
        "new_successful_n": len(new_rows), "baseline_successful_n": len(baseline_rows),
        "common_successful_n": len(paired_new), "excluded_from_paired_n": len(cells) - len(paired_new),
        "pending_no_terminal_response_n": pending,
        "planned_by_type": dict(collections.Counter(classify(cases[row_key(cell)]["prompt"]) for cell in cells)),
        "new_successful_by_type": dict(collections.Counter(row["question_type"] for row in new_rows)),
        "baseline_successful_by_type": dict(collections.Counter(row["question_type"] for row in baseline_rows)),
        "common_successful_by_type": dict(collections.Counter(row["question_type"] for row in paired_new)),
        "rule": "Each condition is compared with its baseline on its own common-successful question intersection. Linkage failures and missing/invalid responses are listed separately and excluded; empty final strings from successful responses remain in the denominator and score zero.",
        "request_plan": str(plan_path), "request_plan_sha256": sha(plan_path),
        "question_split": str(source_path), "question_split_sha256": sha(source_path),
        "baseline_source": str(baseline_source),
        "baseline_source_sha256": sha(baseline_source) if baseline_source.is_file() else None,
        "preregistration": str(prereg), "preregistration_sha256": plan["prereg_sha256"],
        "input_provenance_validation": provenance_validation,
    }
    return paired_old, paired_new, denominator, exclusions


def ensure_dependencies():
    source = BASE / "deps/pycocoevalcap"
    target = OUT / "deps/pycocoevalcap"
    hashes = {}
    for relative in DEPENDENCY_FILES:
        old, new = source / relative, target / relative
        expected = sha(old)
        if new.exists() and sha(new) != expected:
            raise ValueError(f"Isolated dependency differs from historical source: {new}")
        if not new.exists():
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(old, new)
        hashes[relative] = expected
    write(OUT / "dependency_manifest.json", {
        "source": str(source), "isolated_copy": str(target), "sha256": hashes,
        "upstream_source_sha256": {str(UPSTREAM / name): sha(UPSTREAM / name) for name in ["eval.py", "helper.py", "box_utils.py"]},
        "policy": "Unmodified scorer source/resources; PTB temporary files are confined to the new dependency copy.",
    })
    return target


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_official_modules(dependency_root):
    """Use private module names; never retarget already-imported old scorers."""
    namespace = "_analysis_v2_coco"
    utility_namespace = "_analysis_v2_upstream_utils"
    previous_bytecode, previous_path = sys.dont_write_bytecode, list(sys.path)
    previous_utils = {name: sys.modules.get(name) for name in ["utils", "utils.helper", "utils.box_utils"]}
    sys.dont_write_bytecode = True
    try:
        package = types.ModuleType(namespace)
        package.__path__ = [str(dependency_root)]
        sys.modules[namespace] = package
        utilities = types.ModuleType(utility_namespace)
        utilities.__path__ = [str(UPSTREAM)]
        sys.modules[utility_namespace] = utilities
        helper = load_module(utility_namespace + ".helper", UPSTREAM / "helper.py")
        boxes = load_module(utility_namespace + ".box_utils", UPSTREAM / "box_utils.py")
        sys.modules["utils"], sys.modules["utils.helper"], sys.modules["utils.box_utils"] = utilities, helper, boxes
        evaluation = load_module(utility_namespace + ".eval", UPSTREAM / "eval.py")
        modules = {name: importlib.import_module(namespace + "." + location) for name, location in {
            "tokenizer": "tokenizer.ptbtokenizer", "bleu": "bleu.bleu", "bleu_scorer": "bleu.bleu_scorer",
            "cider": "cider.cider", "cider_scorer": "cider.cider_scorer", "meteor": "meteor.meteor", "rouge": "rouge.rouge",
        }.items()}
        modules.update(helper=helper, evaluation=evaluation)
        return modules
    finally:
        sys.dont_write_bytecode = previous_bytecode
        sys.path[:] = previous_path
        for name, original in previous_utils.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


class OfficialScorer:
    """Unchanged official scoring with a local METEOR resource-path adapter."""

    def __init__(self):
        self.dependency_root = ensure_dependencies()
        modules = load_official_modules(self.dependency_root)
        self.clean_answer, self.answer_match = modules["helper"].clean_answer, modules["helper"].answer_match
        self.calc_scanqa_score = modules["evaluation"].calc_scanqa_score
        self.PTBTokenizer, self.Bleu = modules["tokenizer"].PTBTokenizer, modules["bleu"].Bleu
        self.BleuScorer = modules["bleu_scorer"].BleuScorer
        self.Cider, self.CiderScorer = modules["cider"].Cider, modules["cider_scorer"].CiderScorer
        self.Rouge = modules["rouge"].Rouge
        meteor_directory = self.dependency_root / "meteor"

        class LocalMeteor(modules["meteor"].Meteor):
            def __init__(self):
                self.meteor_p = subprocess.Popen(
                    ["java", "-Xmx512M", "-jar", str(meteor_directory / "meteor-1.5.jar"), "-", "-", "-stdio", "-l", "en", "-norm", "-a", str(meteor_directory / "data/paraphrase-en.gz")],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                self.lock = threading.Lock()

            def aggregate(self, stats):
                line = "EVAL" + "".join(" ||| " + " ".join(map(str, row)) for row in stats) + "\n"
                self.meteor_p.stdin.write(line.encode())
                self.meteor_p.stdin.flush()
                for _ in stats:
                    float(self.meteor_p.stdout.readline().strip())
                return float(self.meteor_p.stdout.readline().strip())

            def close(self):
                process = getattr(self, "meteor_p", None)
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
                if process is not None:
                    for pipe in [process.stdin, process.stdout, process.stderr]:
                        if pipe is not None:
                            pipe.close()

            def __del__(self):
                self.close()

        self.meteor = LocalMeteor()

    def close(self):
        self.meteor.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def point(self, rows):
        if not rows:
            raise ValueError("Official scoring requires at least one row")
        predictions = [dict(scene_id=row["scene_id"], gt_id=row.get("obj_id"), qid=row["qid"], pred=row["answer"], ref_captions=row["ref_captions"]) for row in rows]
        scorers = [(self.Bleu(4), ["Bleu_1", "Bleu_2", "Bleu_3", "Bleu_4"]), (self.meteor, "METEOR"), (self.Rouge(), "ROUGE_L"), (self.Cider(), "CIDEr")]
        with contextlib.redirect_stdout(io.StringIO()):
            result = {key.removeprefix("[scanqa] "): float(value) for key, value in self.calc_scanqa_score(predictions, self.PTBTokenizer(), scorers).items()}
        for metric in BINARY_METRICS:
            average = float(np.mean([row[metric] for row in rows]))
            if metric in result and abs(result[metric] - average) > 1e-12:
                raise AssertionError(f"Official binary score mismatch: {metric}")
            result[metric] = average
        return result

    def sufficient_statistics(self, rows, point):
        predictions = {str(i): [{"caption": prediction_clean(row["answer"], self.clean_answer)}] for i, row in enumerate(rows)}
        references = {str(i): [{"caption": ref.replace("\n", " ").strip()} for ref in row["ref_captions"]] for i, row in enumerate(rows)}
        tokenizer = self.PTBTokenizer()
        predictions, references = tokenizer.tokenize(predictions), tokenizer.tokenize(references)
        bleu, cider = self.BleuScorer(n=4), self.CiderScorer(n=4)
        for i in range(len(rows)):
            bleu += predictions[str(i)][0], references[str(i)]
            cider += predictions[str(i)][0], references[str(i)]
        rouge = np.asarray(self.Rouge().compute_score(references, predictions)[1], dtype=float)
        meteor = np.asarray([list(map(float, self.meteor._stat(predictions[str(i)][0], references[str(i)]).split())) for i in range(len(rows))])
        if abs(self.meteor.aggregate(meteor) - point["METEOR"]) > 1e-8:
            raise AssertionError("METEOR sufficient statistics disagree with official point score")
        if abs(float(rouge.mean()) - point["ROUGE_L"]) > 1e-12:
            raise AssertionError("ROUGE sufficient statistics disagree with official point score")
        return {"bleu": bleu, "cider": cider, "rouge": rouge, "meteor": meteor}

    def bootstrap(self, rows, point, indices, label):
        sufficient = self.sufficient_statistics(rows, point)
        samples = {metric: np.asarray([row[metric] for row in rows], dtype=float)[indices].mean(axis=1).tolist() for metric in BINARY_METRICS}
        samples["ROUGE_L"] = sufficient["rouge"][indices].mean(axis=1).tolist()
        samples.update({metric: [] for metric in ["Bleu_1", "Bleu_2", "Bleu_3", "Bleu_4", "CIDEr", "METEOR"]})
        for iteration, sampled in enumerate(indices):
            # Each resample creates a fresh scorer: CIDEr document frequency/IDF
            # is recomputed on the sampled corpus, including repeated questions.
            bleu, cider = self.BleuScorer(n=4), self.CiderScorer(n=4)
            bleu.ctest = [sufficient["bleu"].ctest[i] for i in sampled]
            bleu.crefs = [sufficient["bleu"].crefs[i] for i in sampled]
            bleu_scores, _ = bleu.compute_score(option="closest", verbose=0)
            for metric, value in zip(["Bleu_1", "Bleu_2", "Bleu_3", "Bleu_4"], bleu_scores):
                samples[metric].append(float(value))
            cider.ctest = [sufficient["cider"].ctest[i] for i in sampled]
            cider.crefs = [sufficient["cider"].crefs[i] for i in sampled]
            samples["CIDEr"].append(float(cider.compute_score()[0]))
            samples["METEOR"].append(self.meteor.aggregate(sufficient["meteor"][sampled]))
            if (iteration + 1) % 100 == 0:
                print(f"{label}: bootstrap {iteration + 1}/{len(indices)}", flush=True)
        return samples


def analyze_comparison(name, scorer, allow_incomplete=False):
    old, new, denominators, exclusions = load_comparison(name)
    if denominators["pending_no_terminal_response_n"] and not allow_incomplete:
        raise RuntimeError(f"{name}: terminal responses are still missing; explicit --allow-incomplete is needed for a provisional analysis")
    assert_paired(old, new)
    old = score_binary(old, scorer.clean_answer, scorer.answer_match)
    new = score_binary(new, scorer.clean_answer, scorer.answer_match)
    old_point, new_point = scorer.point(old), scorer.point(new)
    indices = resample_indices(len(old))
    old_samples = scorer.bootstrap(old, old_point, indices, name + " baseline")
    new_samples = scorer.bootstrap(new, new_point, indices, name + " new")
    metrics = {
        metric: {
            "baseline": old_point[metric], "new": new_point[metric], "delta": new_point[metric] - old_point[metric],
            "baseline_ci95": ci95(old_samples[metric]), "new_ci95": ci95(new_samples[metric]),
            "paired_delta_ci95": ci95(np.asarray(new_samples[metric]) - np.asarray(old_samples[metric])),
        } for metric in old_point
    }
    tests = {metric: paired_binary(old, new, metric) for metric in ["strict_em", "EM1_refined", "EM1_corrected"]}
    by_type = {}
    for question_type in sorted({row["question_type"] for row in old}):
        typed_old = [row for row in old if row["question_type"] == question_type]
        typed_new = [row for row in new if row["question_type"] == question_type]
        by_type[question_type] = {
            "n": len(typed_old), "planned_n": denominators["planned_by_type"].get(question_type, 0),
            "baseline_successful_n": denominators["baseline_successful_by_type"].get(question_type, 0),
            "new_successful_n": denominators["new_successful_by_type"].get(question_type, 0),
            "baseline": scorer.point(typed_old), "new": scorer.point(typed_new),
            "paired_tests": {metric: paired_binary(typed_old, typed_new, metric) for metric in tests},
            "usage": {"baseline": usage_summary(typed_old), "new": usage_summary(typed_new)},
        }
    result = {
        "comparison": name, "baseline_label": "merged baseline P" if COMPARISONS[name]["stage"] == "test" else "cached improve devP0",
        "denominators": denominators, "metrics": metrics, "paired_tests": tests, "by_type": by_type,
        "usage": {"baseline": usage_summary(old), "new": usage_summary(new)},
        "bootstrap": {"seed": SEED, "resamples": RESAMPLES, "unit": "question", "paired": True, "cidEr_idf": "recomputed within each sampled corpus", "scene_cluster": False},
        "metric_notes": METRIC_NOTES, "provisional": bool(denominators["pending_no_terminal_response_n"]),
    }
    write(STATS / f"paired_{name}.json", result)
    write(STATS / f"scored_{name}.json", {"comparison": name, "paired_n": len(old), "baseline_rows": old, "new_rows": new})
    write(STATS / f"bootstrap_{name}.json", {"comparison": name, "seed": SEED, "resamples": RESAMPLES, "n": len(old), "unit": "question", "row_order": [list(row_key(row)) for row in old], "indices_sha256": hashlib.sha256(indices.astype("<i8").tobytes()).hexdigest(), "baseline_metric_samples": old_samples, "new_metric_samples": new_samples, "delta_definition": "new_metric_samples[i] - baseline_metric_samples[i] for the same resample i; CIDEr IDF recomputed per sampled corpus"})
    write(STATS / f"excluded_{name}.json", {"denominators": denominators, "excluded_responses": exclusions})
    return result


def write_csv(path, rows, headers):
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError("CSV output outside analysis_v2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def summarize(results):
    metric_rows, test_rows = [], []
    for name, result in results.items():
        n = result["denominators"]["common_successful_n"]
        for metric, values in result["metrics"].items():
            for arm, ci_field in [("baseline", "baseline_ci95"), ("new", "new_ci95"), ("delta", "paired_delta_ci95")]:
                low, high = values[ci_field]
                metric_rows.append(dict(comparison=name, question_type="overall", arm=arm, n=n, metric=metric, value=values[arm], ci_low=low, ci_high=high))
        for metric, test in result["paired_tests"].items():
            test_rows.append(dict(comparison=name, question_type="overall", metric=metric, **test))
        for question_type, typed in result["by_type"].items():
            for metric in typed["baseline"]:
                for arm in ["baseline", "new", "delta"]:
                    value = typed[arm][metric] if arm != "delta" else typed["new"][metric] - typed["baseline"][metric]
                    metric_rows.append(dict(comparison=name, question_type=question_type, arm=arm, n=typed["n"], metric=metric, value=value, ci_low="", ci_high=""))
            for metric, test in typed["paired_tests"].items():
                test_rows.append(dict(comparison=name, question_type=question_type, metric=metric, **test))
    write_csv(STATS / "metrics.csv", metric_rows, ["comparison", "question_type", "arm", "n", "metric", "value", "ci_low", "ci_high"])
    write_csv(STATS / "paired_tests.csv", test_rows, ["comparison", "question_type", "metric", "n", "both_correct", "baseline_only_correct", "new_only_correct", "both_wrong", "delta", "mcnemar_exact_two_sided_p"])
    write(STATS / "denominators.json", {name: value["denominators"] for name, value in results.items()})
    lines = ["# Analysis v2 离线配对统计\n", "每项比较使用该条件与对应基线的共同成功交集；链路失败另列，推理正文不参与答案评分。以下EM为百分比，差为百分点。完整官方指标保存原始尺度。\n", "|条件|配对n/计划n|基线严格EM|新严格EM|差及95%CI|McNemar p|基线/新平均输入token|", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, result in results.items():
        d, m = result["denominators"], result["metrics"]["strict_em"]
        low, high = m["paired_delta_ci95"]
        token_values = [result["usage"][arm]["average_input_tokens"] for arm in ["baseline", "new"]]
        tokens = "/".join("未知" if value is None else f"{value:.1f}" for value in token_values)
        lines.append(f"|{name}|{d['common_successful_n']}/{d['planned_n']}|{m['baseline']:.2%}|{m['new']:.2%}|{m['delta']*100:.2f} [{low*100:.2f}, {high*100:.2f}]|{result['paired_tests']['strict_em']['mcnemar_exact_two_sided_p']:.6g}|{tokens}|")
    lines.extend(["", "原官方EM@1/refined EM原样保留。另列EM1_corrected：预测沿用原官方清理路径，参考答案新增同一clean_answer清理，再精确匹配。该附加指标不替换官方指标。", "", "1000次配对题级bootstrap，种子0；CIDEr每次重新计算重抽语料IDF。总体给出两臂得分及配对差95%区间；题型子组为点估计，使用improve_v1规则。此处不是场景聚类区间；McNemar p为未校正双侧精确p值。", "", "来源、失败/缺失分母、每题得分、重抽样序列及全部指标见同目录JSON/CSV。"])
    (STATS / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def offline_check():
    """Synthetic official-function check only; no experiment data is scored."""
    cases = [
        dict(scene_id="synthetic_a", qid="1", obj_id=0, prompt="How many chairs?", ref_captions=["3"], answer="3", question_type="计数"),
        dict(scene_id="synthetic_b", qid="2", obj_id=0, prompt="What is in the room?", ref_captions=["a chair"], answer="chair", question_type="其他what/which"),
        dict(scene_id="synthetic_c", qid="3", obj_id=0, prompt="What is on the wall?", ref_captions=["TV", "television"], answer="tv", question_type="其他what/which"),
    ]
    with OfficialScorer() as scorer:
        rows = score_binary(cases, scorer.clean_answer, scorer.answer_match)
        assert rows[0]["EM1"] == 0 and rows[0]["EM1_corrected"] == 1 and rows[0]["strict_em"] == 1
        point = scorer.point(rows)
        stats = scorer.sufficient_statistics(rows, point)
        # Verify unchanged corpus scorers at identity resampling, then exercise
        # paired sample bookkeeping cheaply on synthetic data only.
        samples = scorer.bootstrap(rows, point, np.tile(np.arange(len(rows)), (2, 1)), "synthetic")
        for metric, value in point.items():
            if not np.allclose(samples[metric], value, atol=1e-8, rtol=1e-8):
                raise AssertionError(f"Identity resample differs from official point metric: {metric}")
        artifact = {
            "passed": True, "synthetic_only": True, "experiment_cells_scored": 0,
            "network_model_calls": 0, "official_function": "utils.eval.calc_scanqa_score (unchanged source, privately imported)",
            "point_metrics": point, "corrected_digit_example": {key: rows[0][key] for key in BINARY_METRICS},
            "identity_resample_matches_official_metrics": True,
            "tokenizer_module": scorer.PTBTokenizer.__module__, "dependency_root": str(scorer.dependency_root),
            "ptb_temporary_files_in_new_copy": True, "meteor_sufficient_stat_rows": len(stats["meteor"]),
            "metric_notes": METRIC_NOTES,
        }
    write(OUT / "offline_validation.json", artifact)
    print(json.dumps(artifact, ensure_ascii=False, indent=2), flush=True)
    return artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["check", "run"])
    parser.add_argument("--comparison", choices=list(COMPARISONS), action="append")
    parser.add_argument("--allow-incomplete", action="store_true", help="Produce explicitly provisional statistics while terminal responses are missing")
    args = parser.parse_args()
    if args.stage == "check":
        offline_check()
        return
    requested = args.comparison or list(COMPARISONS)
    with OfficialScorer() as scorer:
        for name in requested:
            analyze_comparison(name, scorer, allow_incomplete=args.allow_incomplete)
    results = {name: read(STATS / f"paired_{name}.json") for name in COMPARISONS if (STATS / f"paired_{name}.json").is_file()}
    summarize(results)
    print("Analysis outputs:", STATS, flush=True)


if __name__ == "__main__":
    main()
