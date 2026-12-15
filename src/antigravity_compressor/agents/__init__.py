"""Autonomous agents for state compaction, pre-flight critique, routing, and self-calibration."""

from __future__ import annotations

from .compression_tuner import AdaptiveCompressionTuner, TuningRecommendation
from .critic_agent import PreFlightCriticAgent
from .router_egress import (
    AdaptiveBudgeter,
    BudgetAllocation,
    DistilledTask,
    PromptDistiller,
    QuotaCircuitBreaker,
    RouteDecision,
    RouterEgress,
    SwarmDecomposerAgent,
)
from .speculative_router import (
    OPENAI_COMPAT_PRESETS,
    GeminiClient,
    LiveTierGenerator,
    LLMGenerationResult,
    OllamaClient,
    OpenAICompatibleClient,
    ProviderRequestError,
    ProviderUnavailableError,
    SpeculativeDecision,
    SpeculativeRouter,
    TierAttempt,
    VerificationOutcome,
    verify_draft_patch_in_sandbox,
)
from .state_compactor import StateCompactorAgent

__all__ = [
    "AdaptiveBudgeter",
    "AdaptiveCompressionTuner",
    "BudgetAllocation",
    "DistilledTask",
    "GeminiClient",
    "LLMGenerationResult",
    "LiveTierGenerator",
    "OPENAI_COMPAT_PRESETS",
    "OllamaClient",
    "OpenAICompatibleClient",
    "PreFlightCriticAgent",
    "PromptDistiller",
    "ProviderRequestError",
    "ProviderUnavailableError",
    "QuotaCircuitBreaker",
    "RouteDecision",
    "RouterEgress",
    "SpeculativeDecision",
    "SpeculativeRouter",
    "StateCompactorAgent",
    "SwarmDecomposerAgent",
    "TierAttempt",
    "TuningRecommendation",
    "VerificationOutcome",
    "verify_draft_patch_in_sandbox",
]
