"""AppOrchestrator: full 11-stage UnifiedCompressionPipeline wired into Antigravity Commander."""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

from ..agents.compression_tuner import AdaptiveCompressionTuner, TuningRecommendation
from ..agents.critic_agent import PreFlightCriticAgent
from ..agents.router_egress import PromptDistiller, QuotaCircuitBreaker, RouterEgress
from ..agents.speculative_router import (
    OPENAI_COMPAT_PRESETS,
    GeminiClient,
    OllamaClient,
    OpenAICompatibleClient,
    SpeculativeRouter,
)
from ..agents.state_compactor import StateCompactorAgent
from ..core.anchor_guard import AnchorGuard, IntegrityGate
from ..core.budget_simulator import ExactTokenMeter, PromptBudgetSimulator
from ..core.config import CompressorConfig, load_config
from ..core.optional_deps import OptionalDeps
from ..core.packet_ir import PacketIR
from ..core.prefix_cache_guard import PrefixCacheGuard
from ..core.project_registry import ProjectEntry, ProjectRegistry
from ..core.prompt_firewall import PromptFirewallAgent
from ..core.secret_sanitizer import SecretSanitizerAgent
from ..core.skill_loader import LazySkillLoader
from ..modules.antigravity_bridge import AntigravityBridge, DeliveryMode
from ..modules.ast_slicer import ASTSlicer
from ..modules.context_pruner import ContextPruner
from ..modules.document_compactor import DOC_EXTENSIONS, PageIndexRetriever
from ..modules.git_delta_context import GitDeltaExtractor
from ..modules.git_hooks import BackgroundIndexerHook
from ..modules.memory_store import ProjectMemoryStore
from ..modules.response_catcher import CaughtResponse, ResponseCatcher
from ..modules.roi_dashboard import ROIDashboard
from ..modules.schema_compactor import SchemaCompactor
from ..modules.semantic_cache import SqliteVecSemanticCache
from ..modules.symbol_graph import SymbolGraph
from ..modules.test_impact import TestImpactMapper
from ..modules.tool_interceptor import ToolOutputInterceptor
from ..modules.trace_exporter import TraceExporter
from .backend_protocol import (
    CommandExecutionResult,
    PatchApplyResult,
    PreviewResult,
    SpeculativeRunResult,
)
from .patch_applier import ResilientPatchApplier
from .telemetry_logger import TelemetryLogger


class AppOrchestrator:
    """Complete end-to-end 11-stage orchestrator for Antigravity Commander (v32.0)."""

    def __init__(
        self,
        registry: ProjectRegistry | None = None,
        bridge_factory=None,
    ) -> None:
        self.registry = registry or ProjectRegistry()
        self._bridge_factory = bridge_factory
        self._last_secret_map: dict[str, str] = {}
        self._last_pii_map: dict[str, str] = {}
        self.anchor_guard = AnchorGuard()
        self.distiller = PromptDistiller()
        self.critic = PreFlightCriticAgent()
        self.meter = ExactTokenMeter()

    def _make_bridge(self, root: Path, cfg: CompressorConfig) -> AntigravityBridge:
        if self._bridge_factory is not None:
            return self._bridge_factory(root)
        hints = tuple(cfg.get("bridge", "window_title_hints", ["Antigravity", "Anti-Gravity"]))
        focus_delay = int(cfg.get("bridge", "focus_delay_ms", 220))
        paste_delay = int(cfg.get("bridge", "paste_delay_ms", 120))
        return AntigravityBridge(
            root,
            window_title_hints=hints,
            focus_delay_ms=focus_delay,
            paste_delay_ms=paste_delay,
        )

    def list_projects(self) -> list[ProjectEntry]:
        return self.registry.list_projects()

    def get_active_project(self) -> ProjectEntry | None:
        return self.registry.get_active()

    def register_project(self, path: Path, alias: str | None = None) -> ProjectEntry:
        entry = self.registry.register_project(path, alias=alias, auto_init=True)
        return self.registry.switch_project(entry.alias)

    def switch_project(self, alias_or_path: str) -> ProjectEntry:
        return self.registry.switch_project(alias_or_path)

    def remove_project(self, alias: str) -> bool:
        return self.registry.remove_project(alias)

    def load_project_config(self) -> CompressorConfig:
        project = self.registry.get_active()
        return load_config(Path(project.root_path)) if project else load_config()

    def save_project_config(self, cfg: CompressorConfig) -> Path:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Не выбран активный проект.")
        target = Path(project.root_path) / "config" / "compressor.toml"
        cfg.save(target)
        return target

    def probe_bridge(self) -> tuple[bool, str]:
        project = self.registry.get_active()
        root = Path(project.root_path) if project else Path.cwd()
        cfg = load_config(root)
        bridge = self._make_bridge(root, cfg)
        found = bridge.probe_target_window()
        if found:
            return True, f"Обнаружено окно Antigravity: «{found[1]}»"
        return False, "Окно Antigravity не обнаружено (будет использован буфер обмена и очередь)."

    def manage_git_hooks(self, install: bool = True) -> list[str]:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Не выбран активный проект.")
        hooks = BackgroundIndexerHook(Path(project.root_path))
        return hooks.install() if install else hooks.uninstall()

    def get_recent_queue(self, limit: int = 10) -> list[dict]:
        project = self.registry.get_active()
        if not project:
            return []
        root = Path(project.root_path)
        cfg = load_config(root)
        return self._make_bridge(root, cfg).queue.list_recent(limit=limit)

    def _run_pipeline(
        self,
        project: ProjectEntry,
        order_text: str,
        logs_text: str,
        prefix_cache_path_override: Path | None = None,
        use_semantic_cache: bool = True,
    ) -> PreviewResult:
        root = Path(project.root_path)
        ag_dir = root / ".antigravity"
        cfg = load_config(root)

        # Stage 1: SecretSanitizerAgent + PromptFirewallAgent (secrets, PII, indirect prompt-injection defense)
        sanitize_enabled = bool(cfg.get("security", "sanitize_secrets", True))
        sanitizer = SecretSanitizerAgent()
        if sanitize_enabled:
            order_san = sanitizer.sanitize(order_text.strip())
            logs_san = sanitizer.sanitize(logs_text.strip())
            clean_order = order_san.sanitized_text
            clean_logs = logs_san.sanitized_text
        else:
            clean_order = order_text.strip()
            clean_logs = logs_text.strip()

        firewall = PromptFirewallAgent(
            redact_pii=bool(cfg.get("security", "redact_pii", True)),
            neutralize_injections=bool(cfg.get("security", "neutralize_prompt_injections", True)),
        )
        fw_order = firewall.scan_untrusted_text(clean_order)
        fw_logs = firewall.scan_untrusted_text(clean_logs)
        clean_order = fw_order.sanitized_text
        clean_logs = fw_logs.sanitized_text
        self._last_pii_map = firewall.active_pii_map

        # Stage 2: Incremental SymbolGraph + L1/L2 Semantic Cache check
        graph = SymbolGraph(root)
        try:
            graph.refresh()
            repo_ast_hash = graph.compute_repo_ast_hash()

            sem_cache_enabled = use_semantic_cache and bool(cfg.get("semantic_cache", "enabled", True))
            sem_cache = SqliteVecSemanticCache(
                ag_dir / "semantic_cache.db",
                similarity_threshold=float(cfg.get("semantic_cache", "similarity_threshold", 0.88)),
                ttl_seconds=int(cfg.get("semantic_cache", "ttl_seconds", 3600)),
            )
            cache_hit_obj = (
                sem_cache.get(repo_ast_hash, f"{clean_order}\n{clean_logs}")
                if sem_cache_enabled
                else None
            )

            # Stage 3: AnchorGuard (extract indestructible anchors before compression)
            anchors = self.anchor_guard.extract(clean_order, clean_logs)
            anchor_values = AnchorGuard.to_force_tokens(anchors)

            # Stage 4: StateCompactor + PrefixCacheGuard (freeze [SYSTEM_RULES] + [PROJECT_STATE])
            rules_file = root / ".antigravityrules"
            rules = (
                rules_file.read_text(encoding="utf-8", errors="replace").strip()
                if rules_file.is_file()
                else "Return minimal SEARCH/REPLACE (with FILE: path) or unified diff only. No prose or recap."
            )
            state_file = ag_dir / "STATE.md"
            napkin_file = ag_dir / "NAPKIN.md"
            state_raw = (
                state_file.read_text(encoding="utf-8", errors="replace")
                if state_file.is_file()
                else f"# Project: {project.alias}"
            )
            napkin_raw = (
                napkin_file.read_text(encoding="utf-8", errors="replace") if napkin_file.is_file() else ""
            )

            state_compactor = StateCompactorAgent(
                max_state_chars=int(cfg.get("state", "max_state_chars", 1500)),
                max_napkin_chars=int(cfg.get("state", "max_napkin_chars", 600)),
                similarity_threshold=float(cfg.get("state", "napkin_similarity_threshold", 0.72)),
            )
            compact_state = state_compactor.compact_state(state_raw)
            compact_napkin = state_compactor.compact_napkin(napkin_raw)
            combined_state = (
                f"{compact_state}\n\n[NAPKIN_RULES]\n{compact_napkin}".strip()
                if compact_napkin
                else compact_state
            )

            prefix_file = prefix_cache_path_override or (
                root / str(cfg.get("prefix_cache", "state_file", ".antigravity/prefix_cache.json"))
            )
            guard = PrefixCacheGuard(
                prefix_file,
                ttl_seconds=int(cfg.get("prefix_cache", "ttl_seconds", 300)),
                flush_delta_chars=int(cfg.get("prefix_cache", "flush_delta_chars", 600)),
            )
            prefix_env = guard.build_prefix(system_rules=rules, current_state=combined_state)

            # Stage 5: LazySkillLoader (at most 1 atomic micro-skill <= 400 chars)
            skill_loader = LazySkillLoader(root, max_skill_chars=int(cfg.get("state", "max_skill_chars", 400)))
            loaded_skill = skill_loader.select_skill(clean_order)

            # Stage 6: GitDeltaExtractor + SymbolGraph ranking + ASTSlicer + SchemaCompactor + TestImpactMapper
            git_delta = (
                GitDeltaExtractor(root).extract()
                if bool(cfg.get("slicer", "include_git_delta", True))
                else None
            )
            ranked_files = graph.rank_files(
                query_text=f"{clean_order} {clean_logs}",
                anchors=anchor_values,
                git_modified=git_delta.modified_files if git_delta else None,
                top_k=int(cfg.get("slicer", "max_target_files", 3))
                + int(cfg.get("slicer", "max_skeleton_files", 3)),
            )
            ranked_paths = [rf.rel_path for rf in ranked_files]
            file_scores = {rf.rel_path: rf.score for rf in ranked_files}
            symbols_by_file = {}
            for rf in ranked_files:
                matched_set = set(rf.matched_symbols)
                if matched_set:
                    all_syms = graph.get_file_symbols(rf.rel_path)
                    symbols_by_file[rf.rel_path] = [s for s in all_syms if s.name in matched_set]
                else:
                    symbols_by_file[rf.rel_path] = []

            schema_compactor = (
                SchemaCompactor(max_schema_chars=int(cfg.get("schema_compactor", "max_schema_chars", 3000)))
                if bool(cfg.get("schema_compactor", "enabled", True))
                else None
            )
            slicer = ASTSlicer(
                repo_root=root,
                target_window_lines=int(cfg.get("slicer", "target_window_lines", 35)),
                max_total_slice_chars=int(cfg.get("slicer", "max_total_slice_chars", 14000)),
                reference_format=str(cfg.get("slicer", "reference_format", "symbolic_ir")),
            )
            slice_res = slicer.build_slices(
                ranked_rel_paths=ranked_paths,
                symbols_by_file=symbols_by_file,
                query_and_logs=f"{clean_order}\n{clean_logs}",
                max_target_files=int(cfg.get("slicer", "max_target_files", 3)),
                max_skeleton_files=int(cfg.get("slicer", "max_skeleton_files", 3)),
                schema_compactor=schema_compactor,
                file_scores=file_scores,
                target_score_ratio=float(cfg.get("slicer", "target_score_ratio", 0.42)),
            )

            # Sanitize code slices too in case any hardcoded credential exists in repository files
            slices_text = slice_res.rendered_slices
            if sanitize_enabled and slices_text:
                slices_text = sanitizer.sanitize(slices_text).sanitized_text

            # Stage 7: PreFlightCriticAgent (missing called signatures from SymbolGraph via batch SQL)
            preflight_block = ""
            if bool(cfg.get("slicer", "use_preflight_critic", True)) and slices_text:
                preflight_block = self.critic.collect_missing_signatures(
                    code_slices=slices_text,
                    included_files=slice_res.target_files + slice_res.skeleton_files,
                    symbol_graph=graph,
                )
        finally:
            graph.close()

        # Impacted unit test signatures
        tests_block = ""
        if bool(cfg.get("test_impact", "enabled", True)):
            test_mapper = TestImpactMapper(
                root,
                tests_dir=str(cfg.get("test_impact", "tests_dir", "tests")),
                max_impacted_tests=int(cfg.get("test_impact", "max_impacted_tests", 5)),
                max_test_chars=int(cfg.get("test_impact", "max_test_chars", 1500)),
            )
            changed_syms = [
                a for a in anchor_values if "." not in a and "/" not in a and not a.startswith("-")
            ]
            impacted = test_mapper.find_impacted_tests(
                slice_res.target_files or ranked_paths[:2], changed_syms
            )
            tests_block = test_mapper.render_for_slices(impacted)

        # Stage 8: ContextPruner + ToolOutputInterceptor for logs
        compressed_logs = ""
        if clean_logs:
            pruner = ContextPruner(
                max_log_chars=int(cfg.get("pruner", "max_log_chars", 4000)),
                strip_vendor_tracebacks=bool(cfg.get("pruner", "strip_vendor_tracebacks", True)),
                convert_json_records_to_tsv=bool(cfg.get("pruner", "convert_json_records_to_tsv", True)),
            )
            pruned = pruner.prune(clean_logs, force_tokens=anchor_values)
            if pruned.startswith("[TSV_TABLE]"):
                compressed_logs = pruned
            else:
                interceptor = ToolOutputInterceptor(
                    max_summary_lines=int(cfg.get("tool_interceptor", "max_summary_lines", 15)),
                    deduplicate_errors=bool(cfg.get("tool_interceptor", "deduplicate_errors", True)),
                )
                compressed_logs = interceptor.compress_output("terminal_log", pruned)

        # Stage 9: PromptDistiller + Memory Recall + PageIndex Docs + PacketIR + 4-tier RouterEgress
        distilled = self.distiller.distill(clean_order, clean_logs)
        slice_parts = [p for p in (slices_text, preflight_block, tests_block) if p]

        # Recall relevant long-term episodic memories (Mem0/Letta style) without mutating frozen prefix
        if bool(cfg.get("memory", "enabled", True)):
            mem_block = ProjectMemoryStore(root).render_recall_block(
                query_text=clean_order,
                target_files=slice_res.target_files,
                top_k=int(cfg.get("memory", "max_recall_items", 4)),
                max_chars=int(cfg.get("memory", "max_recall_chars", 500)),
            )
            if mem_block:
                slice_parts.append(mem_block)

        # Vectorless PageIndex retrieval for any referenced local document (.md/.docx/.xlsx/.html/.pdf)
        doc_raw_chars = 0
        if bool(cfg.get("documents", "enabled", True)):
            doc_retriever = PageIndexRetriever(
                max_chars=int(cfg.get("documents", "max_doc_chars", 3500)),
                top_k_sections=int(cfg.get("documents", "top_k_sections", 3)),
            )
            seen_docs: set[str] = set()
            for candidate in re.findall(r"[\w./\\-]+\.(?:md|txt|rst|html|htm|csv|docx|xlsx|pdf)", clean_order, flags=re.IGNORECASE):
                rel_doc = candidate.replace("\\", "/")
                if rel_doc in seen_docs:
                    continue
                doc_path = (root / rel_doc).resolve()
                if doc_path.is_relative_to(root) and doc_path.is_file() and doc_path.suffix.lower() in DOC_EXTENSIONS:
                    try:
                        p_res = doc_retriever.retrieve_from_file(doc_path, query=clean_order, anchors=anchor_values)
                        slice_parts.append(p_res.rendered_context)
                        doc_raw_chars += p_res.raw_chars
                        seen_docs.add(rel_doc)
                    except Exception:
                        continue
                if len(seen_docs) >= 2:
                    break

        if git_delta and git_delta.compact_diff:
            slice_parts.append(f"[GIT_DELTA]\n{git_delta.compact_diff}")

        packet = PacketIR(
            raw_prompt=clean_order,
            goal=distilled.goal,
            constraints=distilled.constraints,
            locked_anchors=anchor_values,
            system_rules=rules,
            state_snapshot=combined_state,
            frozen_prefix=prefix_env.frozen_prefix,
            delta_state=prefix_env.delta_state,
            active_skill=loaded_skill.content if loaded_skill else "",
            target_slices=slice_parts,
            compressed_logs=compressed_logs,
            project_alias=project.alias,
            project_stack=project.stack,
            project_branch=project.git_branch,
            redacted_secret_count=len(sanitizer.active_map),
            kv_cache_hit=prefix_env.cache_hit,
            semantic_cache_hit=bool(cache_hit_obj and cache_hit_obj.hit),
            wire_format=str(cfg.get("slicer", "wire_format", "standard")),
        )
        rendered = packet.render_for_llm()

        router = RouterEgress(max_local_chars=int(cfg.get("router", "max_local_chars", 2500)))
        route_dec = router.route(
            prompt_text=clean_order,
            target_file_count=len(slice_res.target_files),
            compressed_chars=len(rendered),
            semantic_cache_hit=bool(cache_hit_obj and cache_hit_obj.hit),
            ollama_available=OptionalDeps.has_binary("ollama"),
        )
        packet.route_target = route_dec.tier

        # Stage 10: IntegrityGate — 100% deterministic anchor preservation
        integrity = IntegrityGate.enforce(rendered, anchors)
        final_prompt = integrity.final_text

        # Stage 11: True raw baseline vs compressed budget audit
        # True raw baseline = full contents of candidate files + raw state/napkin + raw logs + raw order + rules
        raw_files_text_chars = slice_res.raw_combined_chars + doc_raw_chars
        # Also account for full test files that TestImpactMapper summarized
        if tests_block and (root / "tests").is_dir():
            for tf_line in tests_block.splitlines():
                if tf_line.startswith("# "):
                    rel_tf = tf_line[2:].split(" (", 1)[0].strip()
                    tf_path = root / rel_tf
                    if tf_path.is_file():
                        raw_files_text_chars += len(tf_path.read_text(encoding="utf-8", errors="replace"))

        raw_non_code = f"{rules}\n{state_raw}\n{napkin_raw}\n{order_text}\n{logs_text}"
        raw_tokens_total = self.meter.count_tokens(raw_non_code) + max(0, raw_files_text_chars // 4)
        # Ensure raw baseline is never below compressed tokens when repo is nearly empty
        compressed_tokens_now = self.meter.count_tokens(final_prompt)
        effective_raw_tokens = max(raw_tokens_total, compressed_tokens_now)

        budget_sim = PromptBudgetSimulator(
            max_tokens=int(cfg.get("budget", "max_tokens", 6000)),
            dominant_non_code_pct=float(cfg.get("budget", "dominant_non_code_pct", 40.0)),
            dominant_code_pct=float(cfg.get("budget", "dominant_code_pct", 75.0)),
        )
        budget = budget_sim.analyze(final_prompt, raw_input_tokens_override=effective_raw_tokens)

        self._last_secret_map = sanitizer.active_map
        if sem_cache_enabled and not (cache_hit_obj and cache_hit_obj.hit):
            sem_cache.put(repo_ast_hash, f"{clean_order}\n{clean_logs}", final_prompt, route_dec.tier)

        return PreviewResult(
            project_alias=project.alias,
            compressed_prompt=final_prompt,
            budget_report=budget,
            kv_cache_hit=prefix_env.cache_hit,
            route_tier=route_dec.tier,
            anchor_retention_pct=integrity.retention_pct,
            redacted_secrets=len(sanitizer.active_map),
            semantic_cache_hit=bool(cache_hit_obj and cache_hit_obj.hit),
            target_files=slice_res.target_files,
        )

    def preview_packet(
        self,
        order_text: str,
        logs_text: str = "",
        prefix_cache_path_override: Path | None = None,
    ) -> PreviewResult:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Сначала добавьте и выберите папку проекта.")
        if not order_text.strip():
            raise ValueError("Введите текст приказа перед обработкой.")
        return self._run_pipeline(
            project=project,
            order_text=order_text,
            logs_text=logs_text,
            prefix_cache_path_override=prefix_cache_path_override,
        )

    def process_and_send(
        self,
        order_text: str,
        logs_text: str,
        mode: DeliveryMode,
    ) -> CommandExecutionResult:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Сначала добавьте и выберите папку проекта.")
        if not order_text.strip():
            raise ValueError("Введите текст приказа перед отправкой.")

        root = Path(project.root_path)
        cfg = load_config(root)
        t0 = time.perf_counter()
        preview = self._run_pipeline(project=project, order_text=order_text, logs_text=logs_text)

        TelemetryLogger(root).log_run(
            route=preview.route_tier,
            raw_tokens=preview.budget_report.raw_input_tokens,
            compressed_tokens=preview.budget_report.total_tokens,
            packet_text=preview.compressed_prompt,
        )

        bridge = self._make_bridge(root, cfg)
        delivery = bridge.deliver(
            compressed_prompt=preview.compressed_prompt,
            project_alias=project.alias,
            mode=mode,
        )
        if bool(cfg.get("observability", "trace_jsonl_enabled", True)):
            TraceExporter(root).record_span(
                name="pipeline.process_and_send",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                status="OK" if delivery.ok else "ERROR",
                attributes={
                    "project": project.alias,
                    "route": preview.route_tier,
                    "raw_tokens": preview.budget_report.raw_input_tokens,
                    "compressed_tokens": preview.budget_report.total_tokens,
                    "saving_pct": preview.budget_report.saved_pct,
                    "kv_cache_hit": preview.kv_cache_hit,
                    "anchor_retention_pct": preview.anchor_retention_pct,
                    "redacted_secrets": preview.redacted_secrets,
                    "delivery_mode": delivery.mode_used,
                },
            )
        return CommandExecutionResult(
            project_alias=preview.project_alias,
            compressed_prompt=preview.compressed_prompt,
            budget_report=preview.budget_report,
            delivery_report=delivery,
            kv_cache_hit=preview.kv_cache_hit,
            route_tier=preview.route_tier,
            anchor_retention_pct=preview.anchor_retention_pct,
            redacted_secrets=preview.redacted_secrets,
            semantic_cache_hit=preview.semantic_cache_hit,
            target_files=preview.target_files,
        )

    def catch_reply_from_clipboard(self) -> CaughtResponse:
        project = self.registry.get_active()
        root = Path(project.root_path) if project else Path.cwd()
        cfg = load_config(root)
        bridge = self._make_bridge(root, cfg)
        raw_text = bridge.clipboard.read_text()
        if not raw_text.strip():
            return CaughtResponse("plain_text", "", [], False)

        restore = bool(cfg.get("security", "restore_secrets_on_reply", True))
        catcher = ResponseCatcher(
            strip_think_tags=bool(cfg.get("egress", "strip_think_tags", True)),
            sanitizer=SecretSanitizerAgent(self._last_secret_map) if restore else None,
        )
        caught = catcher.parse(raw_text)
        if restore and self._last_pii_map and caught.cleaned_text:
            restored = PromptFirewallAgent(initial_pii_map=self._last_pii_map).restore_pii(caught.cleaned_text)
            return CaughtResponse(
                patch_format=caught.patch_format,
                cleaned_text=restored,
                target_files=caught.target_files,
                has_applicable_patch=caught.has_applicable_patch,
            )
        return caught

    def apply_patch(self, caught: CaughtResponse, run_pytest: bool = False) -> PatchApplyResult:
        project = self.registry.get_active()
        if not project:
            return PatchApplyResult(False, "Не выбран активный проект.", [], rolled_back=False)
        if not caught.has_applicable_patch:
            return PatchApplyResult(
                False,
                "В ответе не найден патч SEARCH/REPLACE или unified diff.",
                [],
                rolled_back=False,
            )

        root = Path(project.root_path)
        cfg = load_config(root)

        safety_note = ""
        if bool(cfg.get("security", "audit_patch_safety", True)):
            unsafe_alerts = PromptFirewallAgent.audit_patch_safety(caught.cleaned_text)
            high_alerts = [a for a in unsafe_alerts if a.severity == "high"]
            if high_alerts and bool(cfg.get("security", "block_unsafe_patches", False)):
                details = "; ".join(a.detail for a in high_alerts[:3])
                return PatchApplyResult(
                    False,
                    f"Патч заблокирован PromptFirewallAgent (небезопасный код): {details}",
                    [],
                    rolled_back=False,
                )
            if unsafe_alerts:
                safety_note = " [Security warning: " + "; ".join(a.detail for a in unsafe_alerts[:2]) + "]"

        applier = ResilientPatchApplier(
            root,
            run_ruff=bool(cfg.get("verification", "run_ruff", True)),
            run_pytest=run_pytest or bool(cfg.get("verification", "run_pytest", False)),
            verify_cmd=list(cfg.get("verification", "post_apply_verify_cmd", ["pytest", "-q", "--maxfail=1"])),
        )
        report = applier.apply(
            patch_text=caught.cleaned_text,
            patch_format=caught.patch_format,
            hint_files=caught.target_files,
        )
        TelemetryLogger(root).mark_last_patch_outcome(accepted=report.ok)
        if bool(cfg.get("memory", "enabled", True)) and not report.ok:
            ProjectMemoryStore(root).remember(
                content=f"Patch rejected: {report.message[:180]}",
                kind="pitfall",
                entities=caught.target_files,
                importance=1.2,
            )
        return PatchApplyResult(
            ok=report.ok,
            message=report.message + safety_note,
            files_changed=report.files_modified,
            rolled_back=report.rolled_back,
        )

    def get_roi_report(self) -> str:
        project = self.registry.get_active()
        if not project:
            return "Выберите проект для просмотра статистики экономии (ROI)."
        root = Path(project.root_path)
        cfg = load_config(root)
        usd_rate = float(cfg.get("project", "usd_per_1m_input_tokens", 3.0))
        return ROIDashboard(root, usd_per_1m_input_tokens=usd_rate).render_text()

    def calibrate_compression(self) -> TuningRecommendation:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Не выбран активный проект.")
        root = Path(project.root_path)
        cfg = load_config(root)
        tuner = AdaptiveCompressionTuner(root / ".antigravity" / "history.db")
        rec = tuner.evaluate(
            current_window_lines=int(cfg.get("slicer", "target_window_lines", 35)),
            current_llmlingua_rate=float(cfg.get("pruner", "llmlingua_rate", 0.45)),
        )
        tuner.apply_to_toml(root / "config" / "compressor.toml", rec)
        return rec

    def build_live_clients(
        self, cfg: CompressorConfig
    ) -> tuple[OllamaClient, GeminiClient, OpenAICompatibleClient | None]:
        ollama = OllamaClient(
            base_url=str(cfg.get("router", "ollama_url", "http://127.0.0.1:11434")),
            model=str(cfg.get("router", "ollama_model", "qwen2.5-coder:7b")),
            timeout_seconds=float(cfg.get("router", "ollama_timeout_seconds", 60)),
        )
        gemini = GeminiClient(
            model=str(cfg.get("router", "gemini_model", "gemini-2.5-flash")),
            api_key_env=str(cfg.get("router", "gemini_api_key_env", "GEMINI_API_KEY")),
            base_url=str(
                cfg.get("router", "gemini_base_url", "https://generativelanguage.googleapis.com/v1beta")
            ),
            timeout_seconds=float(cfg.get("router", "gemini_timeout_seconds", 60)),
        )
        preset = str(cfg.get("router", "openai_compat_preset", "")).strip()
        compat_url = str(cfg.get("router", "openai_compat_base_url", "")).strip()
        compat_model = str(cfg.get("router", "openai_compat_model", "")).strip()
        compat_key_env = str(cfg.get("router", "openai_compat_api_key_env", "OPENROUTER_API_KEY")).strip()
        compat_timeout = float(cfg.get("router", "openai_compat_timeout_seconds", 60))

        openai_compat: OpenAICompatibleClient | None = None
        if preset and preset.lower() in OPENAI_COMPAT_PRESETS:
            openai_compat = OpenAICompatibleClient.from_preset(
                preset,
                model=compat_model or None,
                base_url=compat_url or None,
                timeout_seconds=compat_timeout,
            )
        elif compat_url and compat_model:
            openai_compat = OpenAICompatibleClient(
                base_url=compat_url,
                model=compat_model,
                api_key_env=compat_key_env,
                timeout_seconds=compat_timeout,
            )
        return ollama, gemini, openai_compat

    def try_speculative_solve(
        self,
        order_text: str,
        logs_text: str = "",
        apply_on_success: bool = False,
        escalate_mode: DeliveryMode | None = None,
        ollama_client: OllamaClient | None = None,
        gemini_client: GeminiClient | None = None,
        openai_compat_client: OpenAICompatibleClient | None = None,
        run_impacted_tests: bool | None = None,
        verify_cmd: list[str] | None = None,
    ) -> SpeculativeRunResult:
        """Runs 11-stage compression then live Ollama -> OpenAI-compat -> Gemini draft & impacted-test sandbox."""
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Сначала добавьте и выберите папку проекта.")
        if not order_text.strip():
            raise ValueError("Введите текст приказа перед запуском черновика.")

        root = Path(project.root_path)
        cfg = load_config(root)
        t0 = time.perf_counter()
        preview = self._run_pipeline(project=project, order_text=order_text, logs_text=logs_text)

        default_ollama, default_gemini, default_compat = self.build_live_clients(cfg)
        ollama = ollama_client or default_ollama
        gemini = gemini_client or default_gemini
        compat = openai_compat_client or default_compat

        raw_tiers = list(cfg.get("speculative_router", "draft_tiers", ["local_ollama", "openai_compat", "gemini_api"]))
        if compat is None:
            raw_tiers = [t for t in raw_tiers if t != "openai_compat" and not t.startswith("openai_compat:")]
        tiers = tuple(raw_tiers) or ("local_ollama", "gemini_api")
        max_attempts = max(len(tiers), int(cfg.get("speculative_router", "max_draft_attempts", len(tiers))))
        escalate_on_fail = bool(cfg.get("speculative_router", "escalate_on_fail", True))
        use_sandbox_tests = (
            bool(cfg.get("speculative_router", "run_impacted_tests", True))
            if run_impacted_tests is None
            else run_impacted_tests
        )

        cb = QuotaCircuitBreaker(
            max_failures=int(cfg.get("router", "circuit_breaker_max_failures", 3)),
            cooldown_seconds=int(cfg.get("router", "circuit_breaker_cooldown_seconds", 120)),
        )
        spec_router = SpeculativeRouter(
            draft_tiers=tiers,
            max_draft_attempts=max_attempts,
            escalate_on_fail=escalate_on_fail,
            circuit_breaker=cb,
        )

        restore_secrets = bool(cfg.get("security", "restore_secrets_on_reply", True))
        resolved_verify_cmd = (
            verify_cmd
            if verify_cmd is not None
            else list(cfg.get("verification", "post_apply_verify_cmd", ["pytest", "-q", "--maxfail=1"]))
        )
        decision = spec_router.execute_live(
            compressed_prompt=preview.compressed_prompt,
            repo_root=root,
            ollama_client=ollama,
            gemini_client=gemini,
            openai_compat_client=compat,
            secret_map=self._last_secret_map if restore_secrets else None,
            run_ruff=bool(cfg.get("verification", "run_ruff", True)),
            run_pytest=use_sandbox_tests,
            verify_cmd=resolved_verify_cmd,
            tests_dir=str(cfg.get("test_impact", "tests_dir", "tests")),
            test_timeout_seconds=int(cfg.get("speculative_router", "sandbox_test_timeout_seconds", 60)),
            fallback_to_unittest=bool(cfg.get("speculative_router", "fallback_to_unittest", True)),
            apply_on_success=apply_on_success,
        )

        resolved_route = decision.resolved_by if not decision.escalated_to_antigravity else "antigravity"
        final_prompt = preview.compressed_prompt
        escalated_delivery = None
        if decision.escalated_to_antigravity and decision.diagnosis_block:
            final_prompt = f"{preview.compressed_prompt}\n\n{decision.diagnosis_block}"
            if escalate_mode is not None:
                bridge = self._make_bridge(root, cfg)
                escalated_delivery = bridge.deliver(
                    compressed_prompt=final_prompt,
                    project_alias=project.alias,
                    mode=escalate_mode,
                )

        TelemetryLogger(root).log_run(
            route=resolved_route,
            raw_tokens=preview.budget_report.raw_input_tokens,
            compressed_tokens=preview.budget_report.total_tokens,
            packet_text=final_prompt,
        )
        if bool(cfg.get("observability", "trace_jsonl_enabled", True)):
            TraceExporter(root).record_span(
                name="speculative.solve",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                status="OK" if not decision.escalated_to_antigravity else "ESCALATED",
                attributes={
                    "project": project.alias,
                    "resolved_by": decision.resolved_by,
                    "attempts": decision.attempts,
                    "raw_tokens": preview.budget_report.raw_input_tokens,
                    "compressed_tokens": preview.budget_report.total_tokens,
                    "saving_pct": preview.budget_report.saved_pct,
                    "applied_to_disk": apply_on_success and not decision.escalated_to_antigravity,
                },
            )

        return SpeculativeRunResult(
            project_alias=project.alias,
            compressed_prompt=final_prompt,
            budget_report=preview.budget_report,
            decision=decision,
            kv_cache_hit=preview.kv_cache_hit,
            applied_to_disk=apply_on_success and not decision.escalated_to_antigravity and bool(decision.patch_text),
            escalated_delivery=escalated_delivery,
            redacted_secrets=preview.redacted_secrets,
            anchor_retention_pct=preview.anchor_retention_pct,
        )

    def doctor_report(self) -> str:
        caps = OptionalDeps.capability_report()
        installed_pro = [k for k, v in caps["python_modules"].items() if v]
        missing_pro = [k for k, v in caps["python_modules"].items() if not v]
        bins = [f"{k}:{'OK' if v else 'missing'}" for k, v in caps["cli_binaries"].items()]
        cfg = self.load_project_config()
        ollama, gemini, compat = self.build_live_clients(cfg)
        ollama_ok = ollama.is_available(timeout=0.6)
        ollama_models = ollama.list_models(timeout=0.6) if ollama_ok else []
        ollama_status = (
            f"ONLINE ({ollama.base_url}, models={', '.join(ollama_models[:4]) or 'none'})"
            if ollama_ok
            else f"offline ({ollama.base_url})"
        )
        compat_status = (
            f"{'READY' if compat.is_available(timeout=0.6) else 'offline/no-key'} ({compat.provider_name} @ {compat.base_url})"
            if compat is not None
            else "not configured (presets: lmstudio, vllm, sglang, anthropic, openrouter, deepseek, groq)"
        )
        gemini_status = (
            f"READY ({gemini.model} via {gemini.api_key_env})"
            if gemini.is_available()
            else f"not set ({gemini.api_key_env}, optional)"
        )
        project = self.registry.get_active()
        mem_count = len(ProjectMemoryStore(Path(project.root_path)).list_all(limit=500)) if project else 0
        trace_sum = TraceExporter(Path(project.root_path)).summarize() if project else {"total_spans": 0}
        ok_win, win_msg = self.probe_bridge()
        try:
            import tkinter  # noqa: F401
            tk_status = "OK"
        except Exception:
            tk_status = "unavailable"

        return (
            "=== Antigravity Commander Doctor (v32.0) ===\n"
            f"Python        : {sys.version.split()[0]} ({sys.platform})\n"
            f"Tkinter GUI   : {tk_status}\n"
            f"CLI tools     : {', '.join(bins)}\n"
            f"Ollama live   : {ollama_status}\n"
            f"OpenAI-compat : {compat_status}\n"
            f"Gemini live   : {gemini_status}\n"
            f"Memory/Traces : {mem_count} episodic memories | {trace_sum['total_spans']} trace spans\n"
            f"Bridge probe  : {'OK' if ok_win else 'FALLBACK'} — {win_msg}\n"
            f"[pro] active  : {', '.join(installed_pro) if installed_pro else 'none (Pure-Python core active)'}\n"
            f"[pro] optional: {', '.join(missing_pro[:8])}{'...' if len(missing_pro) > 8 else ''}"
        )
