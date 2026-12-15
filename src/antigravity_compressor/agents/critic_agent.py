"""PreFlightCriticAgent: fills missing called-symbol signatures from SymbolGraph before sending."""

from __future__ import annotations

import re

from ..modules.symbol_graph import SymbolGraph

_CALL_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]{2,})\s*\(")
_BUILTIN_SKIP = {
    "print",
    "len",
    "str",
    "int",
    "float",
    "bool",
    "dict",
    "list",
    "set",
    "tuple",
    "range",
    "enumerate",
    "sorted",
    "reversed",
    "isinstance",
    "issubclass",
    "getattr",
    "setattr",
    "hasattr",
    "super",
    "open",
    "sum",
    "min",
    "max",
    "any",
    "all",
    "zip",
    "map",
    "filter",
    "round",
    "abs",
    "next",
    "iter",
    "ValueError",
    "TypeError",
    "KeyError",
    "RuntimeError",
    "FileNotFoundError",
    "Exception",
    "Path",
}


class PreFlightCriticAgent:
    """Detects symbols invoked in target slices whose definitions are missing and injects signatures."""

    def __init__(self, max_signatures: int = 8) -> None:
        self.max_signatures = max_signatures

    def collect_missing_signatures(
        self,
        code_slices: str,
        included_files: list[str],
        symbol_graph: SymbolGraph,
    ) -> str:
        if not code_slices.strip():
            return ""
        included_set = set(included_files)
        called = _CALL_RE.findall(code_slices)
        seen_names: set[str] = set()
        injected: list[str] = []

        for name in called:
            if name in _BUILTIN_SKIP or name in seen_names:
                continue
            seen_names.add(name)
            if f"def {name}(" in code_slices or f"class {name}" in code_slices:
                continue
            matches = symbol_graph.lookup_symbol(name, limit=2)
            for rec in matches:
                if rec.rel_path in included_set:
                    continue
                injected.append(f"# {rec.rel_path}: {rec.signature}")
                if len(injected) >= self.max_signatures:
                    break
            if len(injected) >= self.max_signatures:
                break

        if not injected:
            return ""
        return "[PREFLIGHT_SIGNATURES]\n" + "\n".join(injected)
