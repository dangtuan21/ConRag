#!/usr/bin/env bash
# Start the whole ConRAG demo: mock Confluence (:8090), cr-ai (:8000) and cr-backend (:8001),
# which also serves the web chat. Builds the web chat first if it has not been built.
# Logs go to source/.logs/. Ctrl-C stops everything.
#   REBUILD=1 ./start-all.sh     rebuild the web chat
#   NO_MOCK=1 ./start-all.sh     use a real Confluence (set CONFLUENCE_BASE_URL in cr-ai/.env)
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"
LOGS="$ROOT/.logs"
mkdir -p "$LOGS"
pids=()

cleanup() {
  echo
  echo "Stopping..."
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait_for() {  # url name seconds
  local waited=0
  until curl -fsS "$1" >/dev/null 2>&1; do
    if [ "$waited" -ge "$3" ]; then
      echo "Error: $2 did not start. See $LOGS/$2.log" >&2
      exit 1
    fi
    sleep 2
    waited=$((waited + 2))
  done
  echo "$2 is up"
}

if [ ! -f cr-frontend/dist/index.html ] || [ -n "${REBUILD:-}" ]; then
  echo "Building the web chat..."
  (cd cr-frontend && { [ -d node_modules ] || npm install --no-audit --no-fund; } && npm run build) >"$LOGS/frontend-build.log" 2>&1 \
    || { echo "Error: web chat build failed. See $LOGS/frontend-build.log" >&2; exit 1; }
fi

if [ -z "${NO_MOCK:-}" ]; then
  # The mock's pages carry fake https://acme.atlassian.net links; open citations in the mock's page view.
  export CITATION_URL_REWRITE="${CITATION_URL_REWRITE:-https://acme.atlassian.net/wiki=http://localhost:8090/wiki}"
  ../confluence/mock-server/start.sh >"$LOGS/mock-confluence.log" 2>&1 &
  pids+=($!)
  wait_for http://127.0.0.1:8090/sim/events mock-confluence 60
fi

./cr-ai/start.sh >"$LOGS/cr-ai.log" 2>&1 &
pids+=($!)
wait_for http://127.0.0.1:8000/health cr-ai 240

./cr-backend/start.sh >"$LOGS/cr-backend.log" 2>&1 &
pids+=($!)
wait_for http://127.0.0.1:8001/api/health cr-backend 60

echo
echo "ConRAG is running: http://localhost:8001   (sign in as sofia.alvarez@acme.example.com)"
echo "Logs: $LOGS   Ctrl-C to stop."
wait
