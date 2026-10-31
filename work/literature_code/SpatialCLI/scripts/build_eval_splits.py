#!/usr/bin/env python3
"""Build deterministic, disjoint, category-aware benchmark development splits."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from agent_framework.benchmarks.registry import get_benchmark


DEFAULT_DATASETS = (
    "SpatialCLI-Bench",
    "DA-2K",
    "MindCube",
    "MMSI-Bench-Motion-Cam",
    "MMSI-Bench-Pos-Cam-Cam",
    "BOPASK-Trajectory",
    "BOPASK-Object-Rearrangement",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("data/eval"))
    parser.add_argument("--output", type=Path, default=Path("workspace/eval_splits"))
    parser.add_argument("--datasets", default=",".join(DEFAULT_DATASETS))
    parser.add_argument("--smoke-size", type=int, default=20)
    parser.add_argument("--dev-size", type=int, default=100)
    parser.add_argument("--holdout-size", type=int, default=100)
    parser.add_argument("--seed", default="spatialcli-tools-v1")
    return parser.parse_args()


def identity(row: dict[str, Any], position: int) -> str:
    if row.get("case_id"):
        return str(row["case_id"])
    if row.get("source") is not None and row.get("source_index") is not None:
        return f"{row['source']}:{row['source_index']}"
    return str(row.get("index") if row.get("index") is not None else position)


def stratum(row: dict[str, Any]) -> str:
    values = [
        row.get("source"),
        row.get("category"),
        row.get("question_type"),
        row.get("type"),
        row.get("split"),
    ]
    useful = [str(value) for value in values if value not in (None, "", "nan")]
    return "|".join(useful) if useful else "all"


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def select(
    rows: list[dict[str, Any]],
    count: int,
    *,
    seed: str,
    excluded: set[str],
) -> list[dict[str, Any]]:
    groups: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for position, row in enumerate(rows):
        row_id = identity(row, position)
        if row_id in excluded:
            continue
        groups[stratum(row)].append((row_id, row))
    for group, values in groups.items():
        values.sort(key=lambda item: stable_hash(f"{seed}|row|{group}|{item[0]}"))
    group_names = sorted(groups, key=lambda group: stable_hash(f"{seed}|group|{group}"))

    chosen: list[tuple[str, dict[str, Any]]] = []
    offset = 0
    while len(chosen) < count:
        added = False
        for group in group_names:
            values = groups[group]
            if offset < len(values):
                chosen.append(values[offset])
                added = True
                if len(chosen) >= count:
                    break
        if not added:
            break
        offset += 1
    excluded.update(row_id for row_id, _ in chosen)
    return [row for _, row in chosen]


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    args = parse_args()
    datasets = [item.strip() for item in args.datasets.split(",") if item.strip()]
    manifest: dict[str, Any] = {"seed": args.seed, "datasets": {}}
    for dataset in datasets:
        rows = [case.raw for case in get_benchmark(dataset).load_cases(args.source)]
        excluded: set[str] = set()
        splits = {
            "smoke20": select(rows, min(args.smoke_size, len(rows)), seed=args.seed + "|smoke", excluded=excluded),
            "dev100": select(rows, min(args.dev_size, max(0, len(rows) - len(excluded))), seed=args.seed + "|dev", excluded=excluded),
            "holdout100": select(
                rows,
                min(args.holdout_size, max(0, len(rows) - len(excluded))),
                seed=args.seed + "|holdout",
                excluded=excluded,
            ),
        }
        manifest["datasets"][dataset] = {}
        for split_name, split_rows in splits.items():
            target = args.output / split_name / f"{dataset}.jsonl"
            write_rows(target, split_rows)
            manifest["datasets"][dataset][split_name] = {
                "rows": len(split_rows),
                "strata": sorted({stratum(row) for row in split_rows}),
                "path": str(target),
            }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
