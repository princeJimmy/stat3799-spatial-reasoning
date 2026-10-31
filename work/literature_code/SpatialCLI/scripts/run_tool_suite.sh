#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

export BASE_URL="${BASE_URL:-http://127.0.0.1:8920/v1}"
export MODEL="${MODEL:-SpatialCLI-8B}"
export MODEL_NAME="${MODEL_NAME:-SpatialCLI-8B}"
export THINKING="${THINKING:-1}"
export OUTPUT_DIR="${OUTPUT_DIR:-outputs/tool_suite/SpatialCLI-8B}"
export BENCHMARK_TOOLS="${BENCHMARK_TOOLS:-SpatialCLI-Bench=locate,segment,depth,pose;DA-2K=depth;MindCube=pose;MMSI-Bench-Motion-Cam=pose;MMSI-Bench-Pos-Cam-Cam=pose;BOPASK-Trajectory=locate,segment;BOPASK-Object-Rearrangement=locate,segment,depth,pose}"

exec bash scripts/run_agent.sh
