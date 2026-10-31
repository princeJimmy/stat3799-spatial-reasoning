#!/usr/bin/env python3
from __future__ import annotations

import argparse
import statistics
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

try:
    from tqdm.auto import tqdm
except Exception:  # pragma: no cover - tqdm is optional for minimal envs.
    tqdm = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_framework.benchmarks.registry import get_benchmark
from agent_framework.core.llm import build_generation_params
from agent_framework.core.loop import AgentRunConfig, SimpleAgentLoop
from agent_framework.core.output_layout import output_layout, result_dir
from agent_framework.core.result_writer import existing_indices, read_jsonl, write_prediction, write_summary
from agent_framework.core.tool_registry import ToolRegistry
from agent_framework.tools.depth import DepthTool
from agent_framework.tools.locate import LocateTool
from agent_framework.tools.segment import SegmentTool
from agent_framework.tools.pose import PoseTool


OUTPUT_DATASET_NAMES = {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Unified simple direct/agentic evaluation entrypoint.")
    parser.add_argument(
        "--benchmark",
        required=True,
        help=(
            "SpatialCLI-Bench, DA-2K, MindCube, the two retained MMSI task subsets, "
            "or one of the two retained BOPASK tasks."
        ),
    )
    parser.add_argument("--cases-root", type=Path, default=Path("data/eval"))
    parser.add_argument("--mode", choices=("direct", "agent"), default="agent")
    parser.add_argument(
        "--tools",
        default="",
        help="Comma-separated: locate,segment,depth,pose. Empty means direct/no tools.",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8920/v1")
    parser.add_argument("--model", default="SpatialCLI-8B")
    parser.add_argument("--model-name", default="SpatialCLI-8B")
    parser.add_argument("--grounding-url", default="http://127.0.0.1:9028/v1/grounding/locate")
    parser.add_argument("--metric-depth-url", default="http://127.0.0.1:9059/v1/depth/metric-points")
    parser.add_argument("--segment-url", default="http://127.0.0.1:9079/v1/segment")
    parser.add_argument("--pose-url", default="http://127.0.0.1:9099/v1/pose")
    thinking_group = parser.add_mutually_exclusive_group()
    thinking_group.add_argument("--enable-thinking", dest="enable_thinking", action="store_true", help="Enable Qwen thinking mode.")
    thinking_group.add_argument("--disable-thinking", dest="enable_thinking", action="store_false", help="Disable Qwen thinking mode.")
    parser.set_defaults(enable_thinking=False)
    parser.add_argument(
        "--reasoning-effort",
        choices=("none", "minimal", "low", "medium", "high", "xhigh"),
        default=None,
        help="Optional OpenAI-compatible reasoning budget forwarded to the model gateway.",
    )
    parser.add_argument("--thinking-history", choices=("strip_thinking", "keep_thinking"), default="strip_thinking")
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--max-tool-calls", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--num-workers", type=int, default=256)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/simple_agent"))
    parser.add_argument("--run-name", default=None)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    adapter = get_benchmark(args.benchmark)
    cases = adapter.load_cases(args.cases_root, limit=args.limit)
    run_name = args.run_name or default_run_name(args)
    dataset_name = output_dataset_name(adapter.name)
    tools = build_tools(args)
    tool_names = tools.names()
    out_dir = result_dir(
        args.output_dir,
        dataset_name,
        mode=args.mode,
        enable_thinking=args.enable_thinking,
        tools=tool_names,
    )
    pred_path = out_dir / f"{dataset_name}.jsonl"
    if pred_path.exists() and not args.resume:
        pred_path.unlink()
    done = existing_indices(pred_path) if args.resume else set()
    pending = [case for case in cases if case.index not in done]
    initial_rows = read_jsonl(pred_path) if args.resume and pred_path.exists() else []
    sampling_params = build_generation_params(args.enable_thinking, args.max_tokens, args.reasoning_effort)
    config = AgentRunConfig(
        base_url=args.base_url,
        model=args.model,
        sampling_params=sampling_params,
        timeout=args.timeout,
        mode=args.mode,
        max_tool_calls=args.max_tool_calls,
        thinking_history=args.thinking_history,
    )
    started = time.perf_counter()
    print({"run_name": run_name, "benchmark": adapter.name, "total": len(cases), "pending": len(pending), "tools": tool_names}, flush=True)
    reporter = ProgressReporter(total=len(cases), initial_rows=initial_rows, started=started)

    def process(case) -> dict[str, Any]:
        try:
            loop = SimpleAgentLoop(config=config, tools=tools)
            agent = loop.run(
                image=case.images,
                question=case.question,
                metadata={"benchmark": adapter.name, "index": case.index, "run_name": run_name},
                prompt=case.prompt,
            )
            answer = agent.get("final_answer") or ""
            return output_row(
                adapter_name=dataset_name,
                case=case,
                args=args,
                tool_names=tool_names,
                agent=agent,
                answer=answer,
                score=adapter.score(case, answer),
            )
        except Exception as exc:
            agent = {
                "mode": args.mode,
                "final_answer": "",
                "stop_reason": "exception",
                "num_tool_calls": 0,
                "latency_ms": None,
                "error": {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()[-4000:]},
            }
            return output_row(
                adapter_name=dataset_name,
                case=case,
                args=args,
                tool_names=tool_names,
                agent=agent,
                answer="",
                score=adapter.score(case, ""),
            )

    if args.num_workers <= 1:
        with reporter:
            for case in pending:
                row = process(case)
                write_prediction(pred_path, row)
                reporter.update(row)
    else:
        with reporter:
            with ThreadPoolExecutor(max_workers=args.num_workers) as pool:
                futures = [pool.submit(process, case) for case in pending]
                for fut in as_completed(futures):
                    row = fut.result()
                    write_prediction(pred_path, row)
                    reporter.update(row)

    rows = read_jsonl(pred_path)
    benchmark_metrics = adapter.summarize(rows) if hasattr(adapter, "summarize") else None
    summary = write_summary(
        pred_path,
        rows,
        wall_s=time.perf_counter() - started,
        extra={
            "run_name": run_name,
            "benchmark": adapter.name,
            "dataset": dataset_name,
            "model_name": args.model_name,
            "mode": args.mode,
            "tools": tool_names,
            "enable_thinking": args.enable_thinking,
            "thinking_history": args.thinking_history,
            "max_tool_calls": args.max_tool_calls,
            "sampling_params": sampling_params,
            "benchmark_metrics": benchmark_metrics,
            "output_layout": output_layout(
                dataset_name,
                mode=args.mode,
                enable_thinking=args.enable_thinking,
                tools=tool_names,
            ),
            "run_config": {
                "model_name": args.model_name,
                "mode": args.mode,
                "tools": tool_names,
                "enable_thinking": args.enable_thinking,
                "thinking_history": args.thinking_history,
                "max_tool_calls": args.max_tool_calls,
            },
        },
    )
    print(summary, flush=True)


def output_dataset_name(adapter_name: str) -> str:
    return OUTPUT_DATASET_NAMES.get(adapter_name, adapter_name)


def output_row(
    *,
    adapter_name: str,
    case,
    args: argparse.Namespace,
    tool_names: list[str],
    agent: dict[str, Any],
    answer: str,
    score: dict[str, Any],
) -> dict[str, Any]:
    source_prompt = case.prompt
    row = {
        "dataset": adapter_name,
        "index": case.index,
        "model_name": args.model_name,
        "enable_thinking": args.enable_thinking,
        "raw_output": answer,
        "score": score,
        "source_prompt": source_prompt,
        "source_ground_truth": source_ground_truth(case),
        "source_score": score,
        "mode": args.mode,
        "tools": tool_names,
        "image": case.image,
        "images": case.images,
        "question": case.question,
        "source_metadata": source_metadata(case),
        "openai_messages": (agent.get("transcript_messages") or [])[:1],
        "agentic": normalize_agentic(agent),
    }
    # Keep a copy under the new name too; this helps scripts that were already
    # written against the refactored harness, while the primary shape remains
    # the old viewer-compatible format above.
    row["agent"] = agent
    return row


def source_ground_truth(case) -> Any:
    raw = case.raw or {}
    if "ground_truth" in raw:
        return raw.get("ground_truth")
    keys = ("answer", "point1", "point2", "scene_category")
    return {key: raw.get(key) for key in keys if key in raw}


def source_metadata(case) -> dict[str, Any]:
    keys = (
        "case_id",
        "source_index",
        "source_file",
        "category",
        "source",
        "split",
        "question_type",
        "question_subtype",
    )
    return {key: case.raw.get(key) for key in keys if case.raw.get(key) is not None}


def normalize_agentic(agent: dict[str, Any]) -> dict[str, Any]:
    return {
        **agent,
        "strategy": agent.get("mode"),
        "final_answer": agent.get("final_answer"),
        "num_steps": len(agent.get("trajectory") or []),
        "transcript_messages": agent.get("transcript_messages") or [],
        "trajectory": agent.get("trajectory") or [],
    }


def build_tools(args: argparse.Namespace) -> ToolRegistry:
    names = [x.strip() for x in (args.tools or "").split(",") if x.strip()]
    if args.mode == "direct":
        names = []
    tools = []
    for name in names:
        if name == "locate":
            tools.append(LocateTool(url=args.grounding_url, timeout=args.timeout))
        elif name == "depth":
            tools.append(
                DepthTool(
                    relative_url=args.metric_depth_url,
                    metric_url=args.metric_depth_url,
                    backend="metric",
                    timeout=args.timeout,
                )
            )
        elif name == "segment":
            tools.append(SegmentTool(url=args.segment_url, timeout=args.timeout))
        elif name == "pose":
            tools.append(PoseTool(url=args.pose_url, timeout=args.timeout))
        else:
            raise ValueError(f"Unknown tool: {name}")
    return ToolRegistry.from_tools(tools)


def default_run_name(args: argparse.Namespace) -> str:
    mode = "thinking" if args.enable_thinking else "nonthinking"
    tools = (args.tools or "none").replace(",", "_")
    return f"{args.model_name}_{mode}_{args.mode}_{args.benchmark}_{tools}"


def progress(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": row.get("index"),
        "score": row.get("score", {}).get("score"),
        "valid": row.get("score", {}).get("valid_prediction"),
        "stop": row.get("agent", {}).get("stop_reason"),
        "tool_calls": row.get("agent", {}).get("num_tool_calls"),
    }


class ProgressReporter:
    def __init__(self, *, total: int, initial_rows: list[dict[str, Any]], started: float) -> None:
        self.total = total
        self.started = started
        self.count = 0
        self.scores: list[float] = []
        self.valid_count = 0
        self.tool_calls: list[float] = []
        self.tool_used_count = 0
        self.stop_reasons: dict[str, int] = {}
        self.last: dict[str, Any] | None = None
        self.bar = None
        for row in initial_rows:
            self._record(row)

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

    def update(self, row: dict[str, Any]) -> None:
        self._record(row)
        if self.bar is not None:
            self.bar.update(1)
            self._refresh_postfix()
        else:
            print({"progress": self.snapshot()}, flush=True)

    def _record(self, row: dict[str, Any]) -> None:
        self.count += 1
        score = row.get("score", {}).get("score")
        if isinstance(score, (int, float)):
            self.scores.append(float(score))
        if row.get("score", {}).get("valid_prediction"):
            self.valid_count += 1
        num_tool_calls = row.get("agent", {}).get("num_tool_calls", 0)
        if isinstance(num_tool_calls, (int, float)):
            self.tool_calls.append(float(num_tool_calls))
            if num_tool_calls > 0:
                self.tool_used_count += 1
        stop = str(row.get("agent", {}).get("stop_reason"))
        self.stop_reasons[stop] = self.stop_reasons.get(stop, 0) + 1
        self.last = progress(row)

    def snapshot(self) -> dict[str, Any]:
        avg_score = statistics.mean(self.scores) if self.scores else None
        avg_tool_calls = statistics.mean(self.tool_calls) if self.tool_calls else 0.0
        return {
            "done": self.count,
            "total": self.total,
            "avg_score": round(avg_score, 4) if avg_score is not None else None,
            "valid_rate": round(self.valid_count / self.count, 4) if self.count else 0.0,
            "avg_tool_calls": round(avg_tool_calls, 4),
        }

    def _refresh_postfix(self) -> None:
        if self.bar is None:
            return
        snap = self.snapshot()
        self.bar.set_postfix(
            {
                "avg": snap["avg_score"],
                "valid": snap["valid_rate"],
                "tool_avg": snap["avg_tool_calls"],
            },
            refresh=True,
        )


if __name__ == "__main__":
    main()
