"""Soft-degradation layer for optional [pro] libraries without hard import failures."""

from __future__ import annotations

import importlib
import shutil
from functools import lru_cache
from types import ModuleType

PRO_MODULES: tuple[str, ...] = (
    "pydantic",
    "tiktoken",
    "rapidfuzz",
    "ftfy",
    "json_repair",
    "unidiff",
    "watchdog",
    "fastmcp",
    "mcp",
    "litellm",
    "bm25s",
    "flashrank",
    "sqlite_vec",
    "ast_grep_py",
    "tree_sitter_language_pack",
    "instructor",
    "tokencost",
    "chonkie",
    "markitdown",
    "docling",
    "fitz",
    "openpyxl",
    "presidio_analyzer",
    "llm_guard",
    "langfuse",
    "deepeval",
)

PRO_BINARIES: tuple[str, ...] = (
    "uv",
    "ruff",
    "git",
    "pytest",
    "ollama",
)


class OptionalDeps:
    """Safely probes optional libraries and CLI tools with deterministic fallbacks."""

    @staticmethod
    @lru_cache(maxsize=64)
    def get_module(name: str) -> ModuleType | None:
        try:
            return importlib.import_module(name)
        except Exception:
            return None

    @classmethod
    def has(cls, name: str) -> bool:
        return cls.get_module(name) is not None

    @staticmethod
    def has_binary(binary: str) -> bool:
        return shutil.which(binary) is not None

    @classmethod
    def capability_report(cls) -> dict[str, dict[str, bool]]:
        return {
            "python_modules": {mod: cls.has(mod) for mod in PRO_MODULES},
            "cli_binaries": {bin_name: cls.has_binary(bin_name) for bin_name in PRO_BINARIES},
        }
