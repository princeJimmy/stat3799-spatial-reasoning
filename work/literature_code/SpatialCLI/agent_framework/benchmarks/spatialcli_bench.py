from __future__ import annotations

from agent_framework.benchmarks.offline_cases import OfflineMCQAdapter


class SpatialCLIBenchAdapter(OfflineMCQAdapter):
    name = "SpatialCLI-Bench"
    aliases = {"SpatialCLI-Bench", "spatialcli-bench", "spatialcli_bench"}
    jsonl_names = ("SpatialCLI-Bench",)
