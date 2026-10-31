#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

BASE_URL="${BASE_URL:-http://127.0.0.1:8920/v1}"
MODEL_NAME="${MODEL_NAME:-SpatialCLI-8B}"

MODEL="${MODEL:-SpatialCLI-8B}"
TOOLS="${TOOLS:-locate,segment,depth,pose}"
THINKING="${THINKING:-1}"
THINKING_HISTORY="${THINKING_HISTORY:-strip_thinking}"
TOOL_RESULT_ROLE="${TOOL_RESULT_ROLE:-tool}"
REASONING_EFFORT="${REASONING_EFFORT:-}"
NUM_WORKERS="${NUM_WORKERS:-256}"
MAX_TOOL_CALLS="${MAX_TOOL_CALLS:-5}"
TIMEOUT="${TIMEOUT:-1800}"
CASES_ROOT="${CASES_ROOT:-data/eval}"
OUTPUT_DIR="${OUTPUT_DIR:-outputs/agent}"
BENCHMARKS="${BENCHMARKS:-}"
BENCHMARK_TIER="${BENCHMARK_TIER:-all}"
LIMIT_PER_BENCHMARK="${LIMIT_PER_BENCHMARK:-}"
RESUME="${RESUME:-1}"
RETRY_HTTP_STATUSES="${RETRY_HTTP_STATUSES:-}"

args=(
  --cases-root "${CASES_ROOT}"
  --mode agent
  --tools "${TOOLS}"
  --benchmark-tools "${BENCHMARK_TOOLS:-}"
  --benchmark-tier "${BENCHMARK_TIER}"
  --base-url "${BASE_URL}"
  --model "${MODEL}"
  --model-name "${MODEL_NAME}"
  --grounding-url "${GROUNDING_URL:-http://127.0.0.1:9028/v1/grounding/locate}"
  --segment-url "${SEGMENT_URL:-http://127.0.0.1:9079/v1/segment}"
  --metric-depth-url "${METRIC_DEPTH_URL:-http://127.0.0.1:9059/v1/depth/metric-points}"
  --pose-url "${POSE_URL:-http://127.0.0.1:9099/v1/pose}"
  --max-tool-calls "${MAX_TOOL_CALLS}"
  --tool-result-role "${TOOL_RESULT_ROLE}"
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

exec python3 -m agent_framework.run_eval_queue "${args[@]}"
