"""Local OpenAI-compatible HTTP proxy v2 (:8787) with PromptFirewall, preset routing (incl. Anthropic), and Prometheus /metrics."""

from __future__ import annotations

import json
import threading
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .. import __version__
from ..agents.speculative_router import OPENAI_COMPAT_PRESETS, OpenAICompatibleClient
from ..core.budget_simulator import ExactTokenMeter
from ..core.prompt_firewall import PromptFirewallAgent
from ..core.secret_sanitizer import SecretSanitizerAgent
from .egress_interceptor import OutputStreamInterceptor
from .history_compactor import ConversationDeltaCompactor


@dataclass
class GatewayMetrics:
    """Thread-safe runtime metrics exposed at /metrics (Prometheus & JSON)."""

    total_requests: int = 0
    raw_tokens: int = 0
    compressed_tokens: int = 0
    redacted_secrets: int = 0
    redacted_pii: int = 0
    neutralized_injections: int = 0
    upstream_errors: int = 0
    usd_per_1m_input: float = 3.0

    def __post_init__(self) -> None:
        self._lock = threading.Lock()

    def record(
        self,
        raw_tokens: int,
        compressed_tokens: int,
        redacted_secrets: int = 0,
        redacted_pii: int = 0,
        neutralized_injections: int = 0,
        upstream_error: bool = False,
    ) -> None:
        with self._lock:
            self.total_requests += 1
            self.raw_tokens += max(0, int(raw_tokens))
            self.compressed_tokens += max(0, int(compressed_tokens))
            self.redacted_secrets += max(0, int(redacted_secrets))
            self.redacted_pii += max(0, int(redacted_pii))
            self.neutralized_injections += max(0, int(neutralized_injections))
            if upstream_error:
                self.upstream_errors += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            saved_tokens = max(0, self.raw_tokens - self.compressed_tokens)
            saved_pct = round((saved_tokens / self.raw_tokens) * 100.0, 1) if self.raw_tokens else 0.0
            saved_usd = round((saved_tokens / 1_000_000.0) * self.usd_per_1m_input, 6)
            return {
                "total_requests": self.total_requests,
                "raw_tokens": self.raw_tokens,
                "compressed_tokens": self.compressed_tokens,
                "saved_tokens": saved_tokens,
                "saved_pct": saved_pct,
                "saved_usd": saved_usd,
                "redacted_secrets": self.redacted_secrets,
                "redacted_pii": self.redacted_pii,
                "neutralized_injections": self.neutralized_injections,
                "upstream_errors": self.upstream_errors,
            }

    def render_prometheus(self) -> str:
        s = self.snapshot()
        return (
            "# HELP ag_compressor_requests_total Total chat completion requests processed.\n"
            "# TYPE ag_compressor_requests_total counter\n"
            f"ag_compressor_requests_total {s['total_requests']}\n"
            "# HELP ag_compressor_raw_tokens_total Total raw input tokens before compression.\n"
            "# TYPE ag_compressor_raw_tokens_total counter\n"
            f"ag_compressor_raw_tokens_total {s['raw_tokens']}\n"
            "# HELP ag_compressor_compressed_tokens_total Total input tokens after compression.\n"
            "# TYPE ag_compressor_compressed_tokens_total counter\n"
            f"ag_compressor_compressed_tokens_total {s['compressed_tokens']}\n"
            "# HELP ag_compressor_saved_tokens_total Total input tokens saved.\n"
            "# TYPE ag_compressor_saved_tokens_total counter\n"
            f"ag_compressor_saved_tokens_total {s['saved_tokens']}\n"
            "# HELP ag_compressor_saved_usd_total Estimated USD saved on input tokens.\n"
            "# TYPE ag_compressor_saved_usd_total counter\n"
            f"ag_compressor_saved_usd_total {s['saved_usd']}\n"
            "# HELP ag_compressor_security_events_total Redacted secrets, PII, and neutralized injections.\n"
            "# TYPE ag_compressor_security_events_total counter\n"
            f'ag_compressor_security_events_total{{kind="secret"}} {s["redacted_secrets"]}\n'
            f'ag_compressor_security_events_total{{kind="pii"}} {s["redacted_pii"]}\n'
            f'ag_compressor_security_events_total{{kind="injection"}} {s["neutralized_injections"]}\n'
            "# HELP ag_compressor_upstream_errors_total Upstream proxy errors.\n"
            "# TYPE ag_compressor_upstream_errors_total counter\n"
            f"ag_compressor_upstream_errors_total {s['upstream_errors']}\n"
        )


class GatewayProcessor:
    """Request-scoped processor with history folding, SecretSanitizer, PromptFirewall, and metrics."""

    def __init__(
        self,
        keep_recent_messages: int = 4,
        fold_min_chars: int = 350,
        strip_think_tags: bool = True,
        sanitize_secrets: bool = True,
        enable_firewall: bool = True,
    ) -> None:
        self.history_compactor = ConversationDeltaCompactor(
            keep_recent_messages=keep_recent_messages,
            fold_min_chars=fold_min_chars,
        )
        self.egress = OutputStreamInterceptor(strip_think_tags=strip_think_tags)
        self.sanitize_secrets = sanitize_secrets
        self.enable_firewall = enable_firewall
        self.meter = ExactTokenMeter()
        self.metrics = GatewayMetrics()

    def preprocess_chat_request(
        self, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str], dict[str, int]]:
        messages = payload.get("messages") or []
        raw_chars = sum(len(str(m.get("content", ""))) for m in messages if isinstance(m, dict))
        raw_tokens = sum(
            self.meter.count_tokens(str(m.get("content", "")))
            for m in messages
            if isinstance(m, dict)
        )
        compacted_messages = self.history_compactor.compact_messages(messages)

        sanitizer = SecretSanitizerAgent()
        firewall = PromptFirewallAgent(
            redact_pii=self.enable_firewall,
            neutralize_injections=self.enable_firewall,
        )
        injection_count = 0
        sanitized_messages: list[dict[str, Any]] = []
        for msg in compacted_messages:
            if not isinstance(msg, dict):
                sanitized_messages.append(msg)
                continue
            new_msg = dict(msg)
            content = new_msg.get("content")
            if isinstance(content, str):
                text = content
                if self.sanitize_secrets:
                    text = sanitizer.sanitize(text).sanitized_text
                if self.enable_firewall:
                    fw_res = firewall.scan_untrusted_text(text)
                    text = fw_res.sanitized_text
                    injection_count += fw_res.injection_count
                new_msg["content"] = text
            sanitized_messages.append(new_msg)

        new_payload = dict(payload)
        new_payload["messages"] = sanitized_messages
        comp_chars = sum(len(str(m.get("content", ""))) for m in sanitized_messages if isinstance(m, dict))
        comp_tokens = sum(
            self.meter.count_tokens(str(m.get("content", "")))
            for m in sanitized_messages
            if isinstance(m, dict)
        )
        restore_map = dict(sanitizer.active_map)
        restore_map.update(firewall.active_pii_map)

        stats = {
            "raw_chars": raw_chars,
            "compressed_chars": comp_chars,
            "raw_tokens": raw_tokens,
            "compressed_tokens": comp_tokens,
            "redacted_secrets": len(sanitizer.active_map),
            "redacted_pii": len(firewall.active_pii_map),
            "neutralized_injections": injection_count,
        }
        return new_payload, restore_map, stats

    def postprocess_chat_response(
        self, response_payload: dict[str, Any], secret_map: dict[str, str]
    ) -> dict[str, Any]:
        restorer = SecretSanitizerAgent(initial_map=secret_map)
        out = json.loads(json.dumps(response_payload))
        for choice in out.get("choices") or []:
            msg = choice.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                cleaned = self.egress.sanitize_for_history(msg["content"])
                msg["content"] = restorer.restore(cleaned)
        return out


def create_gateway_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    upstream_base_url: str = "",
    processor: GatewayProcessor | None = None,
    preset: str = "",
    default_model: str = "",
) -> ThreadingHTTPServer:
    """Create a local OpenAI-compatible HTTP proxy server with /metrics, /v1/models, and preset routing."""
    proc = processor or GatewayProcessor()
    preset_key = preset.lower().strip()
    preset_client: OpenAICompatibleClient | None = None
    if preset_key and preset_key in OPENAI_COMPAT_PRESETS:
        preset_client = OpenAICompatibleClient.from_preset(
            preset_key,
            model=default_model or None,
            base_url=upstream_base_url or None,
        )
        upstream = preset_client.base_url
    else:
        upstream = upstream_base_url.rstrip("/")

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
            raw = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            path_only, _, query = self.path.partition("?")
            clean_path = path_only.rstrip("/")
            if clean_path in {"", "/health", "/v1/health"}:
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "service": "antigravity-compressor-gateway",
                        "version": __version__,
                        "preset": preset_key or ("custom" if upstream else "loopback"),
                    },
                )
                return
            if clean_path in {"/metrics", "/v1/metrics"}:
                if "format=json" in query:
                    self._send_json(200, proc.metrics.snapshot())
                else:
                    self._send_text(
                        200,
                        proc.metrics.render_prometheus(),
                        content_type="text/plain; version=0.0.4; charset=utf-8",
                    )
                return
            if clean_path == "/v1/models":
                model_id = (
                    (preset_client.model if preset_client else "")
                    or default_model
                    or "antigravity-local"
                )
                self._send_json(
                    200,
                    {
                        "object": "list",
                        "data": [{"id": model_id, "object": "model", "owned_by": "antigravity-compressor"}],
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw_body.decode("utf-8", errors="replace"))
            except Exception:
                self._send_json(400, {"error": "invalid_json"})
                return

            if self.path.rstrip("/") != "/v1/chat/completions":
                self._send_json(404, {"error": "unsupported_endpoint"})
                return

            processed_payload, secret_map, stats = proc.preprocess_chat_request(payload)

            if not upstream:
                last_user = next(
                    (
                        m.get("content", "")
                        for m in reversed(processed_payload.get("messages") or [])
                        if isinstance(m, dict) and m.get("role") == "user"
                    ),
                    "",
                )
                mock_reply = {
                    "id": "ag-local-dryrun",
                    "object": "chat.completion",
                    "model": processed_payload.get("model", "antigravity-local"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": f"[GATEWAY_LOOPBACK] compressed_chars={stats['compressed_chars']} "
                                f"raw_chars={stats['raw_chars']} redacted={stats['redacted_secrets']} "
                                f"prompt_preview={str(last_user)[:120]}",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "ag_compressor_stats": stats,
                }
                proc.metrics.record(
                    raw_tokens=stats["raw_tokens"],
                    compressed_tokens=stats["compressed_tokens"],
                    redacted_secrets=stats["redacted_secrets"],
                    redacted_pii=stats["redacted_pii"],
                    neutralized_injections=stats["neutralized_injections"],
                )
                final_reply = proc.postprocess_chat_response(mock_reply, secret_map)
                self._send_json(200, final_reply)
                return

            # Transparent OpenAI -> Anthropic Messages API translation when preset == "anthropic"
            if preset_client is not None and preset_client.api_style == "anthropic":
                msgs = processed_payload.get("messages") or []
                sys_parts = [str(m.get("content", "")) for m in msgs if isinstance(m, dict) and m.get("role") == "system"]
                user_parts = [str(m.get("content", "")) for m in msgs if isinstance(m, dict) and m.get("role") != "system"]
                try:
                    llm_res = preset_client.generate(
                        prompt="\n\n".join(user_parts),
                        system_prompt="\n\n".join(sys_parts) or None,
                    )
                    translated = {
                        "id": "ag-anthropic-proxy",
                        "object": "chat.completion",
                        "model": llm_res.model,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": llm_res.text},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": llm_res.prompt_tokens,
                            "completion_tokens": llm_res.output_tokens,
                            "total_tokens": llm_res.prompt_tokens + llm_res.output_tokens,
                        },
                        "ag_compressor_stats": stats,
                    }
                    proc.metrics.record(
                        raw_tokens=stats["raw_tokens"],
                        compressed_tokens=stats["compressed_tokens"],
                        redacted_secrets=stats["redacted_secrets"],
                        redacted_pii=stats["redacted_pii"],
                        neutralized_injections=stats["neutralized_injections"],
                    )
                    self._send_json(200, proc.postprocess_chat_response(translated, secret_map))
                    return
                except Exception as exc:
                    proc.metrics.record(
                        raw_tokens=stats["raw_tokens"],
                        compressed_tokens=stats["compressed_tokens"],
                        upstream_error=True,
                    )
                    self._send_json(502, {"error": f"upstream_error: {exc}"})
                    return

            if default_model and not processed_payload.get("model"):
                processed_payload["model"] = default_model

            req_bytes = json.dumps(processed_payload).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            auth = self.headers.get("Authorization")
            if auth:
                headers["Authorization"] = auth
            elif preset_client is not None:
                key = preset_client._resolve_api_key()
                if key:
                    headers["Authorization"] = f"Bearer {key}"

            req = urllib.request.Request(
                f"{upstream}/chat/completions",
                data=req_bytes,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    upstream_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                proc.metrics.record(
                    raw_tokens=stats["raw_tokens"],
                    compressed_tokens=stats["compressed_tokens"],
                    redacted_secrets=stats["redacted_secrets"],
                    redacted_pii=stats["redacted_pii"],
                    neutralized_injections=stats["neutralized_injections"],
                )
                final_reply = proc.postprocess_chat_response(upstream_data, secret_map)
                final_reply["ag_compressor_stats"] = stats
                self._send_json(200, final_reply)
            except Exception as exc:
                proc.metrics.record(
                    raw_tokens=stats["raw_tokens"],
                    compressed_tokens=stats["compressed_tokens"],
                    upstream_error=True,
                )
                self._send_json(502, {"error": f"upstream_error: {exc}"})

    return ThreadingHTTPServer((host, port), _Handler)


def serve_gateway_background(
    host: str = "127.0.0.1",
    port: int = 0,
    upstream_base_url: str = "",
    preset: str = "",
    default_model: str = "",
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    server = create_gateway_server(
        host=host,
        port=port,
        upstream_base_url=upstream_base_url,
        preset=preset,
        default_model=default_model,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread
