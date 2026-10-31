#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}:${PYTHONPATH:-}"
LOCATE_ARGS=()
if [[ -n "${LOCATE_URLS:-}" ]]; then
  IFS=',' read -r -a locate_urls <<< "${LOCATE_URLS}"
  for locate_url in "${locate_urls[@]}"; do
    locate_url="${locate_url//[[:space:]]/}"
    [[ -n "${locate_url}" ]] && LOCATE_ARGS+=(--locate-url "${locate_url}")
  done
fi
if [[ "${#LOCATE_ARGS[@]}" -eq 0 ]]; then
  LOCATE_ARGS+=(--locate-url "${LOCATE_URL:-http://127.0.0.1:9018/v1/grounding/locate}")
fi
exec python3 -m locate_fusion_server.server \
  --host "${HOST:-0.0.0.0}" \
  --port "${PORT:-9028}" \
  "${LOCATE_ARGS[@]}" \
  --dino-url "${DINO_URL:-http://127.0.0.1:9089/v1/grounding/locate}" \
  --timeout "${TIMEOUT:-1800}" \
  --backlog "${BACKLOG:-16384}" \
  --match-iou "${MATCH_IOU:-0.50}" \
  --dedup-iou "${DEDUP_IOU:-0.75}"
