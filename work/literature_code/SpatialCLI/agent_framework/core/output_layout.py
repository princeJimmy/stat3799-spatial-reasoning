"""Canonical on-disk layout for benchmark prediction outputs."""

from __future__ import annotations

from pathlib import Path
from typing import Any


_TASK_SUBSETS = {
    "MMSI-Bench-Motion-Cam": ("MMSI-Bench", "Motion-Cam"),
    "MMSI-Bench-Pos-Cam-Cam": ("MMSI-Bench", "Pos-Cam-Cam"),
}

_GROUP_SUBSET_NAMES: dict[str, str] = {}


def benchmark_location(dataset: str) -> tuple[str, str, str | None]:
    """Return ``(family, scope, subset)`` without inventing aggregate scores."""
    if dataset in _TASK_SUBSETS:
        family, subset = _TASK_SUBSETS[dataset]
        return family, "subset", subset
    if dataset.startswith("BOPASK-"):
        return "BOPASK", "subset", dataset.removeprefix("BOPASK-")
    return dataset, "full", None


def setting_name(mode: str, enable_thinking: bool, tools: list[str] | tuple[str, ...] | None = None) -> str:
    suffix = "thinking" if enable_thinking else "non-thinking"
    if mode == "agent" and tools:
        tool_suffix = "+".join(tool.removeprefix("query_") for tool in tools)
        suffix = f"{suffix}-{tool_suffix}"
    return f"{mode}-{suffix}"


def result_dir(
    collection: Path,
    dataset: str,
    *,
    mode: str,
    enable_thinking: bool,
    tools: list[str] | tuple[str, ...] | None = None,
) -> Path:
    family, scope, subset = benchmark_location(dataset)
    split = Path("full") if scope == "full" else Path("subsets") / str(subset)
    return collection / family / split / setting_name(mode, enable_thinking, tools)


def output_layout(dataset: str, *, mode: str, enable_thinking: bool, tools: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
    family, scope, subset = benchmark_location(dataset)
    return {
        "version": 1,
        "benchmark_family": family,
        "scope": scope,
        "subset": subset,
        "setting": setting_name(mode, enable_thinking, tools),
    }


def group_subset_name(group: str) -> str:
    """Stable, readable directory component for a score-group label."""
    return _GROUP_SUBSET_NAMES.get(group, group.replace("/", "-").replace("\\", "-"))
