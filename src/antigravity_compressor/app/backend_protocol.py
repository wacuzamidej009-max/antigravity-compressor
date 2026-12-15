"""CommanderBackend protocol, result models, and StandaloneCommanderBackend."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..agents.compression_tuner import AdaptiveCompressionTuner, TuningRecommendation
from ..agents.speculative_router import SpeculativeDecision
from ..core.budget_simulator import BudgetAuditReport, PromptBudgetSimulator
from ..core.prefix_cache_guard import PrefixCacheGuard
from ..core.project_registry import ProjectEntry, ProjectRegistry
from ..modules.antigravity_bridge import AntigravityBridge, DeliveryMode, DeliveryReport
from ..modules.response_catcher import CaughtResponse, ResponseCatcher
from ..modules.roi_dashboard import ROIDashboard


@dataclass(frozen=True)
class PreviewResult:
    project_alias: str
    compressed_prompt: str
    budget_report: BudgetAuditReport
    kv_cache_hit: bool
    route_tier: str = "antigravity"
    anchor_retention_pct: float = 100.0
    redacted_secrets: int = 0
    semantic_cache_hit: bool = False
    target_files: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CommandExecutionResult:
    project_alias: str
    compressed_prompt: str
    budget_report: BudgetAuditReport
    delivery_report: DeliveryReport
    kv_cache_hit: bool
    route_tier: str = "antigravity"
    anchor_retention_pct: float = 100.0
    redacted_secrets: int = 0
    semantic_cache_hit: bool = False
    target_files: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PatchApplyResult:
    ok: bool
    message: str
    files_changed: list[str]
    rolled_back: bool = False


@dataclass(frozen=True)
class SpeculativeRunResult:
    project_alias: str
    compressed_prompt: str
    budget_report: BudgetAuditReport
    decision: SpeculativeDecision
    kv_cache_hit: bool
    applied_to_disk: bool = False
    escalated_delivery: DeliveryReport | None = None
    redacted_secrets: int = 0
    anchor_retention_pct: float = 100.0


class CommanderBackend(Protocol):
    def list_projects(self) -> list[ProjectEntry]: ...
    def get_active_project(self) -> ProjectEntry | None: ...
    def register_project(self, path: Path, alias: str | None = None) -> ProjectEntry: ...
    def switch_project(self, alias_or_path: str) -> ProjectEntry: ...
    def remove_project(self, alias: str) -> bool: ...
    def preview_packet(self, order_text: str, logs_text: str) -> PreviewResult: ...
    def process_and_send(
        self, order_text: str, logs_text: str, mode: DeliveryMode
    ) -> CommandExecutionResult: ...
    def catch_reply_from_clipboard(self) -> CaughtResponse: ...
    def apply_patch(self, caught: CaughtResponse, run_pytest: bool = False) -> PatchApplyResult: ...
    def get_roi_report(self) -> str: ...
    def calibrate_compression(self) -> TuningRecommendation: ...


class StandaloneCommanderBackend:
    """Lightweight backend for immediate startup and unit testing."""

    def __init__(
        self,
        registry: ProjectRegistry | None = None,
        bridge_factory=None,
    ) -> None:
        self.registry = registry or ProjectRegistry()
        self._bridge_factory = bridge_factory or (lambda root: AntigravityBridge(root))
        self.catcher = ResponseCatcher(strip_think_tags=True)
        self.budget_sim = PromptBudgetSimulator()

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

    @staticmethod
    def _read_text_safe(path: Path, default: str = "") -> str:
        if not path.is_file():
            return default
        return path.read_text(encoding="utf-8", errors="replace").strip()

    def _build_packet(
        self, project: ProjectEntry, order_text: str, logs_text: str
    ) -> tuple[str, bool]:
        root = Path(project.root_path)
        ag_dir = root / ".antigravity"
        rules = self._read_text_safe(
            root / ".antigravityrules",
            default="Return minimal SEARCH/REPLACE or unified diff only. No prose or recap.",
        )
        state_md = self._read_text_safe(ag_dir / "STATE.md", default=f"# Project: {project.alias}")
        napkin_md = self._read_text_safe(ag_dir / "NAPKIN.md")
        combined_state = f"{state_md}\n\n[NAPKIN_RULES]\n{napkin_md}".strip() if napkin_md else state_md

        guard = PrefixCacheGuard(ag_dir / "prefix_cache.json")
        env = guard.build_prefix(system_rules=rules, current_state=combined_state)

        sections = [env.frozen_prefix]
        if env.delta_state:
            sections.append(env.delta_state)
        sections.append(
            f"[PROJECT_CONTEXT]\nproject={project.alias} | stack={','.join(project.stack)} | branch={project.git_branch}"
        )
        if logs_text.strip():
            sections.append(f"[COMPRESSED_LOGS]\n{logs_text.strip()[:4000]}")
        sections.append(f"[TASK_SPEC]\n{order_text.strip()}")
        return "\n\n".join(sections), env.cache_hit

    def preview_packet(self, order_text: str, logs_text: str) -> PreviewResult:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Сначала добавьте и выберите папку проекта.")
        clean_order = order_text.strip()
        if not clean_order:
            raise ValueError("Введите текст приказа перед обработкой.")
        compressed, kv_hit = self._build_packet(project, clean_order, logs_text)
        raw_input = f"{clean_order}\n{logs_text}".strip()
        budget = self.budget_sim.analyze(compressed, raw_input_text=raw_input)
        return PreviewResult(
            project_alias=project.alias,
            compressed_prompt=compressed,
            budget_report=budget,
            kv_cache_hit=kv_hit,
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
        clean_order = order_text.strip()
        if not clean_order:
            raise ValueError("Введите текст приказа перед отправкой.")

        compressed, kv_hit = self._build_packet(project, clean_order, logs_text)
        raw_input = f"{clean_order}\n{logs_text}".strip()
        budget = self.budget_sim.analyze(compressed, raw_input_text=raw_input)
        bridge: AntigravityBridge = self._bridge_factory(Path(project.root_path))
        delivery = bridge.deliver(compressed_prompt=compressed, project_alias=project.alias, mode=mode)
        return CommandExecutionResult(
            project_alias=project.alias,
            compressed_prompt=compressed,
            budget_report=budget,
            delivery_report=delivery,
            kv_cache_hit=kv_hit,
        )

    def catch_reply_from_clipboard(self) -> CaughtResponse:
        project = self.registry.get_active()
        root = Path(project.root_path) if project else Path.cwd()
        bridge: AntigravityBridge = self._bridge_factory(root)
        raw_text = bridge.clipboard.read_text()
        if not raw_text.strip():
            return CaughtResponse("plain_text", "", [], False)
        return self.catcher.parse(raw_text)

    def apply_patch(self, caught: CaughtResponse, run_pytest: bool = False) -> PatchApplyResult:
        if not caught.has_applicable_patch:
            return PatchApplyResult(False, "В ответе не найден патч SEARCH/REPLACE или unified diff.", [])
        project = self.registry.get_active()
        if not project:
            return PatchApplyResult(False, "Не выбран активный проект.", [])
        patch_file = Path(project.root_path) / ".antigravity" / "last_patch.diff"
        patch_file.parent.mkdir(parents=True, exist_ok=True)
        patch_file.write_text(caught.cleaned_text, encoding="utf-8")
        return PatchApplyResult(
            True,
            f"Патч ({caught.patch_format}) очищен и сохранён в {patch_file.name}.",
            caught.target_files,
            rolled_back=False,
        )

    def get_roi_report(self) -> str:
        project = self.registry.get_active()
        if not project:
            return "Выберите проект для просмотра статистики экономии (ROI)."
        return ROIDashboard(Path(project.root_path)).render_text()

    def calibrate_compression(self) -> TuningRecommendation:
        project = self.registry.get_active()
        if not project:
            raise RuntimeError("Не выбран активный проект.")
        db_path = Path(project.root_path) / ".antigravity" / "history.db"
        tuner = AdaptiveCompressionTuner(db_path)
        rec = tuner.evaluate()
        toml_path = Path(project.root_path) / "config" / "compressor.toml"
        tuner.apply_to_toml(toml_path, rec)
        return rec
