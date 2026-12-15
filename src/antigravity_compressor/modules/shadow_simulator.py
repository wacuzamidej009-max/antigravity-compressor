"""ShadowSimulator: offline benchmark measuring compression, anchor retention, and KV-cache hits."""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class BenchmarkScenarioResult:
    name: str
    raw_tokens: int
    compressed_tokens: int
    saving_pct: float
    anchor_retention_pct: float
    kv_cache_hit: bool
    redacted_secrets: int
    latency_ms: float


@dataclass(frozen=True)
class ShadowBenchmarkReport:
    repo_root: str
    scenarios: list[BenchmarkScenarioResult] = field(default_factory=list)
    mean_saving_pct: float = 0.0
    min_anchor_retention_pct: float = 100.0
    kv_hit_rate_pct: float = 0.0
    mean_latency_ms: float = 0.0


class ShadowSimulator:
    """Runs realistic offline compression scenarios on any repository without calling external LLMs."""

    DEFAULT_SCENARIOS: tuple[tuple[str, str, str], ...] = (
        (
            "bugfix_with_traceback",
            "Исправь проверку путей в `ResilientPatchApplier` (src/antigravity_compressor/app/patch_applier.py) и проверь --maxfail=1",
            (
                "Traceback (most recent call last):\n"
                '  File "/usr/lib/python3.12/site-packages/pytest/runner.py", line 114, in runtest\n'
                "    item.runtest()\n"
                '  File "src/antigravity_compressor/app/patch_applier.py", line 42, in _safe_target\n'
                "    raise FileNotFoundError('outside repo')\n"
                "FAILED tests/test_v31_5_step4_orchestrator.py::test_patch_apply - AssertionError: 401 != 200\n"
                + ("collecting ... skipped redundant noise line\n" * 60)
                + "1 failed, 24 passed in 0.42s\n"
            ),
        ),
        (
            "security_secret_redaction",
            "Проведи security audit в `SecretSanitizerAgent` (secret_sanitizer.py) и убедись что sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 не утекает",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF1234567890\n"
            "WARNING: token leak detected in gateway.py\n" * 20,
        ),
        (
            "kv_cache_followup",
            "Оптимизируй `PrefixCacheGuard` в prefix_cache_guard.py и проверь `ROIDashboard` в roi_dashboard.py",
            "pytest -q\n24 passed in 0.35s\n",
        ),
        (
            "json_log_and_schema",
            "Обнови `SchemaCompactor` (schema_compactor.py) и `ContextPruner` для компактной обработки OpenAPI и SQL DDL",
            "[\n"
            + ",\n".join(
                f'  {{"id": {i}, "file": "src/mod_{i % 5}.py", "status": "ok", "tokens": {1200 + i * 17}}}'
                for i in range(45)
            )
            + "\n]",
        ),
    )

    def run(
        self,
        repo_root: Path,
        scenarios: tuple[tuple[str, str, str], ...] | None = None,
    ) -> ShadowBenchmarkReport:
        from ..app.orchestrator import AppOrchestrator
        from ..core.project_registry import ProjectRegistry

        target_root = repo_root.resolve()
        suite = scenarios or self.DEFAULT_SCENARIOS
        results: list[BenchmarkScenarioResult] = []

        with tempfile.TemporaryDirectory() as tmp:
            reg = ProjectRegistry(Path(tmp) / "bench_registry.json")
            reg.register_project(target_root, alias=target_root.name, auto_init=False)
            reg.switch_project(target_root.name)
            orch = AppOrchestrator(registry=reg)
            # Reset prefix cache in isolated temp file via monkey-configured cache path
            isolated_prefix = Path(tmp) / "bench_prefix_cache.json"

            for name, order, logs in suite:
                t0 = time.perf_counter()
                preview = orch.preview_packet(
                    order_text=order,
                    logs_text=logs,
                    prefix_cache_path_override=isolated_prefix,
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                results.append(
                    BenchmarkScenarioResult(
                        name=name,
                        raw_tokens=preview.budget_report.raw_input_tokens,
                        compressed_tokens=preview.budget_report.total_tokens,
                        saving_pct=preview.budget_report.saved_pct,
                        anchor_retention_pct=preview.anchor_retention_pct,
                        kv_cache_hit=preview.kv_cache_hit,
                        redacted_secrets=preview.redacted_secrets,
                        latency_ms=elapsed_ms,
                    )
                )

        n = max(1, len(results))
        mean_saving = round(sum(r.saving_pct for r in results) / n, 1)
        min_retention = min((r.anchor_retention_pct for r in results), default=100.0)
        kv_hits = sum(1 for r in results if r.kv_cache_hit)
        kv_rate = round((kv_hits / n) * 100.0, 1)
        mean_latency = round(sum(r.latency_ms for r in results) / n, 2)

        return ShadowBenchmarkReport(
            repo_root=str(target_root),
            scenarios=results,
            mean_saving_pct=mean_saving,
            min_anchor_retention_pct=min_retention,
            kv_hit_rate_pct=kv_rate,
            mean_latency_ms=mean_latency,
        )
