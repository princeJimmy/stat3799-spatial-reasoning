#!/usr/bin/env bash
set -euo pipefail

LOCATE_PORT="${LOCATE_PORT:-9028}"
LA_PORT="${LA_PORT:-9018}"
DINO_PORT="${DINO_PORT:-9089}"
DEPTH_PORT="${DEPTH_PORT:-9059}"
SEGMENT_PORT="${SEGMENT_PORT:-9079}"
POSE_PORT="${POSE_PORT:-9099}"

health() {
  local name="$1"
  local port="$2"
  local code
  code="$(curl -sS --max-time 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${port}/health" 2>/dev/null || true)"
  if [[ "${code}" == "200" ]]; then
    echo "${name} :${port} healthy"
  else
    echo "${name} :${port} unavailable"
  fi
}

health LOCATE_ANYTHING "${LA_PORT}"
health GROUNDING_DINO "${DINO_PORT}"
health LOCATE_FUSION "${LOCATE_PORT}"
health SEGMENT "${SEGMENT_PORT}"
health DEPTH "${DEPTH_PORT}"
health POSE "${POSE_PORT}"
