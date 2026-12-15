"""One-click Windows/cross-platform launcher for Antigravity Commander v32.0 (no console window on Windows)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from antigravity_compressor.app.commander_gui import launch_commander  # noqa: E402
from antigravity_compressor.app.orchestrator import AppOrchestrator  # noqa: E402

if __name__ == "__main__":
    launch_commander(backend=AppOrchestrator())
