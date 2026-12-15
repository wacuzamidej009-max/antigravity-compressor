"""Desktop application layer: backend protocol, orchestrator, patch applier, telemetry, GUI, and bundler."""

from __future__ import annotations

from .backend_protocol import (
    CommanderBackend,
    CommandExecutionResult,
    PatchApplyResult,
    PreviewResult,
    SpeculativeRunResult,
    StandaloneCommanderBackend,
)
from .bundle_exporter import BundleExporter, BundleExportReport, BundleVerifyReport
from .orchestrator import AppOrchestrator
from .patch_applier import ResilientPatchApplier, SafeApplyReport
from .telemetry_logger import TelemetryLogger

__all__ = [
    "AppOrchestrator",
    "BundleExportReport",
    "BundleExporter",
    "BundleVerifyReport",
    "CommandExecutionResult",
    "CommanderBackend",
    "PatchApplyResult",
    "PreviewResult",
    "ResilientPatchApplier",
    "SafeApplyReport",
    "SpeculativeRunResult",
    "StandaloneCommanderBackend",
    "TelemetryLogger",
]
