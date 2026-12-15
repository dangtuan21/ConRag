#!/usr/bin/env bash
# Start the cr-ai service. Creates the virtualenv and installs dependencies on first run.
# Env vars: PORT (default 8000), plus the settings in app/config.py (CONFLUENCE_BASE_URL, STORE, EMBEDDER, ...).
# Variables already set in the environment win over the values in .env.
# When STORE=opensearch and OPENSEARCH_URL (default http://localhost:9200) is local, this also
# starts Docker Desktop if needed (macOS), runs `docker compose up -d opensearch` and waits until
# the cluster is healthy before starting the API.
set -euo pipefail

cd "$(dirname "$0")"

# Load local settings (for example OPENROUTER_API_KEY) from .env if present,
# without overriding variables that were set explicitly in the environment.
if [ -f .env ]; then
  _keep=()
  while IFS= read -r _key; do
    if [ -n "${!_key+x}" ]; then
      _keep+=("$_key=${!_key}")
    fi
  done < <(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\2/p' .env)
  set -a
  . ./.env
  set +a
  for _kv in ${_keep[@]+"${_keep[@]}"}; do
    export "$_kv"
  done
  unset _keep _key _kv
fi

# Start the local OpenSearch container when the app is configured to use it.
start_opensearch() {
  local url="${OPENSEARCH_URL:-http://localhost:9200}"
  case "$url" in
    http://localhost*|https://localhost*|http://127.0.0.1*|https://127.0.0.1*) ;;
    *) return 0 ;;  # remote cluster: nothing to start here
  esac

  if ! command -v docker >/dev/null 2>&1; then
    echo "Error: Docker is required for STORE=opensearch; install Docker Desktop or set STORE=memory." >&2
    exit 1
  fi

  if ! docker info >/dev/null 2>&1; then
    if [ "$(uname -s)" = "Darwin" ]; then
      echo "Starting Docker Desktop..."
      open -a Docker || true
      local waited=0
      until docker info >/dev/null 2>&1; do
        if [ "$waited" -ge 90 ]; then
          echo "Error: Docker is not running. Start Docker Desktop, or set STORE=memory in .env." >&2
          exit 1
        fi
        sleep 3
        waited=$((waited + 3))
      done
    else
      echo "Error: Docker is not running. Start Docker Desktop, or set STORE=memory in .env." >&2
      exit 1
    fi
  fi

  if ! docker compose up -d opensearch >/dev/null 2>&1; then
    echo "Error: 'docker compose up -d opensearch' failed. Run it by hand to see why." >&2
    exit 1
  fi

  printf "Waiting for OpenSearch at %s " "$url"
  local waited=0 health
  while :; do
    health="$(curl -fsS "$url/_cluster/health" 2>/dev/null || true)"
    if printf '%s' "$health" | grep -Eq '"status":"(green|yellow)"'; then
      break
    fi
    if [ "$waited" -ge 120 ]; then
      echo
      echo "Error: OpenSearch did not become healthy within 120s. Check: docker compose logs opensearch" >&2
      exit 1
    fi
    printf "."
    sleep 3
    waited=$((waited + 3))
  done
  echo
  echo "OpenSearch ready at $url"
}

if [ "${STORE:-}" = "opensearch" ]; then
  start_opensearch
fi

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, httpx, bs4, yaml" 2>/dev/null; then
  .venv/bin/pip install -q -r requirements.txt
fi

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}"
