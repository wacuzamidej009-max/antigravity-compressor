from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.core.secret_sanitizer import SecretSanitizerAgent
from antigravity_compressor.modules.antigravity_bridge import AntigravityBridge, DeliveryMode
from antigravity_compressor.modules.response_catcher import ResponseCatcher


class _FakeClipboard:
    def __init__(self) -> None:
        self.value = ""

    def copy_text(self, text: str) -> bool:
        self.value = text
        return True

    def read_text(self) -> str:
        return self.value


class _FakeWindowCtrl:
    def __init__(self, found: tuple[int, str] | None) -> None:
        self.found = found
        self.last_call: dict = {}

    def find_window(self, title_hints: tuple[str, ...]) -> tuple[int, str] | None:
        return self.found

    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool:
        self.last_call = {"hwnd": hwnd, "press_enter": press_enter}
        return True


class TestV305Step2Bridge(unittest.TestCase):
    def test_bridge_window_delivery_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip = _FakeClipboard()
            win_ok = _FakeWindowCtrl(found=(1024, "Antigravity — Workspace"))
            bridge = AntigravityBridge(root, clipboard=clip, window_ctrl=win_ok)

            rep = bridge.deliver(
                "[TASK_SPEC] Починить авторизацию",
                project_alias="MyApp",
                mode=DeliveryMode.WINDOW_PASTE_AND_SEND,
            )
            self.assertTrue(rep.ok)
            self.assertFalse(rep.fallback_triggered)
            self.assertEqual(rep.target_window_title, "Antigravity — Workspace")
            self.assertEqual(win_ok.last_call, {"hwnd": 1024, "press_enter": True})
            self.assertEqual(clip.value, "[TASK_SPEC] Починить авторизацию")

            # Fallback when Antigravity window is closed
            bridge_no_win = AntigravityBridge(root, clipboard=clip, window_ctrl=_FakeWindowCtrl(found=None))
            rep_fb = bridge_no_win.deliver("[TASK_SPEC] Рефакторинг", project_alias="MyApp")
            self.assertTrue(rep_fb.ok)
            self.assertTrue(rep_fb.fallback_triggered)
            self.assertEqual(rep_fb.mode_used, DeliveryMode.CLIPBOARD_ONLY.value)

            q_file = root / ".antigravity" / "command_queue.json"
            saved = json.loads(q_file.read_text(encoding="utf-8"))
            self.assertEqual(len(saved), 2)

    def test_response_catcher_parses_search_replace_unified_and_restores_secrets(self) -> None:
        san = SecretSanitizerAgent()
        san_res = san.sanitize("API_KEY=sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456")
        placeholder = next(iter(san_res.secret_map.keys()))

        raw = (
            "<think>Проверим файл auth.py...</think>\n"
            "FILE: src/auth.py\n"
            "<<<<<<< SEARCH\n"
            "return False\n"
            "=======\n"
            f'return "{placeholder}"\n'
            ">>>>>>> REPLACE"
        )
        caught = ResponseCatcher(sanitizer=san).parse(raw)
        self.assertEqual(caught.patch_format, "search_replace")
        self.assertTrue(caught.has_applicable_patch)
        self.assertNotIn("<think>", caught.cleaned_text)
        self.assertIn("sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456", caught.cleaned_text)
        self.assertEqual(caught.target_files, ["src/auth.py"])

        udiff = "--- a/src/auth.py\n+++ b/src/auth.py\n@@ -1,1 +1,1 @@\n-old\n+new\n"
        caught_u = ResponseCatcher().parse(udiff)
        self.assertEqual(caught_u.patch_format, "unified_diff")
        self.assertTrue(caught_u.has_applicable_patch)
        self.assertEqual(caught_u.target_files, ["src/auth.py"])


if __name__ == "__main__":
    unittest.main()
