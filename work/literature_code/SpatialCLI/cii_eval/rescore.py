from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .cii_metrics import score_sample, summarize
from .evaluate import _parse_json_response, _resolve_repo_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Recompute tolerant CII from saved raw responses.")
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    predictions_path = args.output_dir / "predictions.jsonl"
    rows = [json.loads(line) for line in predictions_path.read_text().splitlines() if line.strip()]

    for row in rows:
        prediction, strategy, strict, post_think = _parse_json_response(row.get("raw_response", ""))
        row["prediction"] = prediction
        row["parse_strategy"] = strategy
        row["strict_json_only"] = strict
        row["post_think_json_only"] = post_think
        row["parse_error"] = None if prediction is not None else "no JSON object found in model response"
        if prediction is None:
            similarity, metric_error = 0.0, "prediction could not be parsed"
        else:
            image_paths = [str(_resolve_repo_path(path)) for path in row["images"]]
            similarity, metric_error = score_sample(
                row["dataset"], prediction, row["reference"], image_paths
            )
        row["similarity"] = similarity
        row["cii"] = 100.0 * similarity
        row["metric_error"] = metric_error

    temporary_path = predictions_path.with_suffix(".jsonl.tmp")
    with temporary_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(temporary_path, predictions_path)

    summary_path = args.output_dir / "summary.json"
    previous_summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    summary = summarize(rows)
    summary["config"] = previous_summary.get("config")
    summary["finished_at"] = previous_summary.get("finished_at")
    summary["rescored_at"] = datetime.now(timezone.utc).isoformat()
    summary.pop("malformed_prediction_policy", None)
    summary["prediction_parsing_policy"] = "strict_then_extract_then_json_repair"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
