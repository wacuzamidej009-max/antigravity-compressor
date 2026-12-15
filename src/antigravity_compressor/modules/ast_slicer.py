"""ASTSlicer & StructuralASTEngine: ±window slicing, skeletonization, and import dedup."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .symbol_graph import SymbolRecord

_LINE_REF_RE = re.compile(r"([\w./\\-]+\.(?:py|ts|tsx|js|go|rs)):(\d+)")


@dataclass(frozen=True)
class CodeSliceResult:
    rendered_slices: str
    target_files: list[str]
    skeleton_files: list[str]
    raw_combined_chars: int


class StructuralASTEngine:
    """Skeletonizes source files into compact class/function/signature maps."""

    @staticmethod
    def skeletonize_python(source: str, max_lines: int = 55) -> str:
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return "\n".join(source.splitlines()[:max_lines])

        out: list[str] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in node.args.args]
                prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
                out.append(f"{prefix} {node.name}({', '.join(args)}){ret}: ... # L{node.lineno}")
            elif isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                base_str = f"({', '.join(bases)})" if bases else ""
                out.append(f"class {node.name}{base_str}: # L{node.lineno}")
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args = [a.arg for a in item.args.args]
                        prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
                        ret = f" -> {ast.unparse(item.returns)}" if item.returns is not None else ""
                        out.append(f"    {prefix} {item.name}({', '.join(args)}){ret}: ... # L{item.lineno}")
        return "\n".join(out[:max_lines]) if out else "\n".join(source.splitlines()[:max_lines])

    @classmethod
    def skeletonize(cls, path: Path, source: str, max_lines: int = 55) -> str:
        if path.suffix.lower() == ".py":
            return cls.skeletonize_python(source, max_lines=max_lines)
        lines = [ln for ln in source.splitlines() if ln.strip()]
        interesting = [
            ln
            for ln in lines
            if ln.lstrip().startswith(
                ("export ", "function ", "class ", "interface ", "type ", "func ", "pub ", "fn ", "struct ")
            )
        ]
        chosen = interesting[:max_lines] if interesting else lines[:max_lines]
        return "\n".join(chosen)

    @classmethod
    def to_symbolic_ir(cls, path: Path, source: str, max_chars: int = 1200) -> str:
        """Compiles a read-only source file into ultra-dense Symbolic Machine-IR (~94% fewer tokens than raw code).

        Grammar:
          @F <name>|I:<imp1,imp2>|C <Cls>(<Base>){<m1>(<args>)-><ret>;...}|F <fn>(<args>)-><ret>
        Never use on editable target slices (those must stay verbatim for exact SEARCH/REPLACE matching).
        """
        if path.suffix.lower() == ".py":
            try:
                tree = ast.parse(source)
            except SyntaxError:
                return f"@F {path.name}|RAW:" + " ; ".join(
                    ln.strip() for ln in source.splitlines()[:12] if ln.strip()
                )[:max_chars]

            parts: list[str] = [f"@F {path.name}"]
            imports: list[str] = []
            for node in tree.body:
                if isinstance(node, ast.Import):
                    imports.extend(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module.split(".")[0])
            if imports:
                parts.append("I:" + ",".join(sorted(set(imports))[:8]))

            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    bases = [ast.unparse(b) for b in node.bases]
                    b_str = f"({','.join(bases)})" if bases else ""
                    meths: list[str] = []
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            args = [a.arg for a in item.args.args if a.arg not in {"self", "cls"}]
                            ret = f"->{ast.unparse(item.returns)}" if item.returns is not None else ""
                            prefix = "~" if isinstance(item, ast.AsyncFunctionDef) else ""
                            meths.append(f"{prefix}{item.name}({','.join(args)}){ret}")
                    parts.append(f"C {node.name}{b_str}{{{';'.join(meths)}}}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in node.args.args]
                    ret = f"->{ast.unparse(node.returns)}" if node.returns is not None else ""
                    prefix = "~" if isinstance(node, ast.AsyncFunctionDef) else ""
                    parts.append(f"F {prefix}{node.name}({','.join(args)}){ret}")

            out = "|".join(parts)
            return out[:max_chars] if len(out) > max_chars else out

        # Non-Python compact symbolic IR fallback (TS/JS/Go/Rust)
        decls = [
            re.sub(r"\s+", " ", ln.strip()).rstrip("{")
            for ln in source.splitlines()
            if ln.lstrip().startswith(
                ("export ", "function ", "class ", "interface ", "type ", "func ", "pub ", "fn ", "struct ")
            )
        ]
        out = f"@F {path.name}|D:" + ";".join(decls[:20])
        return out[:max_chars] if len(out) > max_chars else out


class ASTSlicer:
    """Slices target files into ±window_lines windows around matched symbols/line refs."""

    def __init__(
        self,
        repo_root: Path,
        target_window_lines: int = 35,
        max_total_slice_chars: int = 14000,
        reference_format: str = "symbolic_ir",
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.target_window_lines = target_window_lines
        self.max_total_slice_chars = max_total_slice_chars
        self.reference_format = reference_format

    @staticmethod
    def _extract_line_hints(text: str) -> dict[str, list[int]]:
        hints: dict[str, list[int]] = {}
        for path_str, lineno_str in _LINE_REF_RE.findall(text):
            norm = path_str.replace("\\", "/")
            hints.setdefault(norm, []).append(int(lineno_str))
        return hints

    @staticmethod
    def _merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if not ranges:
            return []
        ordered = sorted(ranges)
        merged = [ordered[0]]
        for start, end in ordered[1:]:
            prev_s, prev_e = merged[-1]
            if start <= prev_e + 2:
                merged[-1] = (prev_s, max(prev_e, end))
            else:
                merged.append((start, end))
        return merged

    def slice_target_file(
        self,
        rel_path: str,
        source: str,
        matched_symbols: list[SymbolRecord],
        hint_lines: list[int] | None = None,
    ) -> str:
        lines = source.splitlines()
        total = len(lines)
        if total <= (self.target_window_lines * 2 + 15):
            return "\n".join(f"{i + 1}: {ln}" for i, ln in enumerate(lines))

        ranges: list[tuple[int, int]] = []
        for ln in hint_lines or []:
            s = max(1, ln - self.target_window_lines)
            e = min(total, ln + self.target_window_lines)
            ranges.append((s, e))

        for sym in matched_symbols:
            s = max(1, sym.lineno - min(10, self.target_window_lines // 2))
            e = min(total, max(sym.end_lineno, sym.lineno + self.target_window_lines))
            ranges.append((s, e))

        if not ranges:
            # Default: compact head + tail summary around top window
            ranges.append((1, min(total, self.target_window_lines * 2)))

        merged = self._merge_ranges(ranges)
        parts: list[str] = []
        for s, e in merged:
            parts.append(f"# --- lines {s}..{e} of {total} ---")
            parts.extend(f"{idx}: {lines[idx - 1]}" for idx in range(s, e + 1))
        return "\n".join(parts)

    @staticmethod
    def _deduplicate_python_imports(blocks: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
        """Pulls repeated stdlib/project imports into one compact [SHARED_IMPORTS] header."""
        import_counts: dict[str, int] = {}
        for _, text in blocks:
            for ln in text.splitlines():
                stripped = ln.strip()
                # Strip optional line-number prefix like "12: import os"
                code_part = stripped.split(": ", 1)[1] if ": " in stripped and stripped.split(": ", 1)[0].isdigit() else stripped
                if code_part.startswith(("import ", "from ")) and len(code_part) < 100:
                    import_counts[code_part] = import_counts.get(code_part, 0) + 1

        shared = sorted(imp for imp, cnt in import_counts.items() if cnt >= 2)
        if not shared:
            return "", blocks

        shared_set = set(shared)
        cleaned_blocks: list[tuple[str, str]] = []
        for header, text in blocks:
            kept: list[str] = []
            for ln in text.splitlines():
                stripped = ln.strip()
                code_part = stripped.split(": ", 1)[1] if ": " in stripped and stripped.split(": ", 1)[0].isdigit() else stripped
                if code_part in shared_set:
                    continue
                kept.append(ln)
            cleaned_blocks.append((header, "\n".join(kept)))

        return "[SHARED_IMPORTS]\n" + "\n".join(shared), cleaned_blocks

    def build_slices(
        self,
        ranked_rel_paths: list[str],
        symbols_by_file: dict[str, list[SymbolRecord]],
        query_and_logs: str,
        max_target_files: int = 3,
        max_skeleton_files: int = 3,
        schema_compactor=None,
        file_scores: dict[str, float] | None = None,
        target_score_ratio: float = 0.42,
    ) -> CodeSliceResult:
        line_hints = self._extract_line_hints(query_and_logs)
        target_files: list[str] = []
        skeleton_files: list[str] = []
        raw_combined_chars = 0
        blocks: list[tuple[str, str]] = []

        top_score = 0.0
        if file_scores and ranked_rel_paths:
            top_score = max((file_scores.get(p, 0.0) for p in ranked_rel_paths), default=0.0)

        used_chars = 0
        for idx, rel in enumerate(ranked_rel_paths[: max_target_files + max_skeleton_files]):
            path = self.repo_root / rel
            if not path.is_file():
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            raw_combined_chars += len(raw)

            score_val = file_scores.get(rel, top_score) if file_scores else top_score
            is_high_relevance = (idx == 0) or (top_score <= 0.0) or (score_val >= top_score * target_score_ratio)

            # Route schemas (SQL DDL, OpenAPI JSON, JSON Schema, GraphQL) to SchemaCompactor
            if schema_compactor is not None and schema_compactor.can_compact(path, raw):
                compacted = schema_compactor.compact_auto(path, raw)
                header = f"### {rel} (schema:{compacted.kind})"
                body = compacted.compact_dsl
                target_files.append(rel)
            elif len(target_files) < max_target_files and is_high_relevance:
                hints: list[int] = []
                for hint_path, lines in line_hints.items():
                    if rel.endswith(hint_path) or hint_path.endswith(rel):
                        hints.extend(lines)
                body = self.slice_target_file(
                    rel_path=rel,
                    source=raw,
                    matched_symbols=symbols_by_file.get(rel, []),
                    hint_lines=hints,
                )
                header = f"### {rel} (target)"
                target_files.append(rel)
            else:
                if self.reference_format == "symbolic_ir":
                    body = StructuralASTEngine.to_symbolic_ir(path, raw)
                    header = f"### {rel} (ir)"
                else:
                    body = StructuralASTEngine.skeletonize(path, raw)
                    header = f"### {rel} (skeleton)"
                skeleton_files.append(rel)

            block_len = len(header) + len(body) + 4
            if used_chars + block_len > self.max_total_slice_chars:
                remaining = self.max_total_slice_chars - used_chars - len(header) - 20
                if remaining > 200:
                    body = body[:remaining].rstrip() + "\n# ... [truncated by slice budget]"
                    blocks.append((header, body))
                break

            blocks.append((header, body))
            used_chars += block_len

        shared_header, cleaned_blocks = self._deduplicate_python_imports(blocks)
        rendered_parts: list[str] = []
        if shared_header:
            rendered_parts.append(shared_header)
        for header, body in cleaned_blocks:
            rendered_parts.append(f"{header}\n{body}")

        return CodeSliceResult(
            rendered_slices="\n\n".join(rendered_parts),
            target_files=target_files,
            skeleton_files=skeleton_files,
            raw_combined_chars=raw_combined_chars,
        )
