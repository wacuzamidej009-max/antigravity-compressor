"""TestImpactMapper: discovers tests impacted by changed modules/symbols."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from pathlib import Path

_TEST_FILE_CACHE: dict[tuple[str, int], tuple[str, list[str]]] = {}


@dataclass(frozen=True)
class ImpactedTestSlice:
    rel_path: str
    matched_by: list[str]
    signatures: list[str]


class TestImpactMapper:
    """Maps changed files and symbols to covering test signatures under tests/."""

    def __init__(
        self,
        repo_root: Path,
        tests_dir: str = "tests",
        max_impacted_tests: int = 5,
        max_test_chars: int = 1500,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.tests_path = self.repo_root / tests_dir
        self.max_impacted_tests = max_impacted_tests
        self.max_test_chars = max_test_chars

    @staticmethod
    def _extract_test_signatures(source: str) -> list[str]:
        sigs: list[str] = []
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return sigs
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                args = [a.arg for a in node.args.args]
                sigs.append(f"def {node.name}({', '.join(args)}): # L{node.lineno}")
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                methods = [
                    m.name
                    for m in node.body
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")
                ]
                sigs.append(f"class {node.name}: methods={methods} # L{node.lineno}")
        return sigs

    def find_impacted_tests(
        self,
        changed_files: list[str],
        changed_symbols: list[str] | None = None,
    ) -> list[ImpactedTestSlice]:
        if not self.tests_path.is_dir():
            return []
        stems = {Path(f).stem for f in changed_files if Path(f).stem not in {"__init__", "main"}}
        symbols = {s for s in (changed_symbols or []) if len(s) >= 3}
        scored: list[tuple[int, ImpactedTestSlice]] = []

        test_files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(str(self.tests_path), topdown=True):
            dirnames[:] = [d for d in dirnames if d not in {"__pycache__", ".pytest_cache", ".git"}]
            for fname in filenames:
                if fname.startswith("test_") and fname.endswith(".py"):
                    test_files.append(Path(dirpath) / fname)
        test_files.sort()

        for test_file in test_files:
            try:
                mtime_ns = test_file.stat().st_mtime_ns
            except OSError:
                continue
            cache_key = (str(test_file), mtime_ns)
            cached = _TEST_FILE_CACHE.get(cache_key)
            if cached is None:
                text = test_file.read_text(encoding="utf-8", errors="replace")
                sigs = self._extract_test_signatures(text)
                if len(_TEST_FILE_CACHE) > 512:
                    _TEST_FILE_CACHE.clear()
                _TEST_FILE_CACHE[cache_key] = (text, sigs)
            else:
                text, sigs = cached

            rel = test_file.relative_to(self.repo_root).as_posix()
            matches: list[str] = []
            for stem in stems:
                if stem in test_file.stem or f"import {stem}" in text or f".{stem}" in text:
                    matches.append(f"module:{stem}")
            for sym in symbols:
                if sym in text:
                    matches.append(f"symbol:{sym}")
            if matches:
                scored.append(
                    (
                        len(matches),
                        ImpactedTestSlice(
                            rel_path=rel,
                            matched_by=sorted(set(matches)),
                            signatures=sigs,
                        ),
                    )
                )

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[: self.max_impacted_tests]]

    def render_for_slices(self, impacted: list[ImpactedTestSlice]) -> str:
        if not impacted:
            return ""
        chunks: list[str] = ["[IMPACTED_TESTS]"]
        total = len(chunks[0])
        for item in impacted:
            block = f"# {item.rel_path} ({', '.join(item.matched_by)})\n" + "\n".join(item.signatures)
            if total + len(block) + 2 > self.max_test_chars:
                break
            chunks.append(block)
            total += len(block) + 2
        return "\n".join(chunks)
