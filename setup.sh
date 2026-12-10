#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
WITH_DEPS=0

for arg in "$@"; do
  case "$arg" in
    --with-deps)
      WITH_DEPS=1
      ;;
    -h|--help)
      echo "Usage: ./setup.sh [--with-deps]"
      echo ""
      echo "Creates .venv, installs Python dependencies, and installs Playwright Chromium"
      echo "on macOS and Linux."
      echo "  --with-deps  On Linux, also install OS browser dependencies via sudo/playwright"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required but was not found on PATH." >&2
  exit 1
fi

if ! python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "Error: Python 3.10 or newer is required (found $(python3 --version))." >&2
  exit 1
fi

if [ ! -d "$VENV_DIR" ]; then
  echo "Creating virtual environment in $VENV_DIR..."
  python3 -m venv "$VENV_DIR"
fi

VENV_PYTHON="$VENV_DIR/bin/python3"
VENV_PLAYWRIGHT="$VENV_DIR/bin/playwright"

echo "Installing Python dependencies..."
"$VENV_PYTHON" -m pip install --upgrade pip
"$VENV_PYTHON" -m pip install -r "$SCRIPT_DIR/requirements.txt"

echo "Installing Playwright Chromium browser..."
"$VENV_PLAYWRIGHT" install chromium

if [ "$(uname -s)" = "Linux" ]; then
  if [ "$WITH_DEPS" -eq 1 ]; then
    echo "Installing Linux browser system dependencies..."
    if [ "$(id -u)" -eq 0 ]; then
      "$VENV_PLAYWRIGHT" install-deps chromium
    elif command -v sudo >/dev/null 2>&1; then
      sudo "$VENV_PLAYWRIGHT" install-deps chromium
    else
      echo "Warning: sudo not found; run '$VENV_PLAYWRIGHT install-deps chromium' as root." >&2
    fi
  else
    echo ""
    echo "Linux note: If Chromium fails to start due to missing shared libraries, run:"
    echo "  sudo \"$VENV_PLAYWRIGHT\" install-deps chromium"
    echo "Or re-run: ./setup.sh --with-deps"
  fi
fi

chmod +x "$SCRIPT_DIR/vy_refund.py" "$SCRIPT_DIR/vy_refund.sh" "$SCRIPT_DIR/setup.sh"
echo ""
echo "Setup complete. Run the tool with: ./vy_refund.sh --help"
