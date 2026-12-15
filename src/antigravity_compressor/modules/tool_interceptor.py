"""ToolOutputInterceptor: compresses verbose pytest/ruff/mypy/git/grep output."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_PYTEST_FAIL_RE = re.compile(r"^(FAILED\s+.+|ERROR\s+.+|E\s+.+|[\w./\\-]+\.py:\d+:.+)$")
_LINT_RE = re.compile(r"^[\w./\\-]+\.(?:py|ts|tsx|js|go|rs):\d+(?::\d+)?:\s+.+$")


@dataclass(frozen=True)
class InterceptedToolResult:
    command: str
    returncode: int
    raw_chars: int
    compact_output: str

    @property
    def saved_pct(self) -> float:
        if self.raw_chars == 0:
            return 0.0
        return max(0.0, round((1.0 - len(self.compact_output) / self.raw_chars) * 100.0, 1))


class ToolOutputInterceptor:
    """Reduces 500-line pytest/ruff/mypy/git/grep outputs to 10-15 high-signal lines."""

    def __init__(self, max_summary_lines: int = 15, deduplicate_errors: bool = True) -> None:
        self.max_summary_lines = max_summary_lines
        self.deduplicate_errors = deduplicate_errors

    def compress_output(self, command: str, raw_output: str) -> str:
        clean = _ANSI_RE.sub("", raw_output).replace("\r\n", "\n")
        lines = [ln.rstrip() for ln in clean.splitlines() if ln.strip()]
        cmd_lower = command.lower()
        selected: list[str] = []
        seen: set[str] = set()

        def _push(line: str) -> None:
            key = line.strip()
            if self.deduplicate_errors and key in seen:
                return
            seen.add(key)
            selected.append(line)

        if "pytest" in cmd_lower or "unittest" in cmd_lower:
            for ln in lines:
                if _PYTEST_FAIL_RE.match(ln) or "short test summary" in ln.lower() or ln.startswith(("FAIL:", "ERROR:")):
                    _push(ln)
            if lines:
                _push(lines[-1])
        elif "ruff" in cmd_lower or "mypy" in cmd_lower or "flake8" in cmd_lower:
            for ln in lines:
                if _LINT_RE.match(ln) or ln.startswith("Found "):
                    _push(ln)
        else:
            for ln in lines:
                low = ln.lower()
                if any(
                    k in low
                    for k in (
                        "error",
                        "fail",
                        "exception",
                        "traceback",
                        "warning",
                        "firewall_neutralized",
                        "diff --git",
                        "@@",
                        "assertion",
                    )
                ):
                    _push(ln)

        if not selected:
            selected = lines[-self.max_summary_lines :]

        total_found = len(selected)
        trimmed = selected[: self.max_summary_lines]
        if total_found > self.max_summary_lines:
            trimmed.append(f"... (+{total_found - self.max_summary_lines} more unique lines omitted)")

        return f"[TOOL_SUMMARY cmd={command!r} lines={len(lines)}->{len(trimmed)}]\n" + "\n".join(trimmed)

    def run(self, cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> InterceptedToolResult:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        raw = f"{proc.stdout}\n{proc.stderr}".strip()
        cmd_str = " ".join(cmd)
        compact = self.compress_output(cmd_str, raw)
        return InterceptedToolResult(
            command=cmd_str,
            returncode=proc.returncode,
            raw_chars=len(raw),
            compact_output=compact,
        )
