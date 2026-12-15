from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.app.backend_protocol import StandaloneCommanderBackend
from antigravity_compressor.core.project_registry import ProjectRegistry
from antigravity_compressor.modules.antigravity_bridge import AntigravityBridge, DeliveryMode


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
        return (777, "Antigravity — Main")

    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool:
        return True


class TestV31Step3GUI(unittest.TestCase):
    def test_standalone_commander_backend_full_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "shop_api"
            proj.mkdir()
            (proj / "main.py").write_text("def run(): return 1\n", encoding="utf-8")

            clip = _MemClipboard()
            reg = ProjectRegistry(base / "projects.json")
            backend = StandaloneCommanderBackend(
                registry=reg,
                bridge_factory=lambda root: AntigravityBridge(root, clipboard=clip, window_ctrl=_StubWindow()),
            )
            entry = backend.register_project(proj, alias="ShopAPI")
            self.assertEqual(entry.alias, "ShopAPI")

            res1 = backend.process_and_send(
                order_text="Добавь валидацию email в main.py",
                logs_text="ValueError: invalid email",
                mode=DeliveryMode.WINDOW_PASTE_AND_SEND,
            )
            self.assertTrue(res1.delivery_report.ok)
            self.assertEqual(res1.delivery_report.target_window_title, "Antigravity — Main")
            self.assertFalse(res1.kv_cache_hit)
            self.assertIn("[TASK_SPEC]", clip.text)
            self.assertIn("ShopAPI", clip.text)

            res2 = backend.process_and_send(
                order_text="Поправь тест для main.py",
                logs_text="",
                mode=DeliveryMode.WINDOW_PASTE_ONLY,
            )
            self.assertTrue(res2.kv_cache_hit)

            clip.text = (
                "<think>анализ</think>\n"
                "FILE: main.py\n"
                "<<<<<<< SEARCH\nreturn 1\n=======\nreturn 2\n>>>>>>> REPLACE"
            )
            caught = backend.catch_reply_from_clipboard()
            self.assertTrue(caught.has_applicable_patch)
            self.assertEqual(caught.patch_format, "search_replace")
            self.assertNotIn("<think>", caught.cleaned_text)

            applied = backend.apply_patch(caught)
            self.assertTrue(applied.ok)
            self.assertFalse(applied.rolled_back)
            self.assertTrue((proj / ".antigravity" / "last_patch.diff").is_file())


if __name__ == "__main__":
    unittest.main()
