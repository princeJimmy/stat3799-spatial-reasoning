#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}:${PYTHONPATH:-}"
exec uvicorn segment_server.server:app --host "${HOST:-0.0.0.0}" --port "${PORT:-9079}"
