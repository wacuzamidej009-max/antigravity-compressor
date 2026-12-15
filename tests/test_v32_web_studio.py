"""Tests for Web Studio HTTP server, modern HTML UI, SmartAutoDispatcher, and self-test."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from antigravity_compressor import cli
from antigravity_compressor.app.orchestrator import AppOrchestrator
from antigravity_compressor.app.web_studio import (
    SmartAutoDispatcher,
    create_studio_server,
    run_studio_self_test,
)
from antigravity_compressor.core.project_registry import ProjectRegistry
from antigravity_compressor.modules.antigravity_bridge import AntigravityBridge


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
        return (777, "Antigravity — Studio")

    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool:
        return True


class TestWebStudioAndSmartAutoDispatcher(unittest.TestCase):
    def test_smart_classifier_splits_tasks_tracebacks_and_patches(self) -> None:
        kind_t, ord_t, log_t = SmartAutoDispatcher.classify_and_split("Исправь баг в billing.py")
        self.assertEqual(kind_t, "task")
        self.assertEqual(ord_t, "Исправь баг в billing.py")
        self.assertEqual(log_t, "")

        tb = (
            "Почини расчёт скидки\n"
            "Traceback (most recent call last):\n"
            '  File "src/billing.py", line 4, in calc\n'
            "AssertionError: 19 != 20"
        )
        kind_l, ord_l, log_l = SmartAutoDispatcher.classify_and_split(tb)
        self.assertEqual(kind_l, "traceback_or_log")
        self.assertIn("Почини расчёт скидки", ord_l)
        self.assertIn("Traceback", log_l)

        patch = (
            "FILE: src/calc.py\n"
            "<<<<<<< SEARCH\n"
            "return a - b\n"
            "=======\n"
            "return a + b\n"
            ">>>>>>> REPLACE"
        )
        kind_p, _, _ = SmartAutoDispatcher.classify_and_split(patch)
        self.assertEqual(kind_p, "patch")

    def test_web_studio_http_full_auto_flow_and_patch_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "studio_demo"
            (proj / "src").mkdir(parents=True)
            (proj / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

            clip = _MemClipboard()
            reg = ProjectRegistry(base / "projects.json")
            orch = AppOrchestrator(
                registry=reg,
                bridge_factory=lambda root: AntigravityBridge(root, clipboard=clip, window_ctrl=_StubWindow()),
            )
            orch.register_project(proj, alias="StudioDemo")

            srv = create_studio_server(host="127.0.0.1", port=0, orchestrator=orch)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # 1. GET / returns rich Russian Web Studio HTML
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                    html = r.read().decode("utf-8")
                self.assertIn("Antigravity Commander Studio", html)
                self.assertIn("Как пользоваться за 30 секунд", html)

                # 2. GET /api/state returns active project and presets
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5) as r:
                    st = json.loads(r.read().decode("utf-8"))
                self.assertEqual(st["active_project"]["alias"], "StudioDemo")
                self.assertIn("lmstudio", st["presets"])
                self.assertIn("anthropic", st["presets"])

                def _post(ep: str, payload: dict) -> dict:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}{ep}",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=15) as r:
                        return json.loads(r.read().decode("utf-8"))

                # 3. Auto-route pasted traceback -> compresses and delivers to Antigravity IDE
                auto_tb = _post(
                    "/api/auto",
                    {
                        "mode": "auto",
                        "text": (
                            "Исправь `add` в src/calc.py\n"
                            "Traceback (most recent call last):\n"
                            '  File "src/calc.py", line 2, in add\n'
                            "AssertionError: expected 5"
                        ),
                    },
                )
                self.assertTrue(auto_tb["ok"])
                self.assertEqual(auto_tb["detected_kind"], "traceback_or_log")
                self.assertIn("src/calc.py", auto_tb["output_text"])
                self.assertIn("src/calc.py", clip.text)

                # 4. Auto-route pasted AI patch -> automatically verified and applied to disk!
                patch_text = (
                    "<think>fixing minus to plus</think>\n"
                    "FILE: src/calc.py\n"
                    "<<<<<<< SEARCH\n"
                    "return a - b\n"
                    "=======\n"
                    "return a + b\n"
                    ">>>>>>> REPLACE"
                )
                auto_patch = _post("/api/auto", {"mode": "auto", "text": patch_text})
                self.assertTrue(auto_patch["ok"])
                self.assertEqual(auto_patch["detected_kind"], "patch")
                self.assertEqual(auto_patch["action_taken"], "patch_apply")
                self.assertIn("return a + b", (proj / "src" / "calc.py").read_text(encoding="utf-8"))

                # 5. Repomix IR button endpoint
                rm = _post("/api/repomix", {})
                self.assertGreaterEqual(rm["files_included"], 1)
                self.assertIn("@REPO", rm["preview"])

                # 6. Headless self-test + CLI --self-test
                out_json = base / "st.json"
                self.assertEqual(run_studio_self_test(out_file=str(out_json)), 0)
                self.assertEqual(json.loads(out_json.read_text(encoding="utf-8"))["status"], "ok")
                self.assertEqual(cli.main(["studio", "--self-test"]), 0)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
