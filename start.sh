#!/usr/bin/env bash
# CDCI-ST Simulation Lab launcher (macOS / Linux). No dependencies.
set -e
cd "$(dirname "$0")"
export ANANKOS_PORT="${ANANKOS_PORT:-47811}"
export ANANKOS_OPEN=1
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "[ERROR] Python 3 not found. Install it from https://www.python.org/downloads/"
  exit 1
fi
echo "CDCI-ST Simulation Lab -> http://127.0.0.1:${ANANKOS_PORT}  (Ctrl+C to stop)"
exec "$PY" -m simlab
