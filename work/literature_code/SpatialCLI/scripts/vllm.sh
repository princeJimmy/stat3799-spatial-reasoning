#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

export CUDA_VISIBLE_DEVICES=2

exec vllm serve models/SpatialCLI-8B \
  --allowed-local-media-path "$(pwd)" \
  --served-model-name SpatialCLI-8B \
  --port 8920 \
  --tensor-parallel-size 1 \
  --data-parallel-size 1 \
  --max-model-len 131072 \
  --trust-request-chat-template \
  --enable-log-requests
