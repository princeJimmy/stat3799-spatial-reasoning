#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

# Defaults run the retained public suite on an OpenAI-compatible local server.
BASE_URL="${BASE_URL:-http://127.0.0.1:8920/v1}"
MODEL="${MODEL:-SpatialCLI-8B}"
MODEL_NAME="${MODEL_NAME:-SpatialCLI-8B}"
BENCHMARKS="${BENCHMARKS:-}"
BENCHMARK_TIER="${BENCHMARK_TIER:-all}"
CASES_ROOT="${CASES_ROOT:-data/eval}"
OUTPUT_DIR="${OUTPUT_DIR:-outputs/direct/SpatialCLI-8B}"
NUM_WORKERS="${NUM_WORKERS:-256}"
TIMEOUT="${TIMEOUT:-1800}"
THINKING="${THINKING:-0}"
THINKING_HISTORY="${THINKING_HISTORY:-strip_thinking}"
REASONING_EFFORT="${REASONING_EFFORT:-}"
RESUME="${RESUME:-1}"
LIMIT_PER_BENCHMARK="${LIMIT_PER_BENCHMARK:-}"
RETRY_HTTP_STATUSES="${RETRY_HTTP_STATUSES:-}"

args=(
  --cases-root "${CASES_ROOT}"
  --mode direct
  --base-url "${BASE_URL}"
  --model "${MODEL}"
  --model-name "${MODEL_NAME}"
  --benchmark-tier "${BENCHMARK_TIER}"
  --num-workers "${NUM_WORKERS}"
  --timeout "${TIMEOUT}"
  --output-dir "${OUTPUT_DIR}"
)
if [[ -n "${BENCHMARKS}" ]]; then args+=(--benchmarks "${BENCHMARKS}"); fi
if [[ -n "${LIMIT_PER_BENCHMARK}" ]]; then args+=(--limit-per-benchmark "${LIMIT_PER_BENCHMARK}"); fi
if [[ -n "${RETRY_HTTP_STATUSES}" ]]; then args+=(--retry-http-statuses "${RETRY_HTTP_STATUSES}"); fi
if [[ "${THINKING}" == "1" ]]; then args+=(--enable-thinking); else args+=(--disable-thinking); fi
args+=(--thinking-history "${THINKING_HISTORY}")
if [[ -n "${REASONING_EFFORT}" ]]; then args+=(--reasoning-effort "${REASONING_EFFORT}"); fi
if [[ "${RESUME}" == "1" ]]; then args+=(--resume); else args+=(--no-resume); fi

# build_generation_params supplies the exact curl-Instruct/curl-Thinking sampling values.
exec python3 -m agent_framework.run_eval_queue "${args[@]}"
