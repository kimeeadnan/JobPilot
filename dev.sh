#!/usr/bin/env bash
# Starts the API (port 8000) and the web UI (port 3000). Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")"

[ -x .venv/bin/uvicorn ] || { echo "Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -d web/node_modules ] || { echo "Run: (cd web && npm ci)"; exit 1; }

trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
.venv/bin/uvicorn jobpilot.api.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir jobpilot &
(cd web && exec node_modules/.bin/next dev --hostname 127.0.0.1 --port 3000) &
wait -n # if either one dies, stop the other
