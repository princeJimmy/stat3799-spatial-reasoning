#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${ROOT}/../.." && pwd)"
cd "${ROOT}"

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
export LOCATEANYTHING_ROOT="${LOCATEANYTHING_ROOT:-${REPO_ROOT}/tool_servers/third_party/LocateAnything}"
export MODEL="${MODEL:-${REPO_ROOT}/models/specialist_model/locateanything}"

PORT="${PORT:-9018}"
HOST="${HOST:-0.0.0.0}"

EXTRA_ARGS=()
if [[ -n "${MODEL:-}" ]]; then
  EXTRA_ARGS+=(--model "${MODEL}")
fi
if [[ "${ALLOW_REQUEST_MODE:-1}" == "1" ]]; then
  EXTRA_ARGS+=(--allow-request-mode)
else
  EXTRA_ARGS+=(--no-allow-request-mode)
fi
if [[ "${ALLOW_REQUEST_PROMPT_TYPE:-1}" == "1" ]]; then
  EXTRA_ARGS+=(--allow-request-prompt-type)
else
  EXTRA_ARGS+=(--no-allow-request-prompt-type)
fi
if [[ "${ALLOW_RAW_PROMPT:-0}" == "1" ]]; then
  EXTRA_ARGS+=(--allow-raw-prompt)
fi
if [[ "${NO_EAGER_LOAD:-0}" == "1" ]]; then
  EXTRA_ARGS+=(--no-eager-load)
fi

exec python3 -m grounding_server.server \
  --host "${HOST}" \
  --port "${PORT}" \
  --locate-root "${LOCATEANYTHING_ROOT}" \
  --device "${DEVICE:-cuda}" \
  --dtype "${DTYPE:-bfloat16}" \
  --max-concurrency "${MAX_CONCURRENCY:-1}" \
  --max-queue-size "${MAX_QUEUE_SIZE:-256}" \
  --cache-size "${CACHE_SIZE:-128}" \
  --disk-cache-dir "${DISK_CACHE_DIR:-${REPO_ROOT}/outputs/cache/locateanything}" \
  --default-mode "${MODE:-slow}" \
  --default-prompt-type "${PROMPT_TYPE:-box}" \
  --log-jsonl "${LOG_JSONL:-logs/grounding_server_${PORT}.jsonl}" \
  "${EXTRA_ARGS[@]}" \
  "$@"
