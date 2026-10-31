#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${ROOT}/../.." && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}:${PYTHONPATH:-}"
export MODEL_DIR="${MODEL_DIR:-${REPO_ROOT}/models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1}"
export DEVICE="${DEVICE:-cuda}"
export PROCESS_RES="${PROCESS_RES:-504}"
export CACHE_SIZE="${CACHE_SIZE:-8}"

exec python3 -m uvicorn metric_depth_server.server:app \
  --host "${HOST:-0.0.0.0}" \
  --port "${PORT:-9059}"
