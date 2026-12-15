"""4-tier RouterEgress, QuotaCircuitBreaker, AdaptiveBudgeter, SwarmDecomposer, and PromptDistiller."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

from ..modules.symbol_graph import SymbolGraph

_HEAVY_KEYWORDS = (
    "architecture",
    "migration",
    "security",
    "audit",
    "redesign",
    "distributed",
    "concurrency",
    "архитектур",
    "миграц",
    "безопасност",
    "аудит",
    "перепиши",
)

_CONSTRAINT_HINTS = (
    ("test", "Update or preserve passing unit tests"),
    ("api", "Preserve existing public API signatures"),
    ("utf", "Use UTF-8 encoding with errors='replace'"),
    ("windows", "Ensure Windows compatibility"),
    ("безопас", "Enforce strict path and secret safety"),
    ("тест", "Keep existing tests passing"),
)


@dataclass(frozen=True)
class DistilledTask:
    goal: str
    constraints: list[str] = field(default_factory=list)
    mode: str = "rule_based"


class PromptDistiller:
    """Packs noisy user prompts into clean structured {goal, constraints} with zero-dep fallback."""

    def distill(self, raw_prompt: str, logs_text: str = "") -> DistilledTask:
        cleaned = re.sub(r"\s+", " ", raw_prompt).strip()
        # Strip polite conversational filler at sentence start
        cleaned = re.sub(
            r"^(?:привет[,!.\s]*|пожалуйста[,!.\s]*|можешь ли ты\s+|помоги\s+|hello[,!.\s]*|please\s+)+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        goal = cleaned or raw_prompt.strip()

        combined = f"{raw_prompt} {logs_text}".lower()
        constraints: list[str] = ["Return minimal SEARCH/REPLACE or unified diff only"]
        for needle, rule in _CONSTRAINT_HINTS:
            if needle in combined and rule not in constraints:
                constraints.append(rule)
        return DistilledTask(goal=goal, constraints=constraints[:5], mode="rule_based")


@dataclass(frozen=True)
class BudgetAllocation:
    code_chars: int
    log_chars: int
    state_chars: int
    total_token_cap: int


class AdaptiveBudgeter:
    """Dynamically allocates token/char budgets across code, logs, and state per complexity & route."""

    def allocate(
        self,
        route_target: str,
        has_logs: bool,
        file_count: int,
        base_code_chars: int = 14000,
        base_log_chars: int = 4000,
        base_state_chars: int = 1500,
    ) -> BudgetAllocation:
        if route_target == "local_ollama":
            code_chars = min(base_code_chars, 5000)
            log_chars = min(base_log_chars, 1800) if has_logs else 0
            state_chars = min(base_state_chars, 900)
            return BudgetAllocation(code_chars, log_chars, state_chars, total_token_cap=2600)

        if route_target == "gemini_api":
            code_chars = int(base_code_chars * (0.85 if has_logs else 1.0))
            log_chars = base_log_chars if has_logs else 0
            return BudgetAllocation(code_chars, log_chars, base_state_chars, total_token_cap=5200)

        # Heavy Antigravity route: expand slightly for multi-file tasks, keep tight if logs present
        factor = 1.1 if file_count >= 3 and not has_logs else (0.9 if has_logs else 1.0)
        return BudgetAllocation(
            code_chars=int(base_code_chars * factor),
            log_chars=base_log_chars if has_logs else 0,
            state_chars=base_state_chars,
            total_token_cap=6500,
        )


class QuotaCircuitBreaker:
    """Protects external API / Antigravity quota from runaway retry loops."""

    def __init__(self, max_failures: int = 3, cooldown_seconds: int = 120) -> None:
        self.max_failures = max_failures
        self.cooldown_seconds = cooldown_seconds
        self._consecutive_failures = 0
        self._tripped_until = 0.0

    def record_failure(self, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.max_failures:
            self._tripped_until = ts + self.cooldown_seconds
            return True
        return False

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._tripped_until = 0.0

    def is_open(self, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        if self._tripped_until > ts:
            return True
        if self._tripped_until > 0 and ts >= self._tripped_until:
            self._consecutive_failures = 0
            self._tripped_until = 0.0
        return False


@dataclass(frozen=True)
class RouteDecision:
    tier: str  # "semantic_cache" | "local_ollama" | "gemini_api" | "antigravity"
    reason: str
    circuit_breaker_tripped: bool = False


class RouterEgress:
    """4-tier cascade: semantic_cache -> local_ollama -> gemini_api -> antigravity."""

    def __init__(
        self,
        max_local_chars: int = 2500,
        circuit_breaker: QuotaCircuitBreaker | None = None,
    ) -> None:
        self.max_local_chars = max_local_chars
        self.circuit_breaker = circuit_breaker or QuotaCircuitBreaker()

    def route(
        self,
        prompt_text: str,
        target_file_count: int,
        compressed_chars: int,
        semantic_cache_hit: bool = False,
        ollama_available: bool = False,
        gemini_available: bool | None = None,
        now: float | None = None,
    ) -> RouteDecision:
        if semantic_cache_hit:
            return RouteDecision(tier="semantic_cache", reason="L1/L2 semantic cache hit (0 external tokens)")

        if self.circuit_breaker.is_open(now=now):
            return RouteDecision(
                tier="local_ollama",
                reason="QuotaCircuitBreaker open after consecutive failures; forcing local fallback",
                circuit_breaker_tripped=True,
            )

        lower = prompt_text.lower()
        is_heavy = any(kw in lower for kw in _HEAVY_KEYWORDS) or target_file_count >= 4

        if not is_heavy and target_file_count <= 1 and compressed_chars <= self.max_local_chars and ollama_available:
            return RouteDecision(tier="local_ollama", reason="Single-file routine task within local char cap")

        has_gemini = bool(os.environ.get("GEMINI_API_KEY")) if gemini_available is None else gemini_available
        if not is_heavy and target_file_count <= 3 and has_gemini:
            return RouteDecision(tier="gemini_api", reason="Medium cross-file task routed to Gemini buffer")

        return RouteDecision(
            tier="antigravity",
            reason="Complex or primary IDE delivery task routed to Antigravity",
        )


class SwarmDecomposerAgent:
    """Splits multi-file tasks into isolated sub-packets using SymbolGraph connected components."""

    @staticmethod
    def decompose(candidate_files: list[str], symbol_graph: SymbolGraph) -> list[list[str]]:
        if len(candidate_files) <= 1:
            return [candidate_files] if candidate_files else []
        return symbol_graph.connected_components(candidate_files)
