"""CommandWrapper: CLI `ag-compress wrap -- <cmd>` failure catcher with safe path resolution."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .tool_interceptor import ToolOutputInterceptor

_TB_FILE_RE = re.compile(r'File "([^"]+)", line (\d+)|([\w./\\-]+\.py):(\d+):?')


@dataclass(frozen=True)
class WrapExecutionResult:
    returncode: int
    raw_chars: int
    fix_packet: str
    traceback_files: list[str]
    copied_to_clipboard: bool


class CommandWrapper:
    """Runs any CLI command and builds a compact fix packet automatically on failure."""

    def __init__(
        self,
        repo_root: Path,
        max_summary_lines: int = 15,
        auto_copy_clipboard: bool = True,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.interceptor = ToolOutputInterceptor(max_summary_lines=max_summary_lines)
        self.auto_copy_clipboard = auto_copy_clipboard

    def _extract_repo_files(self, text: str) -> list[str]:
        found: list[str] = []
        for f1, l1, f2, l2 in _TB_FILE_RE.findall(text):
            raw_path = f1 or f2
            line_no = l1 or l2
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = (self.repo_root / candidate).resolve()
            else:
                candidate = candidate.resolve()
            if candidate.is_relative_to(self.repo_root) and candidate.is_file():
                rel = candidate.relative_to(self.repo_root).as_posix()
                ref = f"{rel}:{line_no}"
                if ref not in found:
                    found.append(ref)
        return found[:6]

    @staticmethod
    def _copy_clipboard(text: str) -> bool:
        cmd: list[str] | None = None
        if sys.platform.startswith("win") and shutil.which("clip"):
            cmd = ["clip"]
        elif sys.platform == "darwin" and shutil.which("pbcopy"):
            cmd = ["pbcopy"]
        elif shutil.which("xclip"):
            cmd = ["xclip", "-selection", "clipboard"]
        elif shutil.which("xsel"):
            cmd = ["xsel", "--clipboard", "--input"]
        elif shutil.which("wl-copy"):
            cmd = ["wl-copy"]
        if not cmd:
            return False
        try:
            subprocess.run(cmd, input=text, text=True, encoding="utf-8", errors="replace", check=True)
            return True
        except Exception:
            return False

    def run_wrapped(self, cmd: list[str], timeout: int = 120) -> WrapExecutionResult:
        res = self.interceptor.run(cmd, cwd=self.repo_root, timeout=timeout)
        if res.returncode == 0:
            return WrapExecutionResult(
                returncode=0,
                raw_chars=res.raw_chars,
                fix_packet="",
                traceback_files=[],
                copied_to_clipboard=False,
            )

        tb_refs = self._extract_repo_files(res.compact_output)
        refs_line = ", ".join(tb_refs) if tb_refs else "none"
        packet = (
            "[WRAP_FIX_PACKET]\n"
            f"command: {res.command}\n"
            f"exit_code: {res.returncode}\n"
            f"target_refs: {refs_line}\n\n"
            f"{res.compact_output}\n\n"
            "[TASK_SPEC]\n"
            '{"goal": "Fix command failure with minimal SEARCH/REPLACE patch", '
            '"constraints": ["Keep existing public API"]}'
        )
        copied = self._copy_clipboard(packet) if self.auto_copy_clipboard else False
        return WrapExecutionResult(
            returncode=res.returncode,
            raw_chars=res.raw_chars,
            fix_packet=packet,
            traceback_files=tb_refs,
            copied_to_clipboard=copied,
        )
