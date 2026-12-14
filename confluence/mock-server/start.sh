#!/usr/bin/env bash
# Start the mock Confluence server. Creates the virtualenv and installs dependencies on first run.
# Optional env vars: PORT (default 8090), MOCK_API_TOKEN, WEBHOOK_URL, CONFLUENCE_DATA_DIR.
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, httpx" 2>/dev/null; then
  .venv/bin/pip install -q -r requirements.txt
fi

exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port "${PORT:-8090}"
