#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def find_runs(root: Path) -> dict[str, tuple[dict[str, Any], Path]]:
    runs = {}
    for summary_path in root.rglob("summary.json"):
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if summary.get("derived_from_full"):
            continue
        benchmark = summary.get("benchmark")
        predictions = summary.get("predictions")
        pred_path = Path(predictions) if predictions else summary_path.parent / f"{summary.get('dataset', benchmark)}.jsonl"
        if not pred_path.is_absolute() and not pred_path.is_file():
            pred_path = summary_path.parent / pred_path.name
        if benchmark and pred_path.is_file():
            runs[benchmark] = (summary, pred_path)
    return runs


def observations(row: dict[str, Any]) -> Iterable[dict[str, Any]]:
    for turn in (row.get("agent") or {}).get("trajectory") or []:
        yield from turn.get("observations") or []


def nested_cached(value: Any) -> bool | None:
    if isinstance(value, dict):
        if isinstance(value.get("cached"), bool):
            return value["cached"]
        for child in value.values():
            result = nested_cached(child)
            if result is not None:
                return result
    elif isinstance(value, list):
        for child in value:
            result = nested_cached(child)
            if result is not None:
                return result
    return None


def tool_stats(rows: list[dict[str, Any]]) -> dict[str, float | int | None]:
    obs = [item for row in rows for item in observations(row)]
    cache_flags = [flag for item in obs if (flag := nested_cached(item.get("raw"))) is not None]
    errors = sum(not bool(item.get("ok")) for item in obs)
    return {
        "tool_observations": len(obs),
        "tool_error_rate": errors / len(obs) if obs else None,
        "cache_hit_rate": sum(cache_flags) / len(cache_flags) if cache_flags else None,
    }


def score_map(rows: list[dict[str, Any]]) -> dict[int, float]:
    return {int(row["index"]): float((row.get("score") or {}).get("score", 0.0)) for row in rows}


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize paired direct and tool-suite evaluations.")
    parser.add_argument("--direct-root", type=Path, required=True)
    parser.add_argument("--portfolio-root", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    direct = find_runs(args.direct_root)
    portfolio = find_runs(args.portfolio_root)
    result = []
    for benchmark in sorted(set(direct) & set(portfolio)):
        direct_summary, direct_path = direct[benchmark]
        tool_summary, tool_path = portfolio[benchmark]
        direct_rows = read_jsonl(direct_path)
        tool_rows = read_jsonl(tool_path)
        direct_scores = score_map(direct_rows)
        tool_scores = score_map(tool_rows)
        paired = sorted(set(direct_scores) & set(tool_scores))
        row = {
            "benchmark": benchmark,
            "paired_count": len(paired),
            "direct_score": sum(direct_scores[i] for i in paired) / len(paired),
            "portfolio_score": sum(tool_scores[i] for i in paired) / len(paired),
            "delta": sum(tool_scores[i] - direct_scores[i] for i in paired) / len(paired),
            "wins": sum(tool_scores[i] > direct_scores[i] for i in paired),
            "losses": sum(tool_scores[i] < direct_scores[i] for i in paired),
            "valid_prediction_rate": tool_summary.get("valid_prediction_rate"),
            "tool_call_rate": tool_summary.get("tool_call_rate"),
            "latency_ms": tool_summary.get("latency_ms"),
            "wall_s": tool_summary.get("wall_s"),
            **tool_stats(tool_rows),
        }
        result.append(row)
    body = {"direct_root": str(args.direct_root), "portfolio_root": str(args.portfolio_root), "results": result}
    rendered = json.dumps(body, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
