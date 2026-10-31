#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agent_framework.benchmarks.registry import get_benchmark
from agent_framework.core.llm import build_generation_params
from agent_framework.core.loop import AgentRunConfig, SimpleAgentLoop
from agent_framework.core.output_layout import output_layout, result_dir
from agent_framework.core.result_writer import existing_indices, read_jsonl, write_prediction, write_predictions, write_summary
from agent_framework.run_eval import ProgressReporter, build_tools, output_dataset_name, output_row


STABLE_GAIN_BENCHMARKS = (
    "SpatialCLI-Bench",
    "DA-2K",
    "MindCube",
    "MMSI-Bench-Motion-Cam",
    "MMSI-Bench-Pos-Cam-Cam",
    "BOPASK-Trajectory",
    "BOPASK-Object-Rearrangement",
)

OBSERVATION_BENCHMARKS: tuple[str, ...] = ()

DEFAULT_BENCHMARKS = STABLE_GAIN_BENCHMARKS + OBSERVATION_BENCHMARKS
BENCHMARK_TIERS = {
    "all": DEFAULT_BENCHMARKS,
    "stable-gain": STABLE_GAIN_BENCHMARKS,
    "observation": OBSERVATION_BENCHMARKS,
}


@dataclass
class DatasetRun:
    adapter: Any
    cases: list[Any]
    pred_path: Path
    run_name: str
    dataset_name: str
    tools: Any
    tool_names: list[str]


@dataclass
class QueueItem:
    run: DatasetRun
    case: Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate multiple benchmarks through one shared request queue.")
    parser.add_argument("--benchmarks", default="", help="Explicit comma-separated override for --benchmark-tier.")
    parser.add_argument("--benchmark-tier", choices=tuple(BENCHMARK_TIERS), default="all")
    parser.add_argument("--cases-root", type=Path, default=Path("data/eval"))
    parser.add_argument("--mode", choices=("direct", "agent"), default="direct")
    parser.add_argument("--tools", default="")
    parser.add_argument(
        "--benchmark-tools",
        default="",
        help=(
            "Optional semicolon-separated per-benchmark overrides, for example "
            "'DA-2K=depth;MindCube=pose'. Benchmarks without an override use --tools."
        ),
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8920/v1")
    parser.add_argument("--model", default="SpatialCLI-8B")
    parser.add_argument("--model-name", default="SpatialCLI-8B")
    parser.add_argument("--grounding-url", default="http://127.0.0.1:9028/v1/grounding/locate")
    parser.add_argument("--metric-depth-url", default="http://127.0.0.1:9059/v1/depth/metric-points")
    parser.add_argument("--segment-url", default="http://127.0.0.1:9079/v1/segment")
    parser.add_argument("--pose-url", default="http://127.0.0.1:9099/v1/pose")
    thinking = parser.add_mutually_exclusive_group()
    thinking.add_argument("--enable-thinking", dest="enable_thinking", action="store_true")
    thinking.add_argument("--disable-thinking", dest="enable_thinking", action="store_false")
    parser.set_defaults(enable_thinking=False)
    parser.add_argument(
        "--reasoning-effort",
        choices=("none", "minimal", "low", "medium", "high", "xhigh"),
        default=None,
        help="Optional OpenAI-compatible reasoning budget forwarded to the model gateway.",
    )
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--max-tool-calls", type=int, default=5)
    parser.add_argument("--thinking-history", choices=("strip_thinking", "keep_thinking"), default="strip_thinking")
    parser.add_argument(
        "--tool-result-role",
        choices=("tool", "user"),
        default="tool",
        help="Use user for XML-tool gateways that reject role=tool without a native function call.",
    )
    parser.add_argument("--num-workers", type=int, default=256)
    parser.add_argument("--limit-per-benchmark", type=int, default=None)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument(
        "--retry-http-statuses",
        default="",
        help="Comma-separated final gateway status codes to retry in place when resuming (for example 502,503).",
    )
    return parser.parse_args()


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def ordered_queue(groups: list[list[QueueItem]]) -> list[QueueItem]:
    """Flatten benchmark groups in input order without inserting barriers."""
    return [item for group in groups for item in group]


def parse_benchmark_tools(value: str) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in value.split(";"):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"Invalid --benchmark-tools item {item!r}; expected BENCHMARK=tool1,tool2")
        benchmark, tools = item.split("=", 1)
        benchmark = benchmark.strip()
        if not benchmark:
            raise ValueError("Benchmark name cannot be empty in --benchmark-tools")
        overrides[benchmark] = tools.strip()
    return overrides


def parse_retry_http_statuses(value: str) -> set[int]:
    statuses: set[int] = set()
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            status = int(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid HTTP status code in --retry-http-statuses: {raw!r}") from exc
        if not 100 <= status <= 599:
            raise ValueError(f"HTTP status code out of range in --retry-http-statuses: {status}")
        statuses.add(status)
    return statuses


def retryable_row(row: dict[str, Any], statuses: set[int]) -> bool:
    if not statuses:
        return False
    agent = row.get("agent") or {}
    for step in agent.get("trajectory") or []:
        llm = step.get("llm") or {}
        if llm.get("status_code") in statuses:
            return True
    return False


def main() -> None:
    args = parse_args()
    retry_http_statuses = parse_retry_http_statuses(args.retry_http_statuses)
    selected = args.benchmarks.split(",") if args.benchmarks else BENCHMARK_TIERS[args.benchmark_tier]
    benchmark_names = [name.strip() for name in selected if name.strip()]
    benchmark_tools = parse_benchmark_tools(args.benchmark_tools)
    unknown_overrides = sorted(set(benchmark_tools) - set(benchmark_names))
    if unknown_overrides:
        raise ValueError(f"--benchmark-tools contains benchmarks not selected by --benchmarks: {unknown_overrides}")
    mode_name = "thinking" if args.enable_thinking else "nonthinking"
    sampling_params = build_generation_params(args.enable_thinking, args.max_tokens, args.reasoning_effort)
    output_args = SimpleNamespace(
        model_name=args.model_name,
        mode=args.mode,
        enable_thinking=args.enable_thinking,
        thinking_history=args.thinking_history,
        max_tool_calls=args.max_tool_calls,
    )
    config = AgentRunConfig(
        base_url=args.base_url,
        model=args.model,
        sampling_params=sampling_params,
        timeout=args.timeout,
        mode=args.mode,
        max_tool_calls=args.max_tool_calls,
        thinking_history=args.thinking_history,
        tool_result_role=args.tool_result_role,
    )
    runs: list[DatasetRun] = []
    pending_groups: list[list[QueueItem]] = []
    initial_rows: list[dict[str, Any]] = []
    retry_rows_by_path: dict[Path, dict[int, dict[str, Any]]] = {}

    for benchmark_name in benchmark_names:
        adapter = get_benchmark(benchmark_name)
        cases = adapter.load_cases(args.cases_root, limit=args.limit_per_benchmark)
        run_args = SimpleNamespace(**vars(args))
        run_args.tools = benchmark_tools.get(benchmark_name, args.tools)
        tools = build_tools(run_args)
        tool_names = tools.names()
        tool_slug = "_".join(tool_names) if tool_names else "none"
        run_name = f"{args.model_name}_{mode_name}_{args.mode}_{slug(adapter.name)}_{slug(tool_slug)}"
        dataset_name = output_dataset_name(adapter.name)
        pred_path = result_dir(
            args.output_dir,
            dataset_name,
            mode=args.mode,
            enable_thinking=args.enable_thinking,
            tools=tool_names,
        ) / f"{dataset_name}.jsonl"
        if pred_path.exists() and not args.resume:
            pred_path.unlink()
        rows = read_jsonl(pred_path) if pred_path.exists() else []
        retry_indices = {
            int(row["index"])
            for row in rows
            if isinstance(row.get("index"), int) and retryable_row(row, retry_http_statuses)
        }
        done = (existing_indices(pred_path) - retry_indices) if args.resume else set()
        initial_rows.extend(row for row in rows if not retryable_row(row, retry_http_statuses))
        if retry_http_statuses:
            retry_rows_by_path[pred_path] = {
                int(row["index"]): row for row in rows if isinstance(row.get("index"), int)
            }
        run = DatasetRun(adapter, cases, pred_path, run_name, dataset_name, tools, tool_names)
        runs.append(run)
        pending_groups.append([QueueItem(run, case) for case in cases if case.index not in done])

    queue_items = ordered_queue(pending_groups)
    total = sum(len(run.cases) for run in runs)
    print(
        {
            "model_name": args.model_name,
            "thinking": args.enable_thinking,
            "mode": args.mode,
            "tools": {run.adapter.name: run.tool_names for run in runs},
            "benchmarks": benchmark_names,
            "total": total,
            "completed": len(initial_rows),
            "pending": len(queue_items),
            "num_workers": args.num_workers,
            "queue": "ordered_sliding_window",
            "retry_http_statuses": sorted(retry_http_statuses),
            "tool_result_role": args.tool_result_role,
        },
        flush=True,
    )
    started = time.perf_counter()

    def process(item: QueueItem) -> tuple[DatasetRun, dict[str, Any]]:
        case = item.case
        run = item.run
        try:
            agent = SimpleAgentLoop(config=config, tools=run.tools).run(
                image=case.images,
                question=case.question,
                metadata={"benchmark": run.adapter.name, "index": case.index, "run_name": run.run_name},
                prompt=case.prompt,
            )
            answer = agent.get("final_answer") or ""
        except Exception as exc:
            answer = ""
            agent = {
                "mode": args.mode,
                "final_answer": "",
                "stop_reason": "exception",
                "num_tool_calls": 0,
                "latency_ms": None,
                "error": {
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "traceback": traceback.format_exc()[-4000:],
                },
            }
        row = output_row(
            adapter_name=run.dataset_name,
            case=case,
            args=output_args,
            tool_names=run.tool_names,
            agent=agent,
            answer=answer,
            score=run.adapter.score(case, answer),
        )
        return run, row

    reporter = ProgressReporter(total=total, initial_rows=initial_rows, started=started)
    with reporter:
        with ThreadPoolExecutor(max_workers=args.num_workers) as pool:
            items = iter(queue_items)
            in_flight: set[Future] = set()

            def fill_window() -> None:
                while len(in_flight) < args.num_workers:
                    try:
                        item = next(items)
                    except StopIteration:
                        return
                    in_flight.add(pool.submit(process, item))

            fill_window()
            while in_flight:
                completed, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                in_flight.difference_update(completed)
                for future in completed:
                    run, row = future.result()
                    if retry_http_statuses:
                        rows_by_index = retry_rows_by_path[run.pred_path]
                        rows_by_index[int(row["index"])] = row
                        write_predictions(run.pred_path, [rows_by_index[index] for index in sorted(rows_by_index)])
                    else:
                        write_prediction(run.pred_path, row)
                    reporter.update(row)
                fill_window()

    wall_s = time.perf_counter() - started
    for run in runs:
        rows = read_jsonl(run.pred_path)
        benchmark_metrics = run.adapter.summarize(rows) if hasattr(run.adapter, "summarize") else None
        write_summary(
            run.pred_path,
            rows,
            wall_s=wall_s,
            extra={
                "run_name": run.run_name,
                "benchmark": run.adapter.name,
                "dataset": run.dataset_name,
                "model_name": args.model_name,
                "mode": args.mode,
                "tools": run.tool_names,
                "enable_thinking": args.enable_thinking,
                "thinking_history": args.thinking_history,
                "max_tool_calls": args.max_tool_calls,
                "tool_result_role": args.tool_result_role,
                "sampling_params": sampling_params,
                "benchmark_metrics": benchmark_metrics,
                "output_layout": output_layout(
                    run.dataset_name,
                    mode=args.mode,
                    enable_thinking=args.enable_thinking,
                    tools=run.tool_names,
                ),
                "run_config": {
                    "model_name": args.model_name,
                    "mode": args.mode,
                    "tools": run.tool_names,
                    "enable_thinking": args.enable_thinking,
                    "thinking_history": args.thinking_history,
                    "max_tool_calls": args.max_tool_calls,
                    "tool_result_role": args.tool_result_role,
                    "queue": "ordered_sliding_window",
                },
            },
        )


if __name__ == "__main__":
    main()
