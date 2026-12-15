#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "=== Antigravity Commander v32.0 — Linux/macOS Installer ==="

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "[ERROR] python3 (3.12+) not found." >&2
    exit 1
fi

"$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3, 12), f"Need Python 3.12+, got {sys.version}"; print("Python OK:", sys.version.split()[0])'

if [ ! -d "$ROOT_DIR/.venv" ]; then
    "$PYTHON_BIN" -m venv "$ROOT_DIR/.venv"
fi

VENV_PY="$ROOT_DIR/.venv/bin/python"
"$VENV_PY" -m pip install --no-build-isolation --no-deps -e "$ROOT_DIR" >/dev/null 2>&1 || true

PYTHONPATH="$ROOT_DIR/src" "$VENV_PY" -m antigravity_compressor.cli doctor

echo ""
echo "Installation complete."
echo "Launch GUI: PYTHONPATH=\"$ROOT_DIR/src\" \"$VENV_PY\" \"$ROOT_DIR/launch_commander.pyw\""
echo "Run CLI   : PYTHONPATH=\"$ROOT_DIR/src\" \"$VENV_PY\" -m antigravity_compressor.cli --help"
