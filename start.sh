#!/usr/bin/env bash
# Set up (first run) and start Tactwell on macOS or Linux.
set -euo pipefail
cd "$(dirname "$0")"

# Tactwell needs Python 3.10 or newer. Plain python3 only last: on a Mac it is often Apple's 3.9, or only a prompt
# to install the developer tools. A Python without ensurepip can't make a .venv (Debian's python3.X-venv).
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for name in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$name" >/dev/null 2>&1 && "$name" -c 'import venv, ensurepip' >/dev/null 2>&1; then PY="$name"; break; fi
  done
  PY="${PY:-python3}"
fi
py_version() { "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null; }
too_old() { case "$1" in 3.[0-9]|2.*|"") return 0 ;; esac; return 1; }  # too_old VERSION: empty = it didn't run
if [ -d .venv ] && too_old "$(py_version .venv/bin/python)"; then
  echo "The .venv folder holds a Python older than 3.10, or one that no longer runs. Delete the .venv folder and run ./start.sh again." >&2
  exit 1
fi
if [ ! -d .venv ]; then
  have="$(py_version "$PY")" || have=""
  if too_old "$have"; then
    if [ -n "$have" ]; then have="is Python $have"; else have="did not run"; fi
    echo "Tactwell needs Python 3.10 or newer, and $PY $have. Install Python 3.12 or newer (python.org), then run ./start.sh again." >&2
    exit 1
  fi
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
    # set -e would end the whole start here; without the dashboard Tactwell still runs, as with no npm at all
    (cd hud && npm ci && npm run build) ||
      echo "The dashboard could not be built (npm failed; no internet?). Tactwell still works in the terminal: python -m basil chat"
  else
    echo "Node.js isn't installed, so the HUD wasn't built. Tactwell still works in the terminal: python -m basil chat"
  fi
fi

python -m basil doctor || true
exec python -m basil serve "$@"
