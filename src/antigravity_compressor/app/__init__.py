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
from .web_studio import (
    SmartAutoDispatcher,
    SmartDispatchResult,
    create_studio_server,
    launch_web_studio,
    run_studio_self_test,
)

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
    "SmartAutoDispatcher",
    "SmartDispatchResult",
    "SpeculativeRunResult",
    "StandaloneCommanderBackend",
    "TelemetryLogger",
    "create_studio_server",
    "launch_web_studio",
    "run_studio_self_test",
]
