"""Release verification, consumer-side bundle test, ShadowSimulator benchmark, and Qualia evidence capture."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import qualia  # noqa: E402

from antigravity_compressor.app.bundle_exporter import BundleExporter  # noqa: E402
from antigravity_compressor.modules.shadow_simulator import ShadowSimulator  # noqa: E402


def _run_unittest_suite(tests_dir: Path, src_dir: Path) -> tuple[int, int]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src_dir)
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(tests_dir), "-p", "test_*.py"],
        cwd=tests_dir.parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = f"{proc.stdout}\n{proc.stderr}"
    ran = 0
    for line in output.splitlines():
        if line.startswith("Ran ") and " test" in line:
            ran = int(line.split()[1])
            break
    passed = ran if proc.returncode == 0 else 0
    if proc.returncode != 0:
        print(output, file=sys.stderr)
    return passed, ran


async def main() -> None:
    # 1. Verify shell script syntax & launcher compilation
    sh_check = subprocess.run(["bash", "-n", str(ROOT / "install_commander.sh")], check=False)
    assert sh_check.returncode == 0, "install_commander.sh syntax error"
    py_check = subprocess.run(
        [sys.executable, "-m", "py_compile", str(ROOT / "launch_commander.pyw")], check=False
    )
    assert py_check.returncode == 0, "launch_commander.pyw compile error"

    # 2. Run repository unit & integration tests
    tests_passed, tests_total = _run_unittest_suite(ROOT / "tests", ROOT / "src")
    assert tests_total > 0 and tests_passed == tests_total, f"Tests failed: {tests_passed}/{tests_total}"

    # 3. Export Step 5 v32.0 portable bundle and verify SHA-256 manifest
    exporter = BundleExporter(ROOT)
    export_rep = exporter.export_bundle()
    verify_rep = BundleExporter.verify_bundle(Path(export_rep.bundle_path))
    assert verify_rep.ok, f"Bundle verification failed: {verify_rep.errors}"

    # 4. Consumer-side test: unpack the exported ZIP into a fresh directory and run all tests there
    with tempfile.TemporaryDirectory() as tmp:
        unpack_dir = Path(tmp)
        with zipfile.ZipFile(export_rep.bundle_path, "r") as zf:
            zf.extractall(unpack_dir)
        extracted_roots = [p for p in unpack_dir.iterdir() if p.is_dir()]
        assert len(extracted_roots) == 1
        extracted_root = extracted_roots[0]
        bundle_tests_passed, bundle_tests_total = _run_unittest_suite(
            extracted_root / "tests", extracted_root / "src"
        )
        assert (
            bundle_tests_total == tests_total and bundle_tests_passed == bundle_tests_total
        ), f"Extracted bundle tests failed: {bundle_tests_passed}/{bundle_tests_total}"

    # 5. Run ShadowSimulator offline benchmark on this real repository
    bench = ShadowSimulator().run(ROOT)
    bench_records = [
        {
            "scenario": sc.name,
            "raw_tokens": int(sc.raw_tokens),
            "compressed_tokens": int(sc.compressed_tokens),
            "saving_pct": float(sc.saving_pct),
            "anchor_retention_pct": float(sc.anchor_retention_pct),
            "kv_cache_hit": bool(sc.kv_cache_hit),
            "redacted_secrets": int(sc.redacted_secrets),
            "latency_ms": float(sc.latency_ms),
        }
        for sc in bench.scenarios
    ]

    tbl = qualia.table(
        "shadow-benchmark-v32",
        title="ShadowSimulator compression benchmark on v32.0 repository",
        replace_own=True,
    )
    tbl_receipt = await tbl.write(
        bench_records,
        row_ids=[f"v32:{r['scenario']}" for r in bench_records],
    )
    await tbl.flush()

    # 6. Capture scalar release metrics in knowledge graph
    bundle_file_count = int(export_rep.file_count)
    bundle_archive_bytes = int(export_rep.archive_bytes)
    bundle_sha256_verified = bool(verify_rep.ok)
    mean_saving_pct = float(bench.mean_saving_pct)
    min_anchor_retention_pct = float(bench.min_anchor_retention_pct)
    kv_hit_rate_pct = float(bench.kv_hit_rate_pct)
    mean_latency_ms = float(bench.mean_latency_ms)

    r_tests = await qualia.add_evidence(
        "tests_passed",
        description=f"Number of passing tests in antigravity-compressor v32.0 test suite (out of {tests_total})",
    )
    r_btests = await qualia.add_evidence(
        "bundle_tests_passed",
        description="Number of passing tests executed inside the freshly unpacked dist/antigravity-commander-v32.0.0.zip portable bundle",
    )
    r_bfiles = await qualia.add_evidence(
        "bundle_file_count",
        description="Total files packaged and SHA-256 verified inside dist/antigravity-commander-v32.0.0.zip",
    )
    r_bbytes = await qualia.add_evidence(
        "bundle_archive_bytes",
        description="Compressed byte size of dist/antigravity-commander-v32.0.0.zip",
    )
    r_save = await qualia.add_evidence(
        "mean_saving_pct",
        description="Mean token reduction percentage across 4 ShadowSimulator benchmark scenarios on the v32.0 repository",
    )
    r_anchor = await qualia.add_evidence(
        "min_anchor_retention_pct",
        description="Minimum technical anchor retention percentage across all ShadowSimulator benchmark scenarios",
    )
    r_kv = await qualia.add_evidence(
        "kv_hit_rate_pct",
        description="KV-cache static prefix hit rate across the 4 sequential ShadowSimulator benchmark runs",
    )
    r_lat = await qualia.add_evidence(
        "mean_latency_ms",
        description="Mean end-to-end 11-stage pipeline latency in milliseconds across 4 benchmark scenarios",
    )

    print("=== VERIFICATION SUMMARY ===")
    print(f"Repo tests passed   : {tests_passed}/{tests_total}")
    print(f"Bundle tests passed : {bundle_tests_passed}/{bundle_tests_total}")
    print(f"Bundle path         : {export_rep.bundle_path}")
    print(f"Bundle files/bytes  : {bundle_file_count} files, {bundle_archive_bytes:,} bytes, verified={bundle_sha256_verified}")
    print(f"Mean token saving   : {mean_saving_pct:.1f}%")
    print(f"Min anchor retention: {min_anchor_retention_pct:.1f}%")
    print(f"KV-cache hit rate   : {kv_hit_rate_pct:.1f}%")
    print(f"Mean latency        : {mean_latency_ms:.2f} ms")
    print("Bench table receipt :", tbl_receipt)
    print(
        "Evidence claim IDs  :",
        {
            "tests_passed": r_tests.get("claim_id"),
            "bundle_tests_passed": r_btests.get("claim_id"),
            "bundle_file_count": r_bfiles.get("claim_id"),
            "bundle_archive_bytes": r_bbytes.get("claim_id"),
            "mean_saving_pct": r_save.get("claim_id"),
            "min_anchor_retention_pct": r_anchor.get("claim_id"),
            "kv_hit_rate_pct": r_kv.get("claim_id"),
            "mean_latency_ms": r_lat.get("claim_id"),
        },
    )
    for row in bench_records:
        print("  Scenario:", row)


if __name__ == "__main__":
    asyncio.run(main())
