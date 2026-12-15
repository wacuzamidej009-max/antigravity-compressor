"""MCP Server exposing pack_context, apply_verified_diff, query_symbol_graph, record_napkin."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from ..agents.state_compactor import StateCompactorAgent
from ..core.optional_deps import OptionalDeps
from .document_compactor import PageIndexRetriever
from .memory_store import ProjectMemoryStore
from .symbol_graph import SymbolGraph


class MCPToolDispatcher:
    """Pure-Python tool implementation shared by both FastMCP and stdlib stdio JSON-RPC."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root.resolve()

    def query_symbol_graph(self, query: str, top_k: int = 5) -> dict[str, Any]:
        graph = SymbolGraph(self.repo_root)
        graph.refresh()
        ranked = graph.rank_files(query_text=query, top_k=top_k)
        return {
            "files": [
                {"rel_path": r.rel_path, "score": r.score, "matched_symbols": r.matched_symbols}
                for r in ranked
            ]
        }

    def record_napkin(self, error_pattern: str, fix_rule: str) -> dict[str, Any]:
        ag_dir = self.repo_root / ".antigravity"
        ag_dir.mkdir(parents=True, exist_ok=True)
        napkin_file = ag_dir / "NAPKIN.md"
        existing = napkin_file.read_text(encoding="utf-8", errors="replace") if napkin_file.is_file() else ""
        line = f"ERR: {error_pattern.strip()} -> FIX: {fix_rule.strip()}"
        compacted = StateCompactorAgent().compact_napkin(f"{existing}\n{line}".strip())
        napkin_file.write_text(compacted + ("\n" if compacted else ""), encoding="utf-8")
        return {"ok": True, "napkin_chars": len(compacted)}

    def pack_context(self, order_text: str, logs_text: str = "") -> dict[str, Any]:
        from ..app.orchestrator import AppOrchestrator
        from ..core.project_registry import ProjectRegistry

        reg_file = self.repo_root / ".antigravity" / "_mcp_registry.json"
        reg = ProjectRegistry(reg_file)
        reg.register_project(self.repo_root, alias=self.repo_root.name, auto_init=True)
        reg.switch_project(self.repo_root.name)
        orch = AppOrchestrator(registry=reg)
        preview = orch.preview_packet(order_text=order_text, logs_text=logs_text)
        return {
            "compressed_prompt": preview.compressed_prompt,
            "total_tokens": preview.budget_report.total_tokens,
            "raw_tokens": preview.budget_report.raw_input_tokens,
            "saved_pct": preview.budget_report.saved_pct,
            "kv_cache_hit": preview.kv_cache_hit,
        }

    def apply_verified_diff(self, patch_text: str) -> dict[str, Any]:
        from ..app.patch_applier import ResilientPatchApplier
        from .response_catcher import ResponseCatcher

        caught = ResponseCatcher().parse(patch_text)
        if not caught.has_applicable_patch:
            return {"ok": False, "message": "No applicable patch found", "files_modified": []}
        report = ResilientPatchApplier(self.repo_root).apply(
            patch_text=caught.cleaned_text,
            patch_format=caught.patch_format,
            hint_files=caught.target_files,
        )
        return {
            "ok": report.ok,
            "files_modified": report.files_modified,
            "rolled_back": report.rolled_back,
            "message": report.message,
        }

    def remember_fact(self, content: str, kind: str = "convention", entities: list[str] | None = None) -> dict[str, Any]:
        item = ProjectMemoryStore(self.repo_root).remember(content=content, kind=kind, entities=entities)
        return {"ok": True, "id": item.id, "kind": item.kind, "content": item.content}

    def recall_memory(self, query: str, top_k: int = 5) -> dict[str, Any]:
        items = ProjectMemoryStore(self.repo_root).recall(query_text=query, top_k=top_k)
        return {
            "memories": [
                {"id": it.id, "kind": it.kind, "content": it.content, "entities": it.entities}
                for it in items
            ]
        }

    def compact_document(self, rel_path: str, query: str = "", max_chars: int = 3500) -> dict[str, Any]:
        target = (self.repo_root / rel_path).resolve()
        if not target.is_relative_to(self.repo_root) or not target.is_file():
            return {"ok": False, "error": f"Document not found inside repo: {rel_path}"}
        res = PageIndexRetriever(max_chars=max_chars).retrieve_from_file(target, query=query or target.stem)
        return {
            "ok": True,
            "source_path": rel_path,
            "saved_pct": res.saved_pct,
            "rendered_context": res.rendered_context,
        }


def run_mcp_stdio(repo_root: Path) -> None:
    """Starts FastMCP server if installed, otherwise serves lightweight stdio JSON-RPC."""
    dispatcher = MCPToolDispatcher(repo_root)
    fastmcp = OptionalDeps.get_module("fastmcp")
    if fastmcp is not None and hasattr(fastmcp, "FastMCP"):
        mcp = fastmcp.FastMCP("antigravity-compressor")
        mcp.tool()(dispatcher.pack_context)
        mcp.tool()(dispatcher.apply_verified_diff)
        mcp.tool()(dispatcher.query_symbol_graph)
        mcp.tool()(dispatcher.record_napkin)
        mcp.tool()(dispatcher.remember_fact)
        mcp.tool()(dispatcher.recall_memory)
        mcp.tool()(dispatcher.compact_document)
        mcp.run()
        return

    # Pure-Python stdio JSON-RPC fallback
    tool_map = {
        "pack_context": dispatcher.pack_context,
        "apply_verified_diff": dispatcher.apply_verified_diff,
        "query_symbol_graph": dispatcher.query_symbol_graph,
        "record_napkin": dispatcher.record_napkin,
        "remember_fact": dispatcher.remember_fact,
        "recall_memory": dispatcher.recall_memory,
        "compact_document": dispatcher.compact_document,
    }
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}
            if method == "tools/list":
                res = {"tools": [{"name": k} for k in tool_map]}
            elif method == "tools/call":
                tname = params.get("name", "")
                targs = params.get("arguments") or {}
                if tname not in tool_map:
                    raise KeyError(f"Unknown tool: {tname}")
                res = tool_map[tname](**targs)
            elif method in tool_map:
                res = tool_map[method](**params)
            else:
                raise KeyError(f"Unsupported method: {method}")
            out = {"jsonrpc": "2.0", "id": req_id, "result": res}
        except Exception as exc:
            out = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
