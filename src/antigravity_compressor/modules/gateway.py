"""Local OpenAI-compatible HTTP proxy (:8787) with history folding, secret redaction, and egress cleanup."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ..core.budget_simulator import ExactTokenMeter
from ..core.secret_sanitizer import SecretSanitizerAgent
from .egress_interceptor import OutputStreamInterceptor
from .history_compactor import ConversationDeltaCompactor


class GatewayProcessor:
    """Stateless/request-scoped processor used by the HTTP gateway and unit tests."""

    def __init__(
        self,
        keep_recent_messages: int = 4,
        fold_min_chars: int = 350,
        strip_think_tags: bool = True,
        sanitize_secrets: bool = True,
    ) -> None:
        self.history_compactor = ConversationDeltaCompactor(
            keep_recent_messages=keep_recent_messages,
            fold_min_chars=fold_min_chars,
        )
        self.egress = OutputStreamInterceptor(strip_think_tags=strip_think_tags)
        self.sanitize_secrets = sanitize_secrets
        self.meter = ExactTokenMeter()

    def preprocess_chat_request(self, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], dict[str, int]]:
        messages = payload.get("messages") or []
        raw_chars = sum(len(str(m.get("content", ""))) for m in messages if isinstance(m, dict))
        compacted_messages = self.history_compactor.compact_messages(messages)

        sanitizer = SecretSanitizerAgent()
        sanitized_messages: list[dict[str, Any]] = []
        for msg in compacted_messages:
            if not isinstance(msg, dict):
                sanitized_messages.append(msg)
                continue
            new_msg = dict(msg)
            content = new_msg.get("content")
            if self.sanitize_secrets and isinstance(content, str):
                res = sanitizer.sanitize(content)
                new_msg["content"] = res.sanitized_text
            sanitized_messages.append(new_msg)

        new_payload = dict(payload)
        new_payload["messages"] = sanitized_messages
        comp_chars = sum(len(str(m.get("content", ""))) for m in sanitized_messages if isinstance(m, dict))
        stats = {
            "raw_chars": raw_chars,
            "compressed_chars": comp_chars,
            "redacted_secrets": len(sanitizer.active_map),
        }
        return new_payload, sanitizer.active_map, stats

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
) -> ThreadingHTTPServer:
    """Create a local OpenAI-compatible HTTP proxy server (supports port=0 for tests)."""
    proc = processor or GatewayProcessor()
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

        def do_GET(self) -> None:
            if self.path.rstrip("/") in {"", "/health", "/v1/health"}:
                self._send_json(200, {"status": "ok", "service": "antigravity-compressor-gateway", "version": "32.0.0"})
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
                # Dry-run / local loopback echo mode when no upstream is configured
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
                final_reply = proc.postprocess_chat_response(mock_reply, secret_map)
                self._send_json(200, final_reply)
                return

            req_bytes = json.dumps(processed_payload).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            auth = self.headers.get("Authorization")
            if auth:
                headers["Authorization"] = auth

            req = urllib.request.Request(
                f"{upstream}/chat/completions",
                data=req_bytes,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    upstream_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                final_reply = proc.postprocess_chat_response(upstream_data, secret_map)
                final_reply["ag_compressor_stats"] = stats
                self._send_json(200, final_reply)
            except Exception as exc:
                self._send_json(502, {"error": f"upstream_error: {exc}"})

    return ThreadingHTTPServer((host, port), _Handler)


def serve_gateway_background(
    host: str = "127.0.0.1",
    port: int = 0,
    upstream_base_url: str = "",
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    server = create_gateway_server(host=host, port=port, upstream_base_url=upstream_base_url)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread
