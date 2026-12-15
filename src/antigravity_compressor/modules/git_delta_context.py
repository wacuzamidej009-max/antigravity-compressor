"""GitDeltaExtractor: extracts recent git status and compact diff safely (UTF-8)."""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_GIT_DELTA_CACHE: dict[str, tuple[float, int, int, GitDeltaSnapshot]] = {}
_GIT_CACHE_TTL_SECONDS = 1.5


@dataclass(frozen=True)
class GitDeltaSnapshot:
    modified_files: list[str]
    compact_diff: str


class GitDeltaExtractor:
    """Safely queries git status and unified diff with Windows UTF-8 encoding guarantees and mtime cache."""

    def __init__(self, repo_root: Path, max_diff_chars: int = 2000) -> None:
        self.repo_root = repo_root.resolve()
        self.max_diff_chars = max_diff_chars

    def _git_state_mtimes(self) -> tuple[int, int]:
        git_dir = self.repo_root / ".git"
        if not git_dir.exists():
            return (0, 0)
        head_m = 0
        idx_m = 0
        try:
            head_p = git_dir / "HEAD"
            if head_p.is_file():
                head_m = head_p.stat().st_mtime_ns
            idx_p = git_dir / "index"
            if idx_p.is_file():
                idx_m = idx_p.stat().st_mtime_ns
        except OSError:
            pass
        return (head_m, idx_m)

    def _run_git(self, args: list[str], timeout: int = 5) -> str:
        if not (self.repo_root / ".git").exists() or not shutil.which("git"):
            return ""
        try:
            proc = subprocess.run(
                ["git", *args],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            return proc.stdout if proc.returncode == 0 else ""
        except Exception:
            return ""

    def extract(self) -> GitDeltaSnapshot:
        if not (self.repo_root / ".git").exists():
            return GitDeltaSnapshot(modified_files=[], compact_diff="")

        cache_key = str(self.repo_root)
        now = time.monotonic()
        head_m, idx_m = self._git_state_mtimes()
        cached = _GIT_DELTA_CACHE.get(cache_key)
        if cached and (now - cached[0]) < _GIT_CACHE_TTL_SECONDS and cached[1] == head_m and cached[2] == idx_m:
            return cached[3]

        status_out = self._run_git(["status", "--porcelain"])
        modified: list[str] = []
        for line in status_out.splitlines():
            if len(line) >= 4:
                rel = line[3:].strip().strip('"').replace("\\", "/")
                if " -> " in rel:
                    rel = rel.split(" -> ")[-1].strip()
                if rel and rel not in modified:
                    modified.append(rel)

        # Skip spawning a second `git diff` subprocess when working tree has no tracked edits
        diff_out = self._run_git(["diff", "--unified=1", "--no-color"]) if modified else ""
        if len(diff_out) > self.max_diff_chars:
            diff_out = diff_out[: self.max_diff_chars - 24].rstrip() + "\n... [git diff trimmed]"

        snap = GitDeltaSnapshot(modified_files=modified, compact_diff=diff_out.strip())
        _GIT_DELTA_CACHE[cache_key] = (now, head_m, idx_m, snap)
        return snap
