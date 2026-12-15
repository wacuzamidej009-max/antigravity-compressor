"""Core contracts, guards, registries, and configuration for antigravity-compressor."""

from __future__ import annotations

from .anchor_guard import Anchor, AnchorGuard, AnchorType, IntegrityGate, IntegrityReport
from .budget_simulator import BudgetAuditReport, ExactTokenMeter, PromptBudgetSimulator, SectionMetric
from .config import CompressorConfig, load_config
from .optional_deps import OptionalDeps
from .packet_ir import PacketIR
from .prefix_cache_guard import PrefixCacheGuard, PrefixEnvelope
from .project_registry import ProjectEntry, ProjectRegistry
from .prompt_firewall import FirewallAlert, FirewallScanResult, PromptFirewallAgent
from .secret_sanitizer import SanitizationResult, SecretSanitizerAgent
from .skill_loader import LazySkillLoader, LoadedSkill
from .storage import compress_blob, decompress_blob

__all__ = [
    "Anchor",
    "AnchorGuard",
    "AnchorType",
    "BudgetAuditReport",
    "CompressorConfig",
    "ExactTokenMeter",
    "FirewallAlert",
    "FirewallScanResult",
    "IntegrityGate",
    "IntegrityReport",
    "LazySkillLoader",
    "LoadedSkill",
    "OptionalDeps",
    "PacketIR",
    "PrefixCacheGuard",
    "PrefixEnvelope",
    "ProjectEntry",
    "ProjectRegistry",
    "PromptBudgetSimulator",
    "PromptFirewallAgent",
    "SanitizationResult",
    "SecretSanitizerAgent",
    "SectionMetric",
    "compress_blob",
    "decompress_blob",
    "load_config",
]
