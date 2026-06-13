#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
VENV=.venv

# 1) Create venv if missing
if [ ! -x "$VENV/bin/python" ]; then
  echo ">> creating virtualenv ..."
  "$PY" -m venv "$VENV"
fi

# 2) Ensure dependencies are actually present (don't trust dir existence).
#    Check for uvicorn specifically; (re)install if anything is missing.
if ! "$VENV/bin/python" -c "import uvicorn, fastapi, pydantic_settings, aiosqlite" 2>/dev/null; then
  echo ">> installing dependencies ..."
  "$VENV/bin/pip" install --upgrade pip
  "$VENV/bin/pip" install -r requirements.txt
fi

# 3) First-run .env (pydantic-settings reads ./.env itself, so we don't export it).
[ -f .env ] || { cp .env.example .env; echo ">> created .env (edit RELAY_ADMIN_KEY!)"; }

# 4) Read ONLY host/port safely (values with spaces in .env must not break this).
get_env() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'; }
HOST="${RELAY_HOST:-$(get_env RELAY_HOST)}"; HOST="${HOST:-0.0.0.0}"
PORT="${RELAY_PORT:-$(get_env RELAY_PORT)}"; PORT="${PORT:-8000}"

echo ">> Model Router -> http://${HOST}:${PORT}  (console at /)"
exec "$VENV/bin/uvicorn" model_router.main:app --host "$HOST" --port "$PORT"
