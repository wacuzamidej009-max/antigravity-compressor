"""Builds standalone Windows AntigravityCommander.exe via PyInstaller and runs --self-test."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    entry = REPO_ROOT / "launch_studio.pyw"
    dist_dir = REPO_ROOT / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "AntigravityCommander",
        "--paths",
        str(REPO_ROOT / "src"),
        "--hidden-import",
        "tkinter",
        "--hidden-import",
        "tkinter.filedialog",
        "--hidden-import",
        "antigravity_compressor.app.commander_gui",
        "--hidden-import",
        "antigravity_compressor.app.web_studio",
        str(entry),
    ]
    print("Building executable:", " ".join(cmd))
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)

    exe_name = "AntigravityCommander.exe" if sys.platform == "win32" else "AntigravityCommander"
    exe_path = dist_dir / exe_name
    if not exe_path.is_file():
        raise FileNotFoundError(f"Expected built executable missing: {exe_path}")

    selftest_json = dist_dir / "exe_selftest.json"
    if selftest_json.exists():
        selftest_json.unlink()

    print(f"Running self-test on {exe_path} ({exe_path.stat().st_size:,} bytes)...")
    subprocess.run(
        [str(exe_path), "--self-test", "--self-test-out", str(selftest_json)],
        cwd=REPO_ROOT,
        check=True,
        timeout=60,
    )
    if not selftest_json.is_file():
        raise RuntimeError("Self-test did not produce exe_selftest.json")
    data = json.loads(selftest_json.read_text(encoding="utf-8"))
    assert data.get("status") == "ok", f"Unexpected self-test result: {data}"
    print("EXE_SELF_TEST_VERIFIED:", data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
