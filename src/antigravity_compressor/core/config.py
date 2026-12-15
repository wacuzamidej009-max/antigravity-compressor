"""Unified TOML configuration loader and writer for antigravity-compressor v32.0."""

from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DICT: dict[str, Any] = {
    "project": {
        "version": "32.0.0",
        "usd_per_1m_input_tokens": 3.0,
    },
    "slicer": {
        "target_window_lines": 35,
        "max_repo_map_files": 40,
        "max_total_slice_chars": 14000,
        "max_target_files": 3,
        "max_skeleton_files": 3,
        "include_git_delta": True,
        "use_preflight_critic": True,
        "reference_format": "symbolic_ir",
        "wire_format": "standard",
        "target_score_ratio": 0.42,
    },
    "pruner": {
        "llmlingua_rate": 0.45,
        "max_log_chars": 4000,
        "convert_json_records_to_tsv": True,
        "strip_vendor_tracebacks": True,
    },
    "state": {
        "max_state_chars": 1500,
        "max_napkin_chars": 600,
        "max_skill_chars": 400,
        "napkin_similarity_threshold": 0.72,
    },
    "prefix_cache": {
        "ttl_seconds": 300,
        "flush_delta_chars": 600,
        "state_file": ".antigravity/prefix_cache.json",
    },
    "semantic_cache": {
        "enabled": True,
        "similarity_threshold": 0.88,
        "ttl_seconds": 3600,
    },
    "security": {
        "sanitize_secrets": True,
        "restore_secrets_on_reply": True,
        "redact_pii": True,
        "neutralize_prompt_injections": True,
        "audit_patch_safety": True,
        "block_unsafe_patches": False,
    },
    "memory": {
        "enabled": True,
        "max_recall_items": 4,
        "max_recall_chars": 500,
    },
    "documents": {
        "enabled": True,
        "max_doc_chars": 3500,
        "top_k_sections": 3,
    },
    "observability": {
        "trace_jsonl_enabled": True,
    },
    "router": {
        "max_local_chars": 2500,
        "circuit_breaker_max_failures": 3,
        "circuit_breaker_cooldown_seconds": 120,
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "qwen2.5-coder:7b",
        "ollama_timeout_seconds": 60,
        "openai_compat_preset": "",
        "openai_compat_base_url": "",
        "openai_compat_model": "",
        "openai_compat_api_key_env": "OPENROUTER_API_KEY",
        "openai_compat_timeout_seconds": 60,
        "gemini_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "gemini_model": "gemini-2.5-flash",
        "gemini_api_key_env": "GEMINI_API_KEY",
        "gemini_timeout_seconds": 60,
    },
    "speculative_router": {
        "enabled": True,
        "draft_tiers": ["local_ollama", "openai_compat", "gemini_api"],
        "max_draft_attempts": 3,
        "escalate_on_fail": True,
        "run_impacted_tests": True,
        "sandbox_test_timeout_seconds": 60,
        "fallback_to_unittest": True,
    },
    "history": {
        "keep_recent_messages": 4,
        "fold_min_chars": 350,
    },
    "egress": {
        "strip_think_tags": True,
        "normalize_search_replace_indent": True,
        "tab_size": 4,
    },
    "tool_interceptor": {
        "max_summary_lines": 15,
        "deduplicate_errors": True,
    },
    "schema_compactor": {
        "enabled": True,
        "max_schema_chars": 3000,
        "supported_extensions": [".sql", ".json", ".openapi.json", ".graphql", ".gql"],
    },
    "test_impact": {
        "enabled": True,
        "tests_dir": "tests",
        "max_impacted_tests": 5,
        "max_test_chars": 1500,
    },
    "wrap": {
        "auto_copy_clipboard": True,
        "max_summary_lines": 15,
        "include_traceback_slices": True,
    },
    "verification": {
        "run_ast_check": True,
        "run_ruff": True,
        "run_pytest": False,
        "post_apply_verify_cmd": ["pytest", "-q", "--maxfail=1"],
    },
    "budget": {
        "max_tokens": 6000,
        "dominant_non_code_pct": 40.0,
        "dominant_code_pct": 75.0,
    },
    "bridge": {
        "default_mode": "window_paste_and_send",
        "window_title_hints": ["Antigravity", "Anti-Gravity"],
        "focus_delay_ms": 220,
        "paste_delay_ms": 120,
        "fallback_to_clipboard": True,
    },
    "gateway": {
        "host": "127.0.0.1",
        "port": 8787,
        "upstream_base_url": "",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(value)!r}")


@dataclass
class CompressorConfig:
    """Strongly structured access wrapper over config/compressor.toml."""

    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_CONFIG_DICT))

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.data.get(section, {}).get(key, default)

    def set(self, section: str, key: str, value: Any) -> None:
        self.data.setdefault(section, {})[key] = value

    def to_toml(self) -> str:
        lines: list[str] = ["# Antigravity Compressor & Commander — Configuration (v32.0)", ""]
        for section, values in self.data.items():
            if not isinstance(values, dict):
                continue
            lines.append(f"[{section}]")
            for k, v in values.items():
                lines.append(f"{k} = {_toml_value(v)}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_toml(), encoding="utf-8")


def load_config(repo_root: Path | None = None, config_path: Path | None = None) -> CompressorConfig:
    """Load config/compressor.toml merged cleanly over v32.0 defaults."""
    target = config_path
    if target is None and repo_root is not None:
        candidates = [
            repo_root / "config" / "compressor.toml",
            repo_root / ".antigravity" / "compressor.toml",
        ]
        target = next((c for c in candidates if c.is_file()), None)
    if target is None or not target.is_file():
        return CompressorConfig()
    try:
        raw = target.read_text(encoding="utf-8", errors="replace")
        parsed = tomllib.loads(raw)
        return CompressorConfig(data=_deep_merge(DEFAULT_CONFIG_DICT, parsed))
    except Exception:
        return CompressorConfig()
