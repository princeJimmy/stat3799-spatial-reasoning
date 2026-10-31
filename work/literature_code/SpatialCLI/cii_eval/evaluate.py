from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import requests
from json_repair import repair_json

try:
    from tqdm.auto import tqdm
except Exception:  # pragma: no cover - tqdm is optional for minimal environments.
    tqdm = None

from .cii_metrics import score_sample, summarize


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_DATA_ROOT = REPO_ROOT / "data" / "eval" / "cii"
DEFAULT_CHAT_TEMPLATE = SCRIPT_DIR / "chat_template_empty_think.jinja"
DEFAULT_OUTPUT_ROOT = REPO_ROOT / "outputs" / "cii_eval"
DATASETS = {
    "locate": "locate.validation.200.verl_sft.parquet",
    "segment": "segment.validation.200.verl_sft.parquet",
    "depth": "depth.validation.200.verl_sft.parquet",
    "pose-object": "pose-object.validation.200.verl_sft.parquet",
    "pose-camera": "pose-camera.validation.200.verl_sft.parquet",
}
_thread_local = threading.local()


class ProgressReporter:
    """Benchmark-style progress bar for CII evaluation."""

    def __init__(self, *, total: int, initial_records: list[dict[str, Any]]) -> None:
        self.total = total
        self.count = 0
        self.scores: list[float] = []
        self.valid_count = 0
        self.bar = None
        for record in initial_records:
            self._record(record)

    def __enter__(self):
        if tqdm is not None:
            self.bar = tqdm(
                total=self.total,
                initial=self.count,
                dynamic_ncols=True,
                smoothing=0.05,
                desc="eval",
            )
            self._refresh_postfix()
        else:
            print({"progress": self.snapshot()}, flush=True)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.bar is not None:
            self.bar.close()
        else:
            print({"progress": self.snapshot()}, flush=True)

    def update(self, record: dict[str, Any]) -> None:
        self._record(record)
        if self.bar is not None:
            self.bar.update(1)
            self._refresh_postfix()

    def _record(self, record: dict[str, Any]) -> None:
        self.count += 1
        score = record.get("cii")
        if isinstance(score, (int, float)):
            self.scores.append(float(score))
        if (
            isinstance(record.get("prediction"), dict)
            and not record.get("request_error")
            and not record.get("metric_error")
        ):
            self.valid_count += 1

    def snapshot(self) -> dict[str, Any]:
        average = statistics.mean(self.scores) if self.scores else None
        return {
            "done": self.count,
            "total": self.total,
            "avg_score": round(average, 4) if average is not None else None,
            "valid_rate": round(self.valid_count / self.count, 4) if self.count else 0.0,
        }

    def _refresh_postfix(self) -> None:
        if self.bar is None:
            return
        snapshot = self.snapshot()
        self.bar.set_postfix(
            {"avg": snapshot["avg_score"], "valid": snapshot["valid_rate"]},
            refresh=True,
        )


def _resolve_repo_path(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else REPO_ROOT / path


def _display_path(path: str | Path) -> str:
    path = Path(path)
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate tool-output imitation with paper-exact CII metrics.")
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8920/v1")
    parser.add_argument("--model", default="SpatialCLI-8B")
    parser.add_argument("--datasets", nargs="+", choices=list(DATASETS), default=list(DATASETS))
    parser.add_argument("--limit-per-dataset", type=int)
    parser.add_argument("--sample-seed", type=int, default=724)
    parser.add_argument("--concurrency", type=int, default=256)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--segment-max-tokens", type=int, default=4096)
    parser.add_argument("--request-timeout", type=float, default=300.0)
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--enable-thinking", choices=["auto", "true", "false"], default="auto")
    parser.add_argument("--chat-template", type=Path, default=DEFAULT_CHAT_TEMPLATE)
    parser.add_argument("--no-resume", action="store_true")
    return parser.parse_args()


def _session() -> requests.Session:
    if not hasattr(_thread_local, "session"):
        _thread_local.session = requests.Session()
    return _thread_local.session


def _strip_image_markers(text: str, image_count: int) -> str:
    for _ in range(image_count):
        if text.startswith("<image>\n"):
            text = text[len("<image>\n") :]
        elif text.startswith("<image>"):
            text = text[len("<image>") :].lstrip("\n")
        else:
            raise ValueError("message/image count mismatch: missing leading <image> marker")
    return text


def load_samples(args: argparse.Namespace) -> list[dict[str, Any]]:
    samples_by_dataset = []
    for dataset_index, dataset in enumerate(args.datasets):
        dataset_samples = []
        path = args.data_root / DATASETS[dataset]
        table = pq.read_table(path)
        indices = list(range(table.num_rows))
        if args.limit_per_dataset is not None and args.limit_per_dataset < len(indices):
            indices = random.Random(args.sample_seed + dataset_index).sample(indices, args.limit_per_dataset)
            indices.sort()
        for row_index in indices:
            row = table.slice(row_index, 1).to_pylist()[0]
            image_paths = [entry["image"] for entry in row["images"]]
            missing = [path for path in image_paths if not _resolve_repo_path(path).is_file()]
            if missing:
                raise FileNotFoundError(f"missing image(s) for {dataset}:{row_index}: {missing}")
            user_text = _strip_image_markers(row["messages"][0]["content"], len(image_paths))
            reference = json.loads(row["messages"][1]["content"])
            dataset_samples.append(
                {
                    "key": f"{dataset}:{row_index}",
                    "dataset": dataset,
                    "row_index": row_index,
                    "source_index": row.get("source_index"),
                    "images": image_paths,
                    "input": user_text,
                    "reference": reference,
                    "enable_thinking": bool(row.get("enable_thinking", True)),
                }
            )
        samples_by_dataset.append(dataset_samples)
    return [sample for group in zip_longest(*samples_by_dataset) for sample in group if sample is not None]


def _parse_json_response(raw: str) -> tuple[dict[str, Any] | None, str | None, bool, bool]:
    stripped = raw.strip()
    strict_json_only = False
    post_think_json_only = False
    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return value, "strict", True, True
    except json.JSONDecodeError:
        pass

    if "</think>" in stripped:
        suffix = stripped.rsplit("</think>", 1)[1].strip()
        try:
            value = json.loads(suffix)
            if isinstance(value, dict):
                return value, "post_think", strict_json_only, True
        except json.JSONDecodeError:
            pass

    repair_source = stripped.rsplit("</think>", 1)[-1].strip()
    likely_root = repair_source.find('{"count"')
    if likely_root < 0:
        likely_root = repair_source.find("{")
    if likely_root >= 0:
        try:
            value = repair_json(repair_source[likely_root:], return_objects=True)
            if isinstance(value, dict):
                return value, "json_repair", False, False
        except (ValueError, TypeError, IndexError):
            pass

    decoder = json.JSONDecoder()
    candidates = []
    for position, character in enumerate(stripped):
        if character != "{":
            continue
        try:
            value, length = decoder.raw_decode(stripped[position:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            candidates.append((position + length, value))
    if candidates:
        return max(candidates, key=lambda item: item[0])[1], "last_json_object", False, False
    return None, None, False, False


def _request_payload(sample: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    content = [
        {"type": "image_url", "image_url": {"url": _resolve_repo_path(path).resolve().as_uri()}}
        for path in sample["images"]
    ]
    content.append({"type": "text", "text": sample["input"]})
    if args.enable_thinking == "auto":
        enable_thinking = sample["enable_thinking"]
    else:
        enable_thinking = args.enable_thinking == "true"
    payload = {
        "model": args.model,
        "messages": [{"role": "user", "content": content}],
        "temperature": args.temperature,
        "max_tokens": args.segment_max_tokens if sample["dataset"] == "segment" else args.max_tokens,
        "seed": 42,
        "chat_template_kwargs": {"enable_thinking": enable_thinking},
    }
    if args.chat_template_text is not None:
        payload["chat_template"] = args.chat_template_text
    return payload


def infer_one(sample: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    payload = _request_payload(sample, args)
    started = time.perf_counter()
    request_error = None
    response_body = None
    for attempt in range(args.max_retries + 1):
        try:
            response = _session().post(
                f"{args.base_url.rstrip('/')}/chat/completions",
                json=payload,
                timeout=args.request_timeout,
            )
            if response.status_code >= 400:
                raise requests.HTTPError(f"HTTP {response.status_code}: {response.text[:1000]}")
            response_body = response.json()
            request_error = None
            break
        except (requests.RequestException, ValueError) as exc:
            request_error = f"{type(exc).__name__}: {exc}"
            if attempt < args.max_retries:
                time.sleep(min(8.0, 2.0**attempt))

    raw_response = ""
    finish_reason = None
    usage = None
    if response_body is not None:
        try:
            choice = response_body["choices"][0]
            raw_response = choice["message"].get("content") or ""
            finish_reason = choice.get("finish_reason")
            usage = response_body.get("usage")
        except (KeyError, IndexError, TypeError) as exc:
            request_error = f"invalid response envelope: {exc}"

    prediction, parse_strategy, strict_json_only, post_think_json_only = _parse_json_response(raw_response)
    parse_error = None if prediction is not None else "no JSON object found in model response"
    if prediction is None:
        similarity, metric_error = 0.0, "prediction could not be parsed"
    else:
        image_paths = [str(_resolve_repo_path(path)) for path in sample["images"]]
        similarity, metric_error = score_sample(
            sample["dataset"], prediction, sample["reference"], image_paths
        )
    logged_payload = json.loads(json.dumps(payload))
    logged_content = logged_payload["messages"][0]["content"]
    for item, image_path in zip(logged_content, sample["images"]):
        item["image_url"]["url"] = image_path
    if "chat_template" in logged_payload:
        logged_payload["chat_template"] = {
            "path": _display_path(args.chat_template),
            "sha256": args.chat_template_sha256,
        }
    return {
        **sample,
        "request_payload": logged_payload,
        "response_body": response_body,
        "raw_response": raw_response,
        "prediction": prediction,
        "parse_strategy": parse_strategy,
        "strict_json_only": strict_json_only,
        "post_think_json_only": post_think_json_only,
        "parse_error": parse_error,
        "request_error": request_error,
        "finish_reason": finish_reason,
        "usage": usage,
        "latency_seconds": time.perf_counter() - started,
        "similarity": similarity,
        "cii": 100.0 * similarity,
        "metric_error": metric_error,
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}") from exc
    return records


def main() -> None:
    args = parse_args()
    if args.output_dir is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        args.output_dir = DEFAULT_OUTPUT_ROOT / timestamp
    args.chat_template_text = None
    args.chat_template_sha256 = None
    if args.chat_template is not None:
        args.chat_template_text = args.chat_template.read_text(encoding="utf-8")
        args.chat_template_sha256 = hashlib.sha256(args.chat_template_text.encode()).hexdigest()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    predictions_path = args.output_dir / "predictions.jsonl"
    summary_path = args.output_dir / "summary.json"
    config_path = args.output_dir / "run_config.json"

    samples = load_samples(args)
    existing = [] if args.no_resume else _read_jsonl(predictions_path)
    existing_by_key = {record["key"]: record for record in existing}
    pending = [sample for sample in samples if sample["key"] not in existing_by_key]
    initial_records = [existing_by_key[sample["key"]] for sample in samples if sample["key"] in existing_by_key]
    config = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data_root": _display_path(args.data_root),
        "base_url": args.base_url,
        "model": args.model,
        "datasets": args.datasets,
        "limit_per_dataset": args.limit_per_dataset,
        "sample_seed": args.sample_seed,
        "concurrency": args.concurrency,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "segment_max_tokens": args.segment_max_tokens,
        "enable_thinking": args.enable_thinking,
        "chat_template": _display_path(args.chat_template) if args.chat_template else None,
        "chat_template_sha256": args.chat_template_sha256,
        "sample_count": len(samples),
        "resumed_count": len(samples) - len(pending),
        "pid": os.getpid(),
    }
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Loaded {len(samples)} samples; {len(pending)} pending; output={args.output_dir}", flush=True)

    write_mode = "w" if args.no_resume else "a"
    reporter = ProgressReporter(total=len(samples), initial_records=initial_records)
    with reporter:
        with predictions_path.open(write_mode, encoding="utf-8", buffering=1) as output_handle:
            with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
                futures = {executor.submit(infer_one, sample, args): sample for sample in pending}
                for future in as_completed(futures):
                    sample = futures[future]
                    try:
                        record = future.result()
                    except Exception as exc:
                        record = {
                            **sample,
                            "raw_response": "",
                            "response_body": None,
                            "prediction": None,
                            "strict_json_only": False,
                            "post_think_json_only": False,
                            "parse_error": "worker exception",
                            "request_error": f"{type(exc).__name__}: {exc}",
                            "similarity": 0.0,
                            "cii": 0.0,
                            "metric_error": "worker exception",
                        }
                    output_handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    existing_by_key[record["key"]] = record
                    reporter.update(record)

    ordered_records = [existing_by_key[sample["key"]] for sample in samples]
    summary = summarize(ordered_records)
    summary["config"] = config
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    summary["prediction_parsing_policy"] = "strict_then_extract_then_json_repair"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
