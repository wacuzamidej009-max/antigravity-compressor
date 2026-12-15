"""TraceExporter: OpenTelemetry / Langfuse-compatible JSONL span tracing (zero-dep core)."""

from __future__ import annotations

import json
import os
import time
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TraceSpan:
    trace_id: str
    span_id: str
    name: str
    start_ts: float
    duration_ms: float
    status: str = "OK"
    attributes: dict[str, Any] = field(default_factory=dict)


class TraceExporter:
    """Exports OpenTelemetry/Langfuse-compatible spans to .antigravity/traces.jsonl (+ optional OTLP push)."""

    def __init__(self, repo_root: Path, trace_file: Path | None = None) -> None:
        self.repo_root = repo_root.resolve()
        self.trace_file = (trace_file or (self.repo_root / ".antigravity" / "traces.jsonl")).resolve()

    def record_span(
        self,
        name: str,
        duration_ms: float,
        attributes: dict[str, Any] | None = None,
        status: str = "OK",
        trace_id: str | None = None,
    ) -> TraceSpan:
        span = TraceSpan(
            trace_id=trace_id or uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            name=name,
            start_ts=time.time(),
            duration_ms=round(float(duration_ms), 2),
            status=status,
            attributes=dict(attributes or {}),
        )
        self.trace_file.parent.mkdir(parents=True, exist_ok=True)
        with self.trace_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(span), ensure_ascii=False) + "\n")

        self._maybe_push_otlp(span)
        return span

    @staticmethod
    def _maybe_push_otlp(span: TraceSpan) -> bool:
        endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if not endpoint:
            return False
        payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "antigravity-compressor"}}
                        ]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": span.trace_id,
                                    "spanId": span.span_id,
                                    "name": span.name,
                                    "startTimeUnixNano": str(int(span.start_ts * 1e9)),
                                    "endTimeUnixNano": str(int((span.start_ts + span.duration_ms / 1000.0) * 1e9)),
                                    "attributes": [
                                        {"key": k, "value": {"stringValue": str(v)}}
                                        for k, v in span.attributes.items()
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        try:
            url = endpoint.rstrip("/") + ("/v1/traces" if not endpoint.endswith("/v1/traces") else "")
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.0):
                return True
        except Exception:
            return False

    def read_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.trace_file.is_file():
            return []
        lines = self.trace_file.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[dict[str, Any]] = []
        for ln in lines[-limit:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out

    def summarize(self) -> dict[str, Any]:
        spans = self.read_recent(limit=500)
        if not spans:
            return {"total_spans": 0, "mean_duration_ms": 0.0, "error_spans": 0}
        durations = [float(s.get("duration_ms", 0.0)) for s in spans]
        errors = sum(1 for s in spans if s.get("status") != "OK")
        return {
            "total_spans": len(spans),
            "mean_duration_ms": round(sum(durations) / len(durations), 2),
            "error_spans": errors,
        }
