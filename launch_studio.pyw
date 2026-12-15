"""Standalone desktop entrypoint for Antigravity Commander Studio (used by Windows .exe & 1-click launch)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    ROOT = Path(__file__).resolve().parent
    SRC = ROOT / "src"
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))

from antigravity_compressor.app.web_studio import launch_web_studio, run_studio_self_test  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Antigravity Commander Studio")
    parser.add_argument("--port", type=int, default=0, help="Local HTTP port (0 = auto free port)")
    parser.add_argument("--no-browser", action="store_true", help="Run HTTP server without opening window")
    parser.add_argument("--classic", action="store_true", help="Launch classic Tkinter desktop UI")
    parser.add_argument("--self-test", action="store_true", help="Run headless verification and exit")
    parser.add_argument("--self-test-out", default=None, help="Write JSON self-test result to file")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_studio_self_test(out_file=args.self_test_out)

    if args.classic:
        from antigravity_compressor.app.commander_gui import launch_commander
        from antigravity_compressor.app.orchestrator import AppOrchestrator

        launch_commander(backend=AppOrchestrator())
        return 0

    launch_web_studio(port=args.port, open_window=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
