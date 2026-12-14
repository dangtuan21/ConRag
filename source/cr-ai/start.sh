#!/usr/bin/env bash
# Start the cr-ai service. Creates the virtualenv and installs dependencies on first run.
# Env vars: PORT (default 8000), plus the settings in app/config.py (CONFLUENCE_BASE_URL, STORE, EMBEDDER, ...).
set -euo pipefail

cd "$(dirname "$0")"

# Load local settings (for example OPENROUTER_API_KEY) from .env if present.
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, httpx, bs4, yaml" 2>/dev/null; then
  .venv/bin/pip install -q -r requirements.txt
fi

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}"
