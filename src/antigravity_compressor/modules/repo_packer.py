"""RepoPacker: single-file XML/Markdown repository snapshot (Repomix / Code2Prompt inspired)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from ..core.budget_simulator import ExactTokenMeter
from ..core.secret_sanitizer import SecretSanitizerAgent
from .ast_slicer import StructuralASTEngine
from .symbol_graph import _IGNORED_DIRS, _SOURCE_EXTENSIONS


@dataclass(frozen=True)
class RepoPackReport:
    output_format: str  # "xml" | "markdown"
    files_included: int
    full_files: int
    skeleton_files: int
    redacted_secrets: int
    raw_tokens: int
    packed_tokens: int
    saving_pct: float
    content: str


class RepoPacker:
    """Packs an entire repository into a compact, secret-safe XML or Markdown file for LLM review."""

    def __init__(
        self,
        repo_root: Path,
        max_total_chars: int = 80000,
        full_file_limit: int = 12,
        skeletonize_rest: bool = True,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.max_total_chars = max_total_chars
        self.full_file_limit = full_file_limit
        self.skeletonize_rest = skeletonize_rest
        self.meter = ExactTokenMeter()

    def _collect_source_files(self) -> list[Path]:
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(str(self.repo_root), topdown=True):
            dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
            for fname in filenames:
                dot = fname.rfind(".")
                ext = fname[dot:].lower() if dot != -1 else ""
                if ext in _SOURCE_EXTENSIONS or fname in {"pyproject.toml", "README.md"}:
                    files.append(Path(dirpath) / fname)
        files.sort()
        return files

    def pack(self, output_format: str = "xml", sanitize_secrets: bool = True) -> RepoPackReport:
        fmt = output_format.lower().strip()
        if fmt not in {"xml", "markdown", "ir"}:
            raise ValueError(f"Unsupported output_format: {output_format}")

        files = self._collect_source_files()
        sanitizer = SecretSanitizerAgent()
        tree_lines = [p.relative_to(self.repo_root).as_posix() for p in files]

        raw_chars = 0
        packed_entries: list[tuple[str, str, str]] = []  # (rel, mode, body)
        used = sum(len(t) + 2 for t in tree_lines)
        full_count = 0
        skel_count = 0

        for idx, path in enumerate(files):
            rel = path.relative_to(self.repo_root).as_posix()
            raw = path.read_text(encoding="utf-8", errors="replace")
            raw_chars += len(raw)

            if sanitize_secrets:
                raw = sanitizer.sanitize(raw).sanitized_text

            if fmt == "ir":
                mode = "ir"
                body = StructuralASTEngine.to_symbolic_ir(path, raw, max_chars=900)
                skel_count += 1
            elif idx < self.full_file_limit and len(raw) <= 6000:
                mode = "full"
                body = raw
                full_count += 1
            elif self.skeletonize_rest and path.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".go", ".rs"}:
                mode = "skeleton"
                body = StructuralASTEngine.skeletonize(path, raw, max_lines=45)
                skel_count += 1
            else:
                mode = "excerpt"
                body = "\n".join(raw.splitlines()[:45])
                skel_count += 1

            if used + len(body) + len(rel) + 40 > self.max_total_chars:
                break
            packed_entries.append((rel, mode, body))
            used += len(body) + len(rel) + 40

        if fmt == "ir":
            parts = [f"@REPO {self.repo_root.name}|files={len(packed_entries)}"]
            for rel, _, body in packed_entries:
                # Replace bare filename with relative path in @F header for unambiguous navigation
                if body.startswith("@F "):
                    rest = body.split("|", 1)[1] if "|" in body else ""
                    parts.append(f"@F {rel}|{rest}" if rest else f"@F {rel}")
                else:
                    parts.append(f"@F {rel}|{body}")
            content = "\n".join(parts)
        elif fmt == "xml":
            parts = [
                f'<repository name="{escape(self.repo_root.name)}" files="{len(packed_entries)}">',
                "  <directory_tree>",
                *[f"    {escape(t)}" for t in tree_lines],
                "  </directory_tree>",
                "  <files>",
            ]
            for rel, mode, body in packed_entries:
                parts.append(f'    <file path="{escape(rel)}" mode="{mode}">')
                parts.append(escape(body))
                parts.append("    </file>")
            parts.append("  </files>")
            parts.append("</repository>")
            content = "\n".join(parts)
        else:
            parts = [
                f"# Repository Snapshot: {self.repo_root.name}",
                "",
                "## Directory Tree",
                "```text",
                *tree_lines,
                "```",
                "",
                "## Files",
            ]
            for rel, mode, body in packed_entries:
                parts.append(f"\n### `{rel}` ({mode})\n```\n{body}\n```")
            content = "\n".join(parts)

        raw_toks = max(1, raw_chars // 4)
        packed_toks = self.meter.count_tokens(content)
        saving_pct = max(0.0, round((1.0 - packed_toks / max(1, raw_toks)) * 100.0, 1))
        return RepoPackReport(
            output_format=fmt,
            files_included=len(packed_entries),
            full_files=full_count,
            skeleton_files=skel_count,
            redacted_secrets=len(sanitizer.active_map),
            raw_tokens=raw_toks,
            packed_tokens=packed_toks,
            saving_pct=saving_pct,
            content=content,
        )
