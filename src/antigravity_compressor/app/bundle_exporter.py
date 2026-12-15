"""Step 5 (v32.0) BundleExporter: packages Antigravity Commander into a verifiable portable archive."""

from __future__ import annotations

import hashlib
import json
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__

_BUNDLE_ROOT_FILES: tuple[str, ...] = (
    "pyproject.toml",
    "launch_studio.pyw",
    "launch_commander.pyw",
    "install_commander.bat",
    "install_commander.sh",
    "README.md",
    "WINDOWS_QUICKSTART.md",
    ".antigravityrules",
)

_BUNDLE_DIRS: tuple[str, ...] = (
    "src",
    "config",
    "assets",
    ".antigravity/skills",
    ".github/workflows",
    "tests",
)

_EXCLUDED_PARTS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".venv",
    "venv",
    "dist",
    "build",
    ".bg-logs",
}

_EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".tmp"}


@dataclass(frozen=True)
class BundleExportReport:
    bundle_path: str
    version: str
    file_count: int
    total_raw_bytes: int
    archive_bytes: int
    manifest_sha256: str


@dataclass(frozen=True)
class BundleVerifyReport:
    ok: bool
    version: str
    verified_files: int
    errors: list[str] = field(default_factory=list)


class BundleExporter:
    """Builds and cryptographically verifies a portable zip bundle with SHA-256 MANIFEST.json."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root.resolve()

    @staticmethod
    def _sha256_bytes(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _collect_files(self, include_tests: bool = True) -> list[tuple[Path, str]]:
        files: list[tuple[Path, str]] = []
        seen: set[str] = set()

        for fname in _BUNDLE_ROOT_FILES:
            p = self.repo_root / fname
            if p.is_file():
                rel = p.relative_to(self.repo_root).as_posix()
                files.append((p, rel))
                seen.add(rel)

        dirs = _BUNDLE_DIRS if include_tests else tuple(d for d in _BUNDLE_DIRS if d != "tests")
        for rel_dir in dirs:
            base = self.repo_root / rel_dir
            if not base.is_dir():
                continue
            for p in sorted(base.rglob("*")):
                if any(part in _EXCLUDED_PARTS for part in p.parts):
                    continue
                if not p.is_file() or p.suffix.lower() in _EXCLUDED_SUFFIXES:
                    continue
                rel = p.relative_to(self.repo_root).as_posix()
                if rel not in seen:
                    files.append((p, rel))
                    seen.add(rel)

        files.sort(key=lambda item: item[1])
        return files

    def export_bundle(
        self,
        output_path: Path | None = None,
        include_tests: bool = True,
    ) -> BundleExportReport:
        default_out = self.repo_root / "dist" / f"antigravity-commander-v{__version__}.zip"
        target = (output_path or default_out).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)

        collected = self._collect_files(include_tests=include_tests)
        manifest_entries: list[dict[str, object]] = []
        total_raw = 0
        arc_prefix = f"antigravity-commander-v{__version__}"

        with zipfile.ZipFile(target, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for abs_path, rel_path in collected:
                data = abs_path.read_bytes()
                total_raw += len(data)
                digest = self._sha256_bytes(data)
                arc_name = f"{arc_prefix}/{rel_path}"
                zf.writestr(arc_name, data)
                manifest_entries.append(
                    {
                        "path": rel_path,
                        "bytes": len(data),
                        "sha256": digest,
                    }
                )

            manifest = {
                "product": "antigravity-commander",
                "version": __version__,
                "built_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "file_count": len(manifest_entries),
                "total_raw_bytes": total_raw,
                "files": manifest_entries,
            }
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
            zf.writestr(f"{arc_prefix}/MANIFEST.json", manifest_bytes)

        return BundleExportReport(
            bundle_path=str(target),
            version=__version__,
            file_count=len(manifest_entries),
            total_raw_bytes=total_raw,
            archive_bytes=target.stat().st_size,
            manifest_sha256=self._sha256_bytes(manifest_bytes),
        )

    @classmethod
    def verify_bundle(cls, bundle_path: Path) -> BundleVerifyReport:
        errors: list[str] = []
        verified = 0
        version = "unknown"

        if not bundle_path.is_file():
            return BundleVerifyReport(False, version, 0, [f"Bundle not found: {bundle_path}"])

        with zipfile.ZipFile(bundle_path, mode="r") as zf:
            names = zf.namelist()
            manifest_name = next((n for n in names if n.endswith("/MANIFEST.json") or n == "MANIFEST.json"), None)
            if not manifest_name:
                return BundleVerifyReport(False, version, 0, ["MANIFEST.json missing in archive"])

            prefix = manifest_name[: -len("MANIFEST.json")]
            manifest = json.loads(zf.read(manifest_name).decode("utf-8"))
            version = str(manifest.get("version", "unknown"))

            for entry in manifest.get("files") or []:
                rel = str(entry["path"])
                expected_sha = str(entry["sha256"])
                arc_name = f"{prefix}{rel}"
                if arc_name not in names:
                    errors.append(f"Missing archived file: {rel}")
                    continue
                actual_sha = cls._sha256_bytes(zf.read(arc_name))
                if actual_sha != expected_sha:
                    errors.append(f"SHA-256 mismatch for {rel}")
                else:
                    verified += 1

        return BundleVerifyReport(
            ok=len(errors) == 0 and verified > 0,
            version=version,
            verified_files=verified,
            errors=errors,
        )
