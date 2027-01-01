#!/usr/bin/env bash
# Starts the API (port 8000) and the web UI (port 3000). Ctrl+C stops both.
#
#   ./dev.sh          light: runs the built app. Use this normally.
#   ./dev.sh --edit   reloads when code changes, but needs several times the memory.
set -euo pipefail
cd "$(dirname "$0")"

# A hard memory limit, where systemd allows it: if something goes wrong, the app gets stopped
# instead of the whole computer.
if [ -z "${JOBPILOT_CAPPED:-}" ] && systemd-run --user --scope -q true 2>/dev/null; then
  export JOBPILOT_CAPPED=1
  exec systemd-run --user --scope -q -p MemoryMax=900M -p MemorySwapMax=200M "./$(basename "$0")" "$@"
fi

[ -x .venv/bin/uvicorn ] || { echo "Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -d web/node_modules ] || { echo "Run: (cd web && npm ci)"; exit 1; }
export NEXT_TELEMETRY_DISABLED=1
for port in 3000 8000; do
  if (echo > "/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "Port $port is already in use. JobPilot may already be running: http://localhost:3000"
    exit 1
  fi
done

if [ "${1:-}" = "--edit" ]; then
  api=(--reload --reload-dir jobpilot)
  web=dev
else
  api=()
  web=start
  # Build on the first run, and again only when the web code has changed.
  built=web/.next/BUILD_ID
  if [ ! -f "$built" ] || [ -n "$(find web -path web/node_modules -prune -o -path web/.next -prune -o \
      -path web/e2e -prune -o -path web/test-results -prune -o -name .next-build.log -prune -o -type f ! -name next-env.d.ts -newer "$built" -print -quit)" ]; then
    echo "Building the web UI (only needed after changes)..."
    (cd web && node_modules/.bin/next build > .next-build.log 2>&1) || { cat web/.next-build.log; exit 1; }
    touch "$built"
  fi
fi

trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
.venv/bin/uvicorn jobpilot.api.main:app --host 127.0.0.1 --port 8000 "${api[@]}" &
(cd web && exec node_modules/.bin/next "$web" --hostname 127.0.0.1 --port 3000) &
wait -n # if either one dies, stop the other
