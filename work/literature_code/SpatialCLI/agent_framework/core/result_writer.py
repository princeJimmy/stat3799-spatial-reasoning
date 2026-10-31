from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from agent_framework.core.output_layout import group_subset_name
from agent_framework.utils.json_utils import append_jsonl, read_jsonl, write_json


def existing_indices(path: Path) -> set[int]:
    return {int(row["index"]) for row in read_jsonl(path) if isinstance(row.get("index"), int)}


def write_prediction(path: Path, row: dict[str, Any]) -> None:
    append_jsonl(path, row)


def write_predictions(path: Path, rows: list[dict[str, Any]]) -> None:
    """Atomically replace a materialized prediction shard."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    temporary.replace(path)


def summarize(rows: list[dict[str, Any]], *, wall_s: float) -> dict[str, Any]:
    scores = [r.get("score", {}).get("score") for r in rows if isinstance(r.get("score", {}).get("score"), (int, float))]
    latencies = [r.get("agent", {}).get("latency_ms") for r in rows if isinstance(r.get("agent", {}).get("latency_ms"), (int, float))]
    tool_calls = [r.get("agent", {}).get("num_tool_calls", 0) for r in rows]
    subset_values: dict[str, list[float]] = {}
    for row in rows:
        score = row.get("score") or {}
        value = score.get("score")
        group = score.get("group")
        if isinstance(value, (int, float)) and group is not None and str(group).strip():
            subset_values.setdefault(str(group), []).append(float(value))
    return {
        # Benchmark adapters expose one comparable primary score: percentage
        # points in [0, 100], where higher is better.  Raw geometry errors,
        # task-specific thresholds, and validity rates stay in named
        # auxiliary fields rather than changing this presentation scale.
        "score_scale": {"unit": "percent", "minimum": 0.0, "maximum": 100.0, "higher_is_better": True},
        "count": len(rows),
        "avg_score": statistics.mean(scores) if scores else None,
        "valid_prediction_rate": sum(1 for r in rows if r.get("score", {}).get("valid_prediction")) / len(rows) if rows else 0.0,
        "tool_call_rate": sum(1 for x in tool_calls if x > 0) / len(rows) if rows else 0.0,
        "avg_tool_calls": statistics.mean(tool_calls) if tool_calls else 0.0,
        "latency_ms": {
            "mean": statistics.mean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
        },
        "wall_s": wall_s,
        "qps": len(rows) / wall_s if wall_s > 0 else None,
        "stop_reasons": count_by(rows, lambda r: r.get("agent", {}).get("stop_reason")),
        # Present for every run.  Full benchmarks populate it from their
        # official task/category labels; a benchmark without subsets stays
        # empty rather than silently omitting the field.
        "subset_scores": {key: statistics.mean(values) for key, values in subset_values.items()},
    }


def count_by(rows: list[dict[str, Any]], fn) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        key = str(fn(row))
        out[key] = out.get(key, 0) + 1
    return out


def _write_summary(path: Path, rows: list[dict[str, Any]], *, wall_s: float, extra: dict[str, Any]) -> dict[str, Any]:
    core = summarize(rows, wall_s=wall_s)
    dataset = extra.get("dataset") or (rows[0].get("dataset") if rows else None) or path.stem
    summary = {
        **extra,
        **core,
        "overall": core,
        "datasets": {str(dataset): core},
        "predictions": str(path),
    }
    write_json(path.parent / "summary.json", summary)
    return summary


def materialize_group_subsets(path: Path, rows: list[dict[str, Any]], *, wall_s: float, extra: dict[str, Any]) -> list[Path]:
    """Expose each score group of a full run as a independently viewable result.

    A full benchmark remains the canonical resume target.  At completion we
    additionally write read-only subset shards for the viewer and analysis.
    This makes a full benchmark run inspectable by official score group
    without pretending that each group was separately inferred.
    """
    layout = extra.get("output_layout") or {}
    if not isinstance(layout, dict) or layout.get("scope") != "full":
        return []
    if path.parent.parent.name != "full":
        return []

    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        group = (row.get("score") or {}).get("group")
        if group is not None and str(group).strip():
            groups.setdefault(str(group), []).append(row)
    if not groups:
        return []

    family_root = path.parent.parent.parent
    setting = str(layout.get("setting") or path.parent.name)
    materialized: list[Path] = []
    for group, group_rows in groups.items():
        subset = group_subset_name(group)
        prediction_path = family_root / "subsets" / subset / setting / path.name
        write_predictions(prediction_path, group_rows)
        subset_layout = dict(layout)
        subset_layout.update({"scope": "subset", "subset": subset, "setting": setting})
        subset_extra = {
            **extra,
            "output_layout": subset_layout,
            "derived_from_full": str(path),
            "source_score_group": group,
        }
        # A subset did not have an independent wall-clock interval.  Scaling
        # the full wall time preserves the measured aggregate throughput.
        subset_wall_s = wall_s * len(group_rows) / len(rows) if rows else 0.0
        _write_summary(prediction_path, group_rows, wall_s=subset_wall_s, extra=subset_extra)
        materialized.append(prediction_path)
    return materialized


def write_summary(path: Path, rows: list[dict[str, Any]], *, wall_s: float, extra: dict[str, Any]) -> dict[str, Any]:
    summary = _write_summary(path, rows, wall_s=wall_s, extra=extra)
    materialize_group_subsets(path, rows, wall_s=wall_s, extra=extra)
    return summary
