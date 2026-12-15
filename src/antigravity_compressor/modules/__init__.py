"""Compression, indexing, delivery, interception, and telemetry modules."""

from __future__ import annotations

from .antigravity_bridge import (
    AntigravityBridge,
    ClipboardBackend,
    CommandQueueChannel,
    DeliveryMode,
    DeliveryReport,
    Win32Clipboard,
    Win32WindowController,
    WindowBackend,
)
from .ast_slicer import ASTSlicer, CodeSliceResult, StructuralASTEngine
from .command_wrapper import CommandWrapper, WrapExecutionResult
from .context_eval import ContextEvalReport, ContextQualityEvaluator, EvalCase, EvalCaseResult
from .context_pruner import ContextPruner, StructuredPayloadCompactor
from .document_compactor import DocumentCompactor, DocumentSection, PageIndexResult, PageIndexRetriever
from .egress_interceptor import IndentNormalizer, OutputStreamInterceptor
from .gateway import GatewayMetrics, GatewayProcessor, create_gateway_server, serve_gateway_background
from .git_delta_context import GitDeltaExtractor, GitDeltaSnapshot
from .git_hooks import BackgroundIndexerHook
from .github_agents import (
    GITHUB_CODING_AGENTS,
    AgentRunResult,
    AgentStatus,
    GitHubAgentHub,
    GitHubAgentSpec,
)
from .history_compactor import ConversationDeltaCompactor
from .mcp_server import MCPToolDispatcher, run_mcp_stdio
from .memory_store import MemoryItem, ProjectMemoryStore
from .pr_reviewer import PR_COMMENT_MARKER, PRReviewAgent, PRReviewReport
from .repo_packer import RepoPacker, RepoPackReport
from .response_catcher import CaughtResponse, ResponseCatcher
from .roi_dashboard import ROIDashboard, ROISnapshot
from .schema_compactor import CompactedSchema, SchemaCompactor
from .semantic_cache import CacheLookupResult, SqliteVecSemanticCache
from .shadow_simulator import BenchmarkScenarioResult, ShadowBenchmarkReport, ShadowSimulator
from .symbol_graph import RankedFile, SymbolGraph, SymbolRecord
from .test_impact import ImpactedTestSlice, TestImpactMapper
from .tool_interceptor import InterceptedToolResult, ToolOutputInterceptor
from .trace_exporter import TraceExporter, TraceSpan

__all__ = [
    "ASTSlicer",
    "AgentRunResult",
    "AgentStatus",
    "AntigravityBridge",
    "BackgroundIndexerHook",
    "BenchmarkScenarioResult",
    "CacheLookupResult",
    "CaughtResponse",
    "ClipboardBackend",
    "CodeSliceResult",
    "CommandQueueChannel",
    "CommandWrapper",
    "CompactedSchema",
    "ContextEvalReport",
    "ContextPruner",
    "ContextQualityEvaluator",
    "ConversationDeltaCompactor",
    "DeliveryMode",
    "DeliveryReport",
    "DocumentCompactor",
    "DocumentSection",
    "EvalCase",
    "EvalCaseResult",
    "GITHUB_CODING_AGENTS",
    "GatewayMetrics",
    "GatewayProcessor",
    "GitDeltaExtractor",
    "GitDeltaSnapshot",
    "GitHubAgentHub",
    "GitHubAgentSpec",
    "ImpactedTestSlice",
    "IndentNormalizer",
    "InterceptedToolResult",
    "MCPToolDispatcher",
    "MemoryItem",
    "OutputStreamInterceptor",
    "PRReviewAgent",
    "PRReviewReport",
    "PR_COMMENT_MARKER",
    "PageIndexResult",
    "PageIndexRetriever",
    "ProjectMemoryStore",
    "ROIDashboard",
    "ROISnapshot",
    "RankedFile",
    "RepoPackReport",
    "RepoPacker",
    "ResponseCatcher",
    "SchemaCompactor",
    "ShadowBenchmarkReport",
    "ShadowSimulator",
    "SqliteVecSemanticCache",
    "StructuralASTEngine",
    "SymbolGraph",
    "SymbolRecord",
    "TestImpactMapper",
    "ToolOutputInterceptor",
    "TraceExporter",
    "TraceSpan",
    "Win32Clipboard",
    "Win32WindowController",
    "WindowBackend",
    "WrapExecutionResult",
    "create_gateway_server",
    "run_mcp_stdio",
    "serve_gateway_background",
]
