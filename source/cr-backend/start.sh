#!/usr/bin/env bash
# Start cr-backend (login + proxy to cr-ai). Creates the virtualenv and installs dependencies on first run.
# Settings come from .env (see .env.example); variables already set in the environment win.
# If ../cr-frontend/dist exists (npm run build), the web chat is served at http://localhost:${PORT:-8001}/.
set -euo pipefail

cd "$(dirname "$0")"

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

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, httpx, yaml" 2>/dev/null; then
  .venv/bin/pip install -q -r requirements.txt
fi

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8001}"
