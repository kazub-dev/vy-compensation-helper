#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$SCRIPT_DIR/.venv/bin/python3"

if [ ! -x "$VENV_PYTHON" ]; then
  echo "Virtual environment not found at $SCRIPT_DIR/.venv." >&2
  echo "Run ./setup.sh first to install dependencies and Chromium." >&2
  exit 1
fi

exec "$VENV_PYTHON" "$SCRIPT_DIR/vy_refund.py" "$@"
