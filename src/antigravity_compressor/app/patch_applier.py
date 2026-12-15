"""ResilientPatchApplier: verified SEARCH/REPLACE & unified diff with rollback and NAPKIN learning."""

from __future__ import annotations

import ast
import difflib
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..agents.state_compactor import StateCompactorAgent
from ..core.optional_deps import OptionalDeps
from ..modules.egress_interceptor import IndentNormalizer
from ..modules.tool_interceptor import ToolOutputInterceptor

_SR_SECTION_RE = re.compile(
    r"(?:(?:FILE:\s*|###\s*`?|//\s*file:\s*)([\w./\\-]+\.\w+)`?\s*\n+)?"
    r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE",
    flags=re.DOTALL | re.IGNORECASE,
)
_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")
_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")


@dataclass(frozen=True)
class SafeApplyReport:
    ok: bool
    files_modified: list[str]
    message: str
    rolled_back: bool = False


class ResilientPatchApplier:
    """Applies SEARCH/REPLACE (exact/indent/fuzzy) and unified diff with AST/Ruff/pytest verification."""

    def __init__(
        self,
        repo_root: Path,
        run_ruff: bool = True,
        run_pytest: bool = False,
        verify_cmd: list[str] | None = None,
        fuzzy_threshold: float = 0.90,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.run_ruff = run_ruff
        self.run_pytest = run_pytest
        self.verify_cmd = verify_cmd or ["pytest", "-q", "--maxfail=1"]
        self.fuzzy_threshold = fuzzy_threshold
        self.normalizer = IndentNormalizer(tab_size=4)
        self.state_compactor = StateCompactorAgent()
        self.tool_interceptor = ToolOutputInterceptor(max_summary_lines=8)

    def _safe_target(self, rel_path: str) -> Path:
        clean_rel = rel_path.strip().strip("`\"'")
        target = (self.repo_root / clean_rel).resolve()
        if not target.is_relative_to(self.repo_root) or not target.is_file():
            raise FileNotFoundError(f"Целевой файл не найден внутри проекта: {clean_rel}")
        return target

    def _record_napkin_lesson(self, error_summary: str) -> None:
        ag_dir = self.repo_root / ".antigravity"
        ag_dir.mkdir(parents=True, exist_ok=True)
        napkin_file = ag_dir / "NAPKIN.md"
        existing = napkin_file.read_text(encoding="utf-8", errors="replace") if napkin_file.is_file() else ""
        one_line = " ".join(error_summary.splitlines())[:140]
        lesson = f"ERR_PATCH: {one_line} -> FIX: Verify exact SEARCH context & Python syntax"
        updated = self.state_compactor.compact_napkin(f"{existing}\n{lesson}".strip())
        napkin_file.write_text(updated + ("\n" if updated else ""), encoding="utf-8")

    def _verify_python_files(self, files: list[Path]) -> str | None:
        py_files = [f for f in files if f.suffix == ".py"]
        for pf in py_files:
            src = pf.read_text(encoding="utf-8", errors="replace")
            try:
                ast.parse(src)
            except SyntaxError as exc:
                return f"SyntaxError в {pf.name}:{exc.lineno}: {exc.msg}"

        if self.run_ruff and py_files and shutil.which("ruff"):
            cmd = ["ruff", "check", "--select", "E9,F63,F7,F82", *[str(f) for f in py_files]]
            proc = subprocess.run(
                cmd,
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
            if proc.returncode != 0:
                err_out = (proc.stdout or proc.stderr).strip().splitlines()[:3]
                return "Ruff check failed: " + " | ".join(err_out)

        if self.run_pytest and self.verify_cmd and shutil.which(self.verify_cmd[0]):
            res = self.tool_interceptor.run(self.verify_cmd, cwd=self.repo_root, timeout=90)
            if res.returncode != 0:
                return f"Post-apply verification failed: {res.compact_output.splitlines()[-1]}"

        return None

    @staticmethod
    def _similarity(a: str, b: str) -> float:
        rapidfuzz = OptionalDeps.get_module("rapidfuzz")
        if rapidfuzz is not None and hasattr(rapidfuzz, "fuzz"):
            return float(rapidfuzz.fuzz.ratio(a, b)) / 100.0
        return difflib.SequenceMatcher(None, a, b).ratio()

    def _fuzzy_replace(self, content: str, search_str: str, replace_str: str) -> str | None:
        """Attempts unambiguous line-window fuzzy replacement when exact match misses minor whitespace."""
        search_lines = search_str.splitlines()
        content_lines = content.splitlines()
        win = len(search_lines)
        if win == 0 or win > len(content_lines):
            return None

        scored: list[tuple[float, int]] = []
        for idx in range(0, len(content_lines) - win + 1):
            candidate = "\n".join(content_lines[idx : idx + win])
            ratio = self._similarity(search_str, candidate)
            if ratio >= self.fuzzy_threshold:
                scored.append((ratio, idx))

        if not scored:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        # Refuse ambiguous fuzzy matches
        if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 0.03:
            return None

        best_idx = scored[0][1]
        new_lines = content_lines[:best_idx] + replace_str.splitlines() + content_lines[best_idx + win :]
        trailing = "\n" if content.endswith("\n") else ""
        return "\n".join(new_lines) + trailing

    def _apply_search_replace(self, patch_text: str, hint_files: list[str]) -> dict[Path, str]:
        matches = list(_SR_SECTION_RE.finditer(patch_text))
        if not matches:
            raise ValueError("Не найдены валидные блоки <<<<<<< SEARCH ... >>>>>>> REPLACE.")

        staged: dict[Path, str] = {}
        default_file = hint_files[0] if len(hint_files) == 1 else ""

        for m in matches:
            rel_path = (m.group(1) or default_file).strip()
            if not rel_path:
                raise ValueError(
                    "В блоке SEARCH/REPLACE не указан путь к файлу (добавьте строку `FILE: path/to/file.py`)."
                )
            target = self._safe_target(rel_path)
            current_content = staged.get(target)
            if current_content is None:
                current_content = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")

            raw_block = f"<<<<<<< SEARCH\n{m.group(2)}\n=======\n{m.group(3)}\n>>>>>>> REPLACE"
            norm_block = self.normalizer.normalize_patch(raw_block, target_file_content=current_content)
            norm_m = _SR_SECTION_RE.search(norm_block)
            search_str = norm_m.group(2) if norm_m else m.group(2)
            replace_str = norm_m.group(3) if norm_m else m.group(3)

            count = current_content.count(search_str)
            if count == 1:
                staged[target] = current_content.replace(search_str, replace_str, 1)
                continue
            if count > 1:
                raise ValueError(
                    f"Фрагмент SEARCH встречается {count} раз в {rel_path}; уточните контекст."
                )

            # Fallback: unambiguous fuzzy match
            fuzzy_out = self._fuzzy_replace(current_content, search_str, replace_str)
            if fuzzy_out is not None:
                staged[target] = fuzzy_out
                continue

            first_line = next((ln.strip() for ln in search_str.splitlines() if ln.strip()), search_str[:50])
            raise ValueError(f"Фрагмент SEARCH не найден в {rel_path} (ожидалось: {first_line!r}).")

        return staged

    def _apply_unified_diff(self, diff_text: str) -> dict[Path, str]:
        lines = diff_text.replace("\r\n", "\n").splitlines()
        staged: dict[Path, str] = {}
        idx = 0

        while idx < len(lines):
            fm = _DIFF_FILE_RE.match(lines[idx])
            if not fm:
                idx += 1
                continue
            rel_path = fm.group(1).strip()
            target = self._safe_target(rel_path)
            orig_lines = (
                staged[target].splitlines()
                if target in staged
                else target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines()
            )
            idx += 1
            offset = 0

            while idx < len(lines) and not lines[idx].startswith("--- "):
                hm = _HUNK_RE.match(lines[idx])
                if not hm:
                    idx += 1
                    continue
                expected_start = max(0, int(hm.group(1)) - 1 + offset)
                idx += 1
                old_blk: list[str] = []
                new_blk: list[str] = []
                while idx < len(lines) and not lines[idx].startswith(("@@ ", "--- ", "+++ ")):
                    row = lines[idx]
                    if row.startswith("\\ No newline"):
                        idx += 1
                        continue
                    if row.startswith("-"):
                        old_blk.append(row[1:])
                    elif row.startswith("+"):
                        new_blk.append(row[1:])
                    elif row.startswith(" "):
                        old_blk.append(row[1:])
                        new_blk.append(row[1:])
                    idx += 1

                # Exact start or ±15 line fuzz window
                found_start: int | None = None
                if orig_lines[expected_start : expected_start + len(old_blk)] == old_blk:
                    found_start = expected_start
                else:
                    for delta in range(1, 16):
                        for cand in (expected_start - delta, expected_start + delta):
                            if 0 <= cand <= len(orig_lines) - len(old_blk):
                                if orig_lines[cand : cand + len(old_blk)] == old_blk:
                                    found_start = cand
                                    break
                        if found_start is not None:
                            break

                if found_start is None:
                    raise ValueError(
                        f"Несовпадение контекста unified diff в {rel_path} на строке {expected_start + 1}."
                    )
                orig_lines[found_start : found_start + len(old_blk)] = new_blk
                offset = (found_start - (int(hm.group(1)) - 1)) + (len(new_blk) - len(old_blk))

            staged[target] = "\n".join(orig_lines) + "\n"

        if not staged:
            raise ValueError("В unified diff не найдено ни одного целевого файла (+++ ...).")
        return staged

    def apply(
        self,
        patch_text: str,
        patch_format: str,
        hint_files: list[str] | None = None,
    ) -> SafeApplyReport:
        backups: dict[Path, bytes] = {}
        try:
            if patch_format == "unified_diff" or ("+++ " in patch_text and "@@ " in patch_text):
                staged = self._apply_unified_diff(patch_text)
            else:
                staged = self._apply_search_replace(patch_text, hint_files or [])

            for path in staged:
                backups[path] = path.read_bytes()

            for path, new_text in staged.items():
                path.write_text(new_text, encoding="utf-8")

            verify_err = self._verify_python_files(list(staged.keys()))
            if verify_err:
                for path, old_bytes in backups.items():
                    path.write_bytes(old_bytes)
                self._record_napkin_lesson(verify_err)
                return SafeApplyReport(
                    ok=False,
                    files_modified=[],
                    message=f"Патч отклонён и откачен ({verify_err}). Урок записан в NAPKIN.md.",
                    rolled_back=True,
                )

            rel_list = [p.relative_to(self.repo_root).as_posix() for p in staged]
            return SafeApplyReport(
                ok=True,
                files_modified=rel_list,
                message=f"Успешно обновлено файлов: {len(rel_list)} ({', '.join(rel_list)}).",
                rolled_back=False,
            )
        except Exception as exc:
            for path, old_bytes in backups.items():
                path.write_bytes(old_bytes)
            self._record_napkin_lesson(str(exc))
            return SafeApplyReport(
                ok=False,
                files_modified=[],
                message=f"Ошибка применения патча: {exc}. Урок записан в NAPKIN.md.",
                rolled_back=bool(backups),
            )
