from __future__ import annotations

from agent_framework.benchmarks.offline_cases import OfflineMCQAdapter


class MindCubeAdapter(OfflineMCQAdapter):
    name = "MindCube"
    aliases = {"MindCube", "MindCubeBench", "MindCubeBench_raw_qa"}
    jsonl_names = ("MindCube",)
