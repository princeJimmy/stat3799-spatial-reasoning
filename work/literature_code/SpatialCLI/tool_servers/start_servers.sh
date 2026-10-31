#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GPU_COUNT="${GPU_COUNT:-2}"
GPUS="${GPUS:-0,1}"
LOG_DIR="${LOG_DIR:-${ROOT}/logs}"
WAIT_TIMEOUT="${WAIT_TIMEOUT:-900}"

LA_PORT="${LA_PORT:-9018}"
DINO_PORT="${DINO_PORT:-9089}"
LOCATE_PORT="${LOCATE_PORT:-9028}"
DEPTH_PORT="${DEPTH_PORT:-9059}"
SEGMENT_PORT="${SEGMENT_PORT:-9079}"
POSE_PORT="${POSE_PORT:-9099}"

IFS=',' read -r -a GPU_LIST <<< "${GPUS}"
for index in "${!GPU_LIST[@]}"; do
  GPU_LIST[${index}]="${GPU_LIST[${index}]//[[:space:]]/}"
done

case "${GPU_COUNT}" in
  2)
    [[ "${#GPU_LIST[@]}" -ge 2 ]] || { echo "GPU_COUNT=2 requires GPUS=gpu0,gpu1" >&2; exit 2; }
    LA_GPU="${LA_GPU:-${GPU_LIST[0]}}"
    DINO_GPU="${DINO_GPU:-${GPU_LIST[1]}}"
    SEGMENT_GPU="${SEGMENT_GPU:-${GPU_LIST[1]}}"
    DEPTH_GPU="${DEPTH_GPU:-${GPU_LIST[1]}}"
    POSE_GPU="${POSE_GPU:-${GPU_LIST[1]}}"
    ;;
  4)
    [[ "${#GPU_LIST[@]}" -ge 4 ]] || { echo "GPU_COUNT=4 requires GPUS=gpu0,gpu1,gpu2,gpu3" >&2; exit 2; }
    LA_GPU="${LA_GPU:-${GPU_LIST[0]}}"
    DINO_GPU="${DINO_GPU:-${GPU_LIST[1]}}"
    SEGMENT_GPU="${SEGMENT_GPU:-${GPU_LIST[1]}}"
    DEPTH_GPU="${DEPTH_GPU:-${GPU_LIST[2]}}"
    POSE_GPU="${POSE_GPU:-${GPU_LIST[3]}}"
    ;;
  *)
    echo "GPU_COUNT must be 2 or 4" >&2
    exit 2
    ;;
esac

mkdir -p "${LOG_DIR}"

start_service() {
  local name="$1"
  local directory="$2"
  local port="$3"
  local gpu="$4"
  local script="$5"
  local session="spatialcli_tool_${name}"
  local log_file="${LOG_DIR}/${name}.log"

  if tmux has-session -t "=${session}" 2>/dev/null; then
    echo "[already running] ${name} session=${session}"
    return
  fi
  if ss -ltn "sport = :${port}" | tail -n +2 | grep -q .; then
    echo "Port ${port} is already in use; stop the existing service first." >&2
    exit 1
  fi

  local tmux_args=(new-session -d -s "${session}" -c "${ROOT}/${directory}")
  tmux_args+=(-e "CUDA_VISIBLE_DEVICES=${gpu}" -e "PORT=${port}")
  local variable
  for variable in \
    LOCATEANYTHING_ROOT MODEL GROUNDINGDINO_REPO GROUNDINGDINO_MODEL_DIR \
    SAM3_REPO SAM3_CHECKPOINT CHECKPOINT DA3_REPO MODEL_DIR \
    VGGT_REPO VGGT_CHECKPOINT DA3_MODEL_DIR ORIENT_REPO ORIENT_CHECKPOINT \
    CAMERA_BACKEND LOCATE_URL DINO_URL TRANSFORMERS_OFFLINE HF_HUB_OFFLINE; do
    if [[ -v "${variable}" ]]; then
      tmux_args+=(-e "${variable}=${!variable}")
    fi
  done
  tmux "${tmux_args[@]}" "bash '${script}' >> '${log_file}' 2>&1"
  echo "[started] ${name} gpu=${gpu:-cpu} port=${port} session=${session}"
}

wait_for_health() {
  local name="$1"
  local port="$2"
  local session="spatialcli_tool_${name}"
  local deadline=$((SECONDS + WAIT_TIMEOUT))
  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 2 "http://127.0.0.1:${port}/health" >/dev/null 2>&1; then
      echo "[healthy] ${name} :${port}"
      return
    fi
    if ! tmux has-session -t "=${session}" 2>/dev/null; then
      echo "${name} exited during startup; see ${LOG_DIR}/${name}.log" >&2
      tail -n 40 "${LOG_DIR}/${name}.log" >&2 || true
      exit 1
    fi
    sleep 2
  done
  echo "Timed out waiting for ${name} on port ${port}; see ${LOG_DIR}/${name}.log" >&2
  exit 1
}

start_service locateanything locate "${LA_PORT}" "${LA_GPU}" start_locateanything.sh
wait_for_health locateanything "${LA_PORT}"
start_service groundingdino locate "${DINO_PORT}" "${DINO_GPU}" start_groundingdino.sh
wait_for_health groundingdino "${DINO_PORT}"

export LOCATE_URL="http://127.0.0.1:${LA_PORT}/v1/grounding/locate"
export DINO_URL="http://127.0.0.1:${DINO_PORT}/v1/grounding/locate"
start_service locate locate "${LOCATE_PORT}" "" start_fusion.sh
wait_for_health locate "${LOCATE_PORT}"

start_service segment segment "${SEGMENT_PORT}" "${SEGMENT_GPU}" start.sh
wait_for_health segment "${SEGMENT_PORT}"
start_service depth depth "${DEPTH_PORT}" "${DEPTH_GPU}" start.sh
wait_for_health depth "${DEPTH_PORT}"

export LOCATE_URL="http://127.0.0.1:${LOCATE_PORT}/v1/grounding/locate"
export CAMERA_BACKEND="${CAMERA_BACKEND:-vggt}"
start_service pose pose "${POSE_PORT}" "${POSE_GPU}" start.sh
wait_for_health pose "${POSE_PORT}"

cat <<EOF
SpatialCLI tool servers are ready (${GPU_COUNT}-GPU topology):
  query_locate  http://127.0.0.1:${LOCATE_PORT}/v1/grounding/locate
  query_segment http://127.0.0.1:${SEGMENT_PORT}/v1/segment
  query_depth   http://127.0.0.1:${DEPTH_PORT}/v1/depth/metric-points
  query_pose    http://127.0.0.1:${POSE_PORT}/v1/pose

GPU placement:
  LocateAnything=${LA_GPU}, GroundingDINO=${DINO_GPU}, Segment=${SEGMENT_GPU}, Depth=${DEPTH_GPU}, Pose=${POSE_GPU}
EOF
