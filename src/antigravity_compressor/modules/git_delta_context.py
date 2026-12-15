"""GitDeltaExtractor: extracts recent git status and compact diff safely (UTF-8)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GitDeltaSnapshot:
    modified_files: list[str]
    compact_diff: str


class GitDeltaExtractor:
    """Safely queries git status and unified diff with Windows UTF-8 encoding guarantees."""

    def __init__(self, repo_root: Path, max_diff_chars: int = 2000) -> None:
        self.repo_root = repo_root.resolve()
        self.max_diff_chars = max_diff_chars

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
        status_out = self._run_git(["status", "--porcelain"])
        modified: list[str] = []
        for line in status_out.splitlines():
            if len(line) >= 4:
                rel = line[3:].strip().strip('"').replace("\\", "/")
                if " -> " in rel:
                    rel = rel.split(" -> ")[-1].strip()
                if rel and rel not in modified:
                    modified.append(rel)

        diff_out = self._run_git(["diff", "--unified=1", "--no-color"])
        if len(diff_out) > self.max_diff_chars:
            diff_out = diff_out[: self.max_diff_chars - 24].rstrip() + "\n... [git diff trimmed]"

        return GitDeltaSnapshot(modified_files=modified, compact_diff=diff_out.strip())
