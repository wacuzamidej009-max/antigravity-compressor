"""Real loopback HTTP integration tests for OllamaClient, GeminiClient, and SpeculativeRouter.execute_live."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from antigravity_compressor.agents.router_egress import QuotaCircuitBreaker
from antigravity_compressor.agents.speculative_router import (
    GeminiClient,
    OllamaClient,
    ProviderRequestError,
    ProviderUnavailableError,
    SpeculativeRouter,
)
from antigravity_compressor.app.orchestrator import AppOrchestrator
from antigravity_compressor.core.project_registry import ProjectRegistry
from antigravity_compressor.modules.antigravity_bridge import AntigravityBridge, DeliveryMode
from antigravity_compressor.modules.roi_dashboard import ROIDashboard


def _start_mock_server(handler_cls: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


class _MemClipboard:
    def __init__(self) -> None:
        self.text = ""

    def copy_text(self, text: str) -> bool:
        self.text = text
        return True

    def read_text(self) -> str:
        return self.text


class _StubWindow:
    def find_window(self, title_hints: tuple[str, ...]) -> tuple[int, str] | None:
        return (999, "Antigravity — Live")

    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool:
        return True


class TestLiveSpeculativeClients(unittest.TestCase):
    def test_ollama_and_gemini_live_http_clients(self) -> None:
        observed: dict[str, Any] = {}

        class _OllamaHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    body = json.dumps({"models": [{"name": "qwen2.5-coder:7b"}]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                observed["ollama_req"] = json.loads(self.rfile.read(length).decode("utf-8"))
                body = json.dumps(
                    {
                        "model": "qwen2.5-coder:7b",
                        "response": "<think>ok</think>\nFILE: src/math_ops.py\n<<<<<<< SEARCH\nreturn a - b\n=======\nreturn a + b\n>>>>>>> REPLACE",
                        "done": True,
                        "prompt_eval_count": 120,
                        "eval_count": 35,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        class _GeminiHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                observed["gemini_path"] = self.path
                observed["gemini_header_key"] = self.headers.get("x-goog-api-key")
                observed["gemini_req"] = json.loads(self.rfile.read(length).decode("utf-8"))
                body = json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "role": "model",
                                    "parts": [
                                        {
                                            "text": "FILE: src/math_ops.py\n<<<<<<< SEARCH\nreturn a - b\n=======\nreturn a + b\n>>>>>>> REPLACE"
                                        }
                                    ],
                                }
                            }
                        ],
                        "usageMetadata": {"promptTokenCount": 140, "candidatesTokenCount": 28},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        ol_srv, ol_port = _start_mock_server(_OllamaHandler)
        gm_srv, gm_port = _start_mock_server(_GeminiHandler)
        try:
            ol = OllamaClient(base_url=f"http://127.0.0.1:{ol_port}", model="qwen2.5-coder:7b")
            self.assertTrue(ol.is_available(check_model=True))
            self.assertEqual(ol.list_models(), ["qwen2.5-coder:7b"])
            ol_res = ol.generate("Fix add()", system_prompt="Diff only")
            self.assertEqual(ol_res.provider, "local_ollama")
            self.assertEqual(ol_res.prompt_tokens, 120)
            self.assertEqual(ol_res.output_tokens, 35)
            self.assertEqual(observed["ollama_req"]["system"], "Diff only")
            self.assertFalse(observed["ollama_req"]["stream"])

            secret_api_key = "AIzaTestKeyForHeaderVerificationOnly99999"
            gm = GeminiClient(
                model="gemini-2.5-flash",
                api_key=secret_api_key,
                base_url=f"http://127.0.0.1:{gm_port}/v1beta",
            )
            self.assertTrue(gm.is_available())
            gm_res = gm.generate("Fix add()", system_prompt="Diff only")
            self.assertEqual(gm_res.provider, "gemini_api")
            self.assertEqual(gm_res.prompt_tokens, 140)
            self.assertEqual(gm_res.output_tokens, 28)
            # Key must be sent ONLY via header, never in the URL query string!
            self.assertEqual(observed["gemini_header_key"], secret_api_key)
            self.assertNotIn(secret_api_key, observed["gemini_path"])
            self.assertEqual(observed["gemini_path"], "/v1beta/models/gemini-2.5-flash:generateContent")
            self.assertIn("systemInstruction", observed["gemini_req"])
        finally:
            ol_srv.shutdown()
            ol_srv.server_close()
            gm_srv.shutdown()
            gm_srv.server_close()

    def test_speculative_live_cascade_ollama_fails_sandbox_gemini_succeeds_and_offloads_roi(self) -> None:
        calls: list[str] = []
        gemini_prompts: list[str] = []

        class _BadOllamaHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"models": [{"name": "qwen2.5-coder:7b"}]}).encode("utf-8"))

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                calls.append("local_ollama")
                # Returns syntactically broken Python so sandbox AST check rejects it!
                bad_reply = (
                    "FILE: src/tax.py\n"
                    "<<<<<<< SEARCH\n"
                    "    return amount * 0.18\n"
                    "=======\n"
                    "    return amount *** 0.20\n"
                    ">>>>>>> REPLACE"
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"model": "qwen2.5-coder:7b", "response": bad_reply, "prompt_eval_count": 90, "eval_count": 20}
                    ).encode("utf-8")
                )

        class _GoodGeminiHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(length).decode("utf-8"))
                gemini_prompts.append(req_json["contents"][0]["parts"][0]["text"])
                calls.append("gemini_api")
                good_reply = (
                    "<think>Previous attempt had SyntaxError; fixing operator.</think>\n"
                    "FILE: src/tax.py\n"
                    "<<<<<<< SEARCH\n"
                    "    return amount * 0.18\n"
                    "=======\n"
                    "    return amount * 0.20\n"
                    ">>>>>>> REPLACE"
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "candidates": [{"content": {"parts": [{"text": good_reply}]}}],
                            "usageMetadata": {"promptTokenCount": 110, "candidatesTokenCount": 25},
                        }
                    ).encode("utf-8")
                )

        ol_srv, ol_port = _start_mock_server(_BadOllamaHandler)
        gm_srv, gm_port = _start_mock_server(_GoodGeminiHandler)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                proj = base / "tax_app"
                (proj / "src").mkdir(parents=True)
                target = proj / "src" / "tax.py"
                target.write_text("def calc_tax(amount: float) -> float:\n    return amount * 0.18\n", encoding="utf-8")

                clip = _MemClipboard()
                reg = ProjectRegistry(base / "projects.json")
                orch = AppOrchestrator(
                    registry=reg,
                    bridge_factory=lambda root: AntigravityBridge(root, clipboard=clip, window_ctrl=_StubWindow()),
                )
                orch.register_project(proj, alias="TaxApp")

                ol = OllamaClient(base_url=f"http://127.0.0.1:{ol_port}", model="qwen2.5-coder:7b")
                gm = GeminiClient(
                    model="gemini-2.5-flash",
                    api_key="AIzaMockValidKeyForTest12345",
                    base_url=f"http://127.0.0.1:{gm_port}/v1beta",
                )

                # Dry-run sandbox (apply_on_success=False) must NOT touch disk yet!
                res = orch.try_speculative_solve(
                    order_text="Обнови ставку в `calc_tax` (src/tax.py) с 0.18 на 0.20",
                    apply_on_success=False,
                    ollama_client=ol,
                    gemini_client=gm,
                )
                self.assertEqual(calls, ["local_ollama", "gemini_api"])
                self.assertEqual(res.decision.resolved_by, "gemini_api")
                self.assertFalse(res.decision.escalated_to_antigravity)
                self.assertEqual(res.decision.attempts, ["local_ollama:FAIL", "gemini_api:OK"])
                self.assertIn("[PREVIOUS_DRAFT_FAILURE]", gemini_prompts[0])
                self.assertIn("SyntaxError", gemini_prompts[0])
                self.assertNotIn("<think>", res.decision.patch_text)
                self.assertFalse(res.applied_to_disk)
                # Live file untouched in dry-run sandbox mode
                self.assertIn("return amount * 0.18", target.read_text(encoding="utf-8"))

                # Telemetry logged as gemini_api -> 100% offloaded from Antigravity!
                roi = ROIDashboard(proj).compute()
                self.assertEqual(roi.total_runs, 1)
                self.assertEqual(roi.offloaded_from_antigravity_pct, 100.0)
        finally:
            ol_srv.shutdown()
            ol_srv.server_close()
            gm_srv.shutdown()
            gm_srv.server_close()

    def test_speculative_graceful_skip_error_scrubbing_and_escalation(self) -> None:
        class _ErrorGeminiHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                key = self.headers.get("x-goog-api-key", "")
                self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                # Deliberately echo key to verify GeminiClient scrubs it from error text!
                self.wfile.write(f"quota exceeded for key {key}".encode("utf-8"))

        gm_srv, gm_port = _start_mock_server(_ErrorGeminiHandler)
        try:
            secret_key = "AIzaSuperSecretShouldNeverLeak98765"
            # Port 1 is closed/unreachable -> Ollama skipped cleanly
            ol_dead = OllamaClient(base_url="http://127.0.0.1:1", timeout_seconds=0.5)
            gm_err = GeminiClient(
                model="gemini-2.5-flash",
                api_key=secret_key,
                base_url=f"http://127.0.0.1:{gm_port}/v1beta",
            )

            with self.assertRaises(ProviderRequestError) as ctx:
                gm_err.generate("hello")
            self.assertNotIn(secret_key, str(ctx.exception))
            self.assertIn("<REDACTED_KEY>", str(ctx.exception))

            cb = QuotaCircuitBreaker(max_failures=1, cooldown_seconds=60)
            router = SpeculativeRouter(
                draft_tiers=("local_ollama", "gemini_api"),
                max_draft_attempts=2,
                escalate_on_fail=True,
                circuit_breaker=cb,
            )
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "app.py").write_text("x = 1\n", encoding="utf-8")
                dec = router.execute_live(
                    compressed_prompt="[TASK_SPEC] Fix x",
                    repo_root=root,
                    ollama_client=ol_dead,
                    gemini_client=gm_err,
                )
                self.assertTrue(dec.escalated_to_antigravity)
                self.assertEqual(dec.resolved_by, "antigravity")
                self.assertEqual(dec.attempts, ["local_ollama:SKIPPED", "gemini_api:ERROR"])
                self.assertIn("[SPECULATIVE_FAILURE_DIAGNOSIS]", dec.diagnosis_block)
                self.assertNotIn(secret_key, dec.diagnosis_block)
                self.assertTrue(cb.is_open())

            # Missing API key raises ProviderUnavailableError cleanly
            old_env = os.environ.pop("TEST_MISSING_GEMINI_KEY", None)
            try:
                gm_missing = GeminiClient(api_key=None, api_key_env="TEST_MISSING_GEMINI_KEY")
                self.assertFalse(gm_missing.is_available())
                with self.assertRaises(ProviderUnavailableError):
                    gm_missing.generate("test")
            finally:
                if old_env is not None:
                    os.environ["TEST_MISSING_GEMINI_KEY"] = old_env
        finally:
            gm_srv.shutdown()
            gm_srv.server_close()

    def test_sandbox_impacted_tests_catch_logic_bug_and_trigger_gemini_self_correction(self) -> None:
        gemini_seen_prompts: list[str] = []

        class _WrongLogicOllamaHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"models": [{"name": "qwen2.5-coder:7b"}]}).encode("utf-8"))

            def do_POST(self) -> None:
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                # Syntactically valid Python, passes AST/Ruff, but FAILS impacted test_tax.py (19.0 != 20.0)!
                reply = (
                    "FILE: src/tax.py\n"
                    "<<<<<<< SEARCH\n"
                    "    return amount * 0.18\n"
                    "=======\n"
                    "    return amount * 0.19\n"
                    ">>>>>>> REPLACE"
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"model": "qwen2.5-coder:7b", "response": reply, "prompt_eval_count": 80, "eval_count": 18}).encode("utf-8")
                )

        class _FixingGeminiHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
                gemini_seen_prompts.append(req["contents"][0]["parts"][0]["text"])
                reply = (
                    "FILE: src/tax.py\n"
                    "<<<<<<< SEARCH\n"
                    "    return amount * 0.18\n"
                    "=======\n"
                    "    return amount * 0.20\n"
                    ">>>>>>> REPLACE"
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "candidates": [{"content": {"parts": [{"text": reply}]}}],
                            "usageMetadata": {"promptTokenCount": 95, "candidatesTokenCount": 20},
                        }
                    ).encode("utf-8")
                )

        ol_srv, ol_port = _start_mock_server(_WrongLogicOllamaHandler)
        gm_srv, gm_port = _start_mock_server(_FixingGeminiHandler)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                proj = base / "vat_service"
                (proj / "src").mkdir(parents=True)
                (proj / "tests").mkdir()
                (proj / "src" / "__init__.py").write_text("", encoding="utf-8")
                target = proj / "src" / "tax.py"
                target.write_text("def calc_tax(amount: float) -> float:\n    return amount * 0.18\n", encoding="utf-8")
                # Impacted pytest-style test for src/tax.py
                (proj / "tests" / "test_tax.py").write_text(
                    "from src.tax import calc_tax\n\n"
                    "def test_calc_tax_rate():\n"
                    "    got = calc_tax(100)\n"
                    "    assert got == 20.0, f'expected 20.0 got {got}'\n",
                    encoding="utf-8",
                )
                # Unrelated deliberately broken test: proves ONLY impacted tests are executed!
                (proj / "tests" / "test_unrelated_broken.py").write_text(
                    "def test_never_called():\n    assert False, 'unrelated test must not be selected'\n",
                    encoding="utf-8",
                )

                reg = ProjectRegistry(base / "projects.json")
                orch = AppOrchestrator(
                    registry=reg,
                    bridge_factory=lambda root: AntigravityBridge(root, clipboard=_MemClipboard(), window_ctrl=_StubWindow()),
                )
                orch.register_project(proj, alias="VatService")

                ol = OllamaClient(base_url=f"http://127.0.0.1:{ol_port}", model="qwen2.5-coder:7b")
                gm = GeminiClient(
                    model="gemini-2.5-flash",
                    api_key="AIzaTestKeyForSandboxPytest999",
                    base_url=f"http://127.0.0.1:{gm_port}/v1beta",
                )

                # 1. Dry-run sandbox (apply_on_success=False): Ollama fails impacted test -> Gemini fixes -> passes!
                res = orch.try_speculative_solve(
                    order_text="Исправь ставку НДС в `calc_tax` (src/tax.py) на 20%",
                    apply_on_success=False,
                    ollama_client=ol,
                    gemini_client=gm,
                    run_impacted_tests=True,
                )
                self.assertEqual(res.decision.resolved_by, "gemini_api")
                self.assertFalse(res.decision.escalated_to_antigravity)
                self.assertEqual(res.decision.attempts, ["local_ollama:FAIL", "gemini_api:OK"])
                self.assertIn("[PREVIOUS_DRAFT_FAILURE]", gemini_seen_prompts[0])
                self.assertIn("test_calc_tax_rate", gemini_seen_prompts[0])
                self.assertIn("expected 20.0 got 19.0", gemini_seen_prompts[0])

                # Verify ONLY the impacted test file ran and passed
                ok_attempt = res.decision.attempt_details[-1]
                self.assertEqual(ok_attempt.status, "ok")
                self.assertEqual(ok_attempt.tests_run, ["tests/test_tax.py"])
                self.assertIn(ok_attempt.test_runner, {"pytest", "unittest_fallback"})
                # Live disk file is STILL untouched in dry-run mode
                self.assertIn("return amount * 0.18", target.read_text(encoding="utf-8"))

                # 2. Explicit custom verify_cmd runner path + apply_on_success=True
                custom_runner = base / "fake_pytest.py"
                marker_file = base / "invoked_args.json"
                custom_runner.write_text(
                    "import json, pathlib, sys\n"
                    f"pathlib.Path({str(marker_file)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
                    "from src.tax import calc_tax\n"
                    "assert calc_tax(100) == 20.0, f'got {calc_tax(100)}'\n",
                    encoding="utf-8",
                )
                res_apply = orch.try_speculative_solve(
                    order_text="Исправь ставку НДС в `calc_tax` (src/tax.py) на 20%",
                    apply_on_success=True,
                    ollama_client=ol,
                    gemini_client=gm,
                    run_impacted_tests=True,
                    verify_cmd=[sys.executable, str(custom_runner)],
                )
                self.assertEqual(res_apply.decision.resolved_by, "gemini_api")
                self.assertTrue(res_apply.applied_to_disk)
                # Confirm custom pytest CLI received exact impacted test path and applied verified patch to disk!
                self.assertEqual(json.loads(marker_file.read_text(encoding="utf-8")), ["tests/test_tax.py"])
                self.assertIn("return amount * 0.20", target.read_text(encoding="utf-8"))
        finally:
            ol_srv.shutdown()
            ol_srv.server_close()
            gm_srv.shutdown()
            gm_srv.server_close()


if __name__ == "__main__":
    unittest.main()
