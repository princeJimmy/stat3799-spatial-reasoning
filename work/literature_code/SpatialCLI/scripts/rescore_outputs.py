#!/usr/bin/env python3
"""Re-score existing evaluation JSONL files without sending model requests."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_framework.benchmarks.registry import get_benchmark
from agent_framework.core.result_writer import summarize
from agent_framework.utils.json_utils import read_jsonl, write_json


def case_key(raw: dict) -> tuple[str, int] | None:
    source = raw.get("source_file")
    index = raw.get("source_index")
    if source is None or not isinstance(index, int):
        return None
    return str(source), index


def row_key(row: dict) -> tuple[str, int] | None:
    metadata = row.get("source_metadata") or {}
    source = metadata.get("source_file")
    index = metadata.get("source_index")
    if source is None or not isinstance(index, int):
        return None
    return str(source), index


def atomic_write_jsonl(path: Path, rows: list[dict]) -> None:
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(temporary, path)


def rescore_run(summary_path: Path, cases_root: Path) -> tuple[str, int]:
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    benchmark = str(summary["benchmark"])
    adapter = get_benchmark(benchmark)
    cases = adapter.load_cases(cases_root)
    by_index = {case.index: case for case in cases}
    by_key = {key: case for case in cases if (key := case_key(case.raw)) is not None}
    prediction_path = Path(str(summary.get("predictions") or ""))
    if not prediction_path.is_file():
        prediction_path = summary_path.parent / f"{summary.get('dataset') or benchmark}.jsonl"
    rows = read_jsonl(prediction_path)
    for row in rows:
        case = by_key.get(row_key(row)) or by_index.get(int(row["index"]))
        if case is None:
            raise KeyError(f"No source case for {benchmark} row index={row.get('index')}")
        answer = str((row.get("agent") or {}).get("final_answer") or row.get("raw_output") or "")
        score = adapter.score(case, answer)
        row["score"] = score
        row["source_score"] = score
    atomic_write_jsonl(prediction_path, rows)
    core = summarize(rows, wall_s=float(summary.get("wall_s") or 0.0))
    summary.update(core)
    summary["overall"] = core
    summary["datasets"] = {str(summary.get("dataset") or benchmark): core}
    summary["benchmark_metrics"] = adapter.summarize(rows) if hasattr(adapter, "summarize") else None
    summary["predictions"] = str(prediction_path)
    write_json(summary_path, summary)
    return benchmark, len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_root", type=Path)
    parser.add_argument("--cases-root", type=Path, default=Path("data/eval"))
    parser.add_argument("--benchmark", action="append", default=[], help="Only re-score this benchmark; repeatable.")
    args = parser.parse_args()
    selected = set(args.benchmark)
    for summary_path in sorted(args.output_root.rglob("summary.json")):
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        benchmark = str(summary.get("benchmark") or "")
        if not benchmark or (selected and benchmark not in selected):
            continue
        name, count = rescore_run(summary_path, args.cases_root)
        print(f"rescored {name}: {count} rows at {summary_path.parent}")


if __name__ == "__main__":
    main()
