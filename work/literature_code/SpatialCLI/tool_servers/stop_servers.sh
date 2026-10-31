#!/usr/bin/env bash
set -euo pipefail

stop_service() {
  local name="$1"
  local session="spatialcli_tool_${name}"
  if tmux has-session -t "=${session}" 2>/dev/null; then
    tmux kill-session -t "=${session}"
    echo "[stopped] ${name}"
  else
    echo "[not running] ${name}"
  fi
}

stop_service pose
stop_service depth
stop_service segment
stop_service locate
stop_service groundingdino
stop_service locateanything
