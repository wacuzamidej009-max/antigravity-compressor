"""BackgroundIndexerHook: installs/uninstalls non-blocking Git hooks for SymbolGraph."""

from __future__ import annotations

import os
import stat
from pathlib import Path

_HOOK_MARKER = "# ANTIGRAVITY-COMPRESSOR-HOOK"
_MANAGED_HOOKS = ("post-commit", "post-checkout", "post-merge")


class BackgroundIndexerHook:
    """Installs non-blocking Git hooks to keep SymbolGraph fresh after commits/checkouts."""

    def __init__(self, repo_root: Path, indexer_cmd: str = "ag-compress index --quiet") -> None:
        self.repo_root = repo_root.resolve()
        self.hooks_dir = self.repo_root / ".git" / "hooks"
        self.indexer_cmd = indexer_cmd

    def _build_snippet(self) -> str:
        return (
            f"\n{_HOOK_MARKER}-START\n"
            f"({self.indexer_cmd} >/dev/null 2>&1 &)\n"
            f"{_HOOK_MARKER}-END\n"
        )

    def install(self) -> list[str]:
        if not (self.repo_root / ".git").exists():
            return []
        self.hooks_dir.mkdir(parents=True, exist_ok=True)
        installed: list[str] = []
        snippet = self._build_snippet()
        for hook_name in _MANAGED_HOOKS:
            hook_path = self.hooks_dir / hook_name
            if hook_path.is_file():
                existing = hook_path.read_text(encoding="utf-8", errors="replace")
                if _HOOK_MARKER in existing:
                    installed.append(hook_name)
                    continue
                content = existing.rstrip() + "\n" + snippet
            else:
                content = "#!/bin/sh\n" + snippet
            hook_path.write_text(content, encoding="utf-8")
            if os.name != "nt":
                mode = hook_path.stat().st_mode
                hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            installed.append(hook_name)
        return installed

    def uninstall(self) -> list[str]:
        removed: list[str] = []
        if not self.hooks_dir.is_dir():
            return removed
        for hook_name in _MANAGED_HOOKS:
            hook_path = self.hooks_dir / hook_name
            if not hook_path.is_file():
                continue
            text = hook_path.read_text(encoding="utf-8", errors="replace")
            if _HOOK_MARKER not in text:
                continue
            lines = text.splitlines()
            cleaned: list[str] = []
            inside = False
            for ln in lines:
                if ln.strip() == f"{_HOOK_MARKER}-START":
                    inside = True
                    continue
                if ln.strip() == f"{_HOOK_MARKER}-END":
                    inside = False
                    continue
                if not inside:
                    cleaned.append(ln)
            body = "\n".join(cleaned).strip()
            if not body or body == "#!/bin/sh":
                hook_path.unlink()
            else:
                hook_path.write_text(body + "\n", encoding="utf-8")
            removed.append(hook_name)
        return removed

    def status(self) -> dict[str, bool]:
        result: dict[str, bool] = {}
        for hook_name in _MANAGED_HOOKS:
            hook_path = self.hooks_dir / hook_name
            installed = False
            if hook_path.is_file():
                installed = _HOOK_MARKER in hook_path.read_text(encoding="utf-8", errors="replace")
            result[hook_name] = installed
        return result
