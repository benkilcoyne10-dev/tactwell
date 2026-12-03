#!/usr/bin/env bash
# Set up (first run) and start Tactwell on macOS or Linux.
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if [ ! -d .venv ]; then
  echo "Creating .venv"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
if [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  python -m pip install --upgrade pip
  python -m pip install -e ".[dev]"
  touch .venv/.installed
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Made .env from .env.example. Put your ANTHROPIC_API_KEY in it."
fi

if [ ! -f hud/dist/index.html ]; then
  if command -v npm >/dev/null 2>&1; then
    (cd hud && npm ci && npm run build)
  else
    echo "Node.js isn't installed, so the HUD wasn't built. Tactwell still works in the terminal: python -m basil chat"
  fi
fi

python -m basil doctor || true
exec python -m basil serve "$@"
