from __future__ import annotations

from agent_framework.benchmarks.da2k import DA2KAdapter
from agent_framework.benchmarks.bopask import (
    BOPASKObjectRearrangementAdapter,
    BOPASKTrajectoryAdapter,
)
from agent_framework.benchmarks.offline_cases import NamedOfflineMCQAdapter
from agent_framework.benchmarks.mindcube import MindCubeAdapter
from agent_framework.benchmarks.spatialcli_bench import SpatialCLIBenchAdapter


SUBSET_BENCHMARKS = {
    # Only the two retained MMSI task subsets are public.
    "MMSI-Bench-Motion-Cam": ("MMSI-Bench/subsets/Motion-Cam.jsonl", {"mmsi-motion-cam"}),
    "MMSI-Bench-Pos-Cam-Cam": ("MMSI-Bench/subsets/Pos-Cam-Cam.jsonl", {"mmsi-pos-cam-cam"}),
}


def subset_adapters():
    return [
        NamedOfflineMCQAdapter(
            name=name,
            aliases={name, f"{path.split('/')[0]}/{path.rsplit('/', 1)[-1].removesuffix('.jsonl')}", *aliases},
            jsonl_path=path,
        )
        for name, (path, aliases) in SUBSET_BENCHMARKS.items()
    ]


def get_benchmark(name: str):
    candidates = [
        DA2KAdapter(),
        MindCubeAdapter(),
        SpatialCLIBenchAdapter(),
        BOPASKTrajectoryAdapter(),
        BOPASKObjectRearrangementAdapter(),
        *subset_adapters(),
    ]
    lowered = name.lower()
    for adapter in candidates:
        aliases = getattr(adapter, "aliases", {adapter.name})
        if lowered in {a.lower() for a in aliases}:
            return adapter
    raise ValueError(f"Unknown benchmark: {name}")
