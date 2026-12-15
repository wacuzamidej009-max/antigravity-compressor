"""ContextQualityEvaluator: measures Retrieval Recall@K, MRR, Anchor Retention, Patchability, and Latency."""

from __future__ import annotations

import statistics
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .symbol_graph import SymbolGraph


@dataclass(frozen=True)
class EvalCase:
    name: str
    query: str
    logs: str
    expected_files: list[str]
    must_contain_snippet: str = ""


@dataclass(frozen=True)
class EvalCaseResult:
    name: str
    recall_at_k: float
    reciprocal_rank: float
    anchor_retention_pct: float
    patchable: bool
    saving_pct: float
    raw_tokens: int
    compressed_tokens: int
    latency_ms: float
    retrieved_targets: list[str]


@dataclass(frozen=True)
class ContextEvalReport:
    repo_root: str
    cases: list[EvalCaseResult] = field(default_factory=list)
    mean_recall_at_k: float = 0.0
    mrr: float = 0.0
    min_anchor_retention_pct: float = 100.0
    patchability_rate_pct: float = 100.0
    mean_saving_pct: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0


class ContextQualityEvaluator:
    """Evaluates end-to-end retrieval accuracy, SEARCH/REPLACE patchability, compression, and latency."""

    def build_auto_cases(self, repo_root: Path, max_cases: int = 6) -> list[EvalCase]:
        """Generates deterministic ground-truth eval cases directly from the repository's indexed symbols."""
        cases: list[EvalCase] = []
        with SymbolGraph(repo_root) as graph:
            graph.refresh()
            conn = graph._connect()
            rows = conn.execute(
                """
                SELECT s.rel_path, s.name, s.kind, s.lineno, s.end_lineno
                FROM symbols s
                WHERE s.rel_path NOT LIKE 'tests/%'
                  AND s.rel_path LIKE '%.py'
                  AND s.kind IN ('class', 'function')
                  AND length(s.name) >= 8
                  AND substr(s.name, 1, 1) != '_'
                ORDER BY (s.end_lineno - s.lineno) DESC, s.rel_path ASC
                """
            ).fetchall()

        seen_files: set[str] = set()
        for rel_path, sym_name, kind, lineno, end_lineno in rows:
            if rel_path in seen_files:
                continue
            p = repo_root / rel_path
            if not p.is_file():
                continue
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            if lineno < 1 or lineno > len(lines):
                continue
            snippet = lines[lineno - 1].strip()
            if not snippet or len(snippet) < 8:
                continue
            seen_files.add(rel_path)
            cases.append(
                EvalCase(
                    name=f"eval_{Path(rel_path).stem}_{sym_name}",
                    query=f"Fix bug in `{sym_name}` inside {Path(rel_path).name} and verify edge cases",
                    logs=f'File "{rel_path}", line {lineno}, in {sym_name}\nAssertionError: unexpected state',
                    expected_files=[rel_path],
                    must_contain_snippet=snippet,
                )
            )
            if len(cases) >= max_cases:
                break
        return cases

    def evaluate(
        self,
        repo_root: Path,
        cases: list[EvalCase] | None = None,
        max_cases: int = 6,
    ) -> ContextEvalReport:
        from ..app.orchestrator import AppOrchestrator
        from ..core.project_registry import ProjectRegistry

        root = repo_root.resolve()
        suite = cases if cases is not None else self.build_auto_cases(root, max_cases=max_cases)
        if not suite:
            return ContextEvalReport(repo_root=str(root))

        results: list[EvalCaseResult] = []
        with tempfile.TemporaryDirectory() as tmp:
            reg = ProjectRegistry(Path(tmp) / "eval_registry.json")
            reg.register_project(root, alias=root.name, auto_init=False)
            reg.switch_project(root.name)
            orch = AppOrchestrator(registry=reg)
            isolated_prefix = Path(tmp) / "eval_prefix_cache.json"

            for case in suite:
                t0 = time.perf_counter()
                prev = orch.preview_packet(
                    order_text=case.query,
                    logs_text=case.logs,
                    prefix_cache_path_override=isolated_prefix,
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

                expected = set(case.expected_files)
                hits = sum(1 for ef in expected if ef in prev.target_files)
                recall = hits / max(1, len(expected))

                rr = 0.0
                for rank_idx, tf in enumerate(prev.target_files, start=1):
                    if tf in expected:
                        rr = 1.0 / rank_idx
                        break

                patchable = True
                if case.must_contain_snippet:
                    patchable = case.must_contain_snippet in prev.compressed_prompt

                results.append(
                    EvalCaseResult(
                        name=case.name,
                        recall_at_k=round(recall, 3),
                        reciprocal_rank=round(rr, 3),
                        anchor_retention_pct=prev.anchor_retention_pct,
                        patchable=patchable,
                        saving_pct=prev.budget_report.saved_pct,
                        raw_tokens=prev.budget_report.raw_input_tokens,
                        compressed_tokens=prev.budget_report.total_tokens,
                        latency_ms=elapsed_ms,
                        retrieved_targets=prev.target_files,
                    )
                )

        latencies = sorted(r.latency_ms for r in results)
        p50 = round(statistics.median(latencies), 2)
        p95_idx = min(len(latencies) - 1, max(0, int(round(0.95 * (len(latencies) - 1)))))
        p95 = round(latencies[p95_idx], 2)

        return ContextEvalReport(
            repo_root=str(root),
            cases=results,
            mean_recall_at_k=round(sum(r.recall_at_k for r in results) / len(results), 3),
            mrr=round(sum(r.reciprocal_rank for r in results) / len(results), 3),
            min_anchor_retention_pct=min(r.anchor_retention_pct for r in results),
            patchability_rate_pct=round(
                sum(1 for r in results if r.patchable) / len(results) * 100.0, 1
            ),
            mean_saving_pct=round(sum(r.saving_pct for r in results) / len(results), 1),
            p50_latency_ms=p50,
            p95_latency_ms=p95,
        )
