"""Builds standalone Windows AntigravityCommander.exe with icon, HiDPI/UAC manifest, PE version info, optional Authenticode signing, and live --self-test."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from generate_windows_assets import generate_all  # noqa: E402


def _find_signtool() -> str | None:
    found = shutil.which("signtool")
    if found:
        return found
    kits = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    if kits.is_dir():
        candidates = sorted(kits.glob("10.*/x64/signtool.exe"), reverse=True)
        if candidates:
            return str(candidates[0])
    return None


def _sign_with_pfx(exe_path: Path, pfx_b64: str, password: str) -> None:
    signtool = _find_signtool()
    if not signtool:
        raise RuntimeError("signtool.exe not found on Windows runner; cannot sign PFX")
    pfx_bytes = base64.b64decode(pfx_b64.strip())
    with tempfile.TemporaryDirectory() as tmp:
        pfx_file = Path(tmp) / "codesign.pfx"
        pfx_file.write_bytes(pfx_bytes)
        try:
            subprocess.run(
                [
                    signtool,
                    "sign",
                    "/f",
                    str(pfx_file),
                    "/p",
                    password,
                    "/fd",
                    "SHA256",
                    "/tr",
                    "http://timestamp.digicert.com",
                    "/td",
                    "SHA256",
                    "/d",
                    "Antigravity Commander Studio",
                    str(exe_path),
                ],
                check=True,
            )
            subprocess.run([signtool, "verify", "/pa", "/v", str(exe_path)], check=True)
            print("AUTHENTICODE_SIGN_OK: verified via signtool /pa with RFC-3161 timestamp")
        finally:
            if pfx_file.exists():
                pfx_file.unlink()


def _sign_self_signed_dev(exe_path: Path, dist_dir: Path) -> None:
    cer_out = dist_dir / "AntigravityCommander-dev.cer"
    ps = (
        "$cert = New-SelfSignedCertificate -Type CodeSigningCert "
        "-Subject 'CN=Antigravity Commander Dev' -CertStoreLocation Cert:\\CurrentUser\\My; "
        f"Export-Certificate -Cert $cert -FilePath '{cer_out}' -Force | Out-Null; "
        f"$res = Set-AuthenticodeSignature -FilePath '{exe_path}' -Certificate $cert -HashAlgorithm SHA256; "
        "Write-Output ('DEV_SELF_SIGN_STATUS=' + $res.Status)"
    )
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Windows AntigravityCommander.exe")
    parser.add_argument("--self-sign", action="store_true", help="Sign with local dev self-signed cert when no PFX secret is set")
    args = parser.parse_args(argv)

    assets = generate_all()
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
        "--icon",
        str(assets["ico"]),
        "--manifest",
        str(assets["manifest"]),
        "--version-file",
        str(assets["version_info"]),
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

    # Optional Authenticode signing on Windows
    if sys.platform == "win32":
        pfx_b64 = os.environ.get("WINDOWS_CERT_PFX_BASE64", "").strip()
        pfx_pass = os.environ.get("WINDOWS_CERT_PASSWORD", "")
        if pfx_b64:
            _sign_with_pfx(exe_path, pfx_b64, pfx_pass)
        elif args.self_sign or os.environ.get("WINDOWS_SELF_SIGN", "") == "1":
            _sign_self_signed_dev(exe_path, dist_dir)
        else:
            print("SIGNING: skipped (no WINDOWS_CERT_PFX_BASE64 secret configured; GitHub SLSA Build Attestation handles release provenance)")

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
