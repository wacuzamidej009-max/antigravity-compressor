from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.app.orchestrator import AppOrchestrator
from antigravity_compressor.app.patch_applier import ResilientPatchApplier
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
        return (555, "Antigravity — Project")

    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool:
        return True


class TestV315Step4Orchestrator(unittest.TestCase):
    def test_app_orchestrator_end_to_end_with_window_slicing_secrets_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "billing_service"
            evil = base / "billing_service_evil"
            (proj / "src").mkdir(parents=True)
            (proj / "tests").mkdir()
            evil.mkdir()
            (evil / "secret.py").write_text("TOKEN = 'untouched'\n", encoding="utf-8")

            # Create helper module called from tax.py so PreFlightCriticAgent injects its signature
            (proj / "src" / "rates.py").write_text(
                "def get_region_rate(region: str) -> float:\n    return 0.20\n",
                encoding="utf-8",
            )

            # Create a 220-line file with target function at line ~190 so true AST window slicing is proven!
            filler = "\n".join(f"def helper_{i}() -> int:\n    return {i}\n" for i in range(60))
            target_py = proj / "src" / "tax.py"
            target_py.write_text(
                "from rates import get_region_rate\n\n"
                + filler
                + "\ndef calc_tax(amount: float) -> float:\n"
                "    _r = get_region_rate('RU')\n"
                "    return amount * 0.18\n",
                encoding="utf-8",
            )
            (proj / "tests" / "test_tax.py").write_text(
                "from src.tax import calc_tax\n\ndef test_calc_tax():\n    assert calc_tax(100) == 20.0\n",
                encoding="utf-8",
            )

            clip = _MemClipboard()
            reg = ProjectRegistry(base / "projects.json")
            orch = AppOrchestrator(
                registry=reg,
                bridge_factory=lambda root: AntigravityBridge(root, clipboard=clip, window_ctrl=_StubWindow()),
            )
            orch.register_project(proj, alias="Billing")

            secret_token = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"
            res = orch.process_and_send(
                order_text=f"Обнови ставку НДС в `calc_tax` (src/tax.py) с 0.18 на 0.20; ключ {secret_token}",
                logs_text="FAILED tests/test_tax.py::test_calc_tax - AssertionError: 18.0 != 20.0",
                mode=DeliveryMode.WINDOW_PASTE_AND_SEND,
            )

            self.assertTrue(res.delivery_report.ok)
            self.assertEqual(res.anchor_retention_pct, 100.0)
            self.assertEqual(res.redacted_secrets, 1)
            self.assertNotIn(secret_token, clip.text)
            self.assertIn("<REDACTED_SECRET_1>", clip.text)
            self.assertIn("src/tax.py", clip.text)
            self.assertIn("def calc_tax", clip.text)  # Proves AST window reached line ~190!
            self.assertIn("[IMPACTED_TESTS]", clip.text)
            self.assertIn("Runs processed       : 1", orch.get_roi_report())

            # Apply valid SEARCH/REPLACE patch
            clip.text = (
                "<think>Меняем ставку на 20%</think>\n"
                "FILE: src/tax.py\n"
                "<<<<<<< SEARCH\n"
                "    return amount * 0.18\n"
                "=======\n"
                "    return amount * 0.20\n"
                ">>>>>>> REPLACE"
            )
            caught = orch.catch_reply_from_clipboard()
            apply_ok = orch.apply_patch(caught)
            self.assertTrue(apply_ok.ok)
            self.assertFalse(apply_ok.rolled_back)
            self.assertEqual(apply_ok.files_changed, ["src/tax.py"])
            self.assertIn("return amount * 0.20", target_py.read_text(encoding="utf-8"))

            # Apply unified diff with shifted hunk line number (fuzz test)
            udiff = (
                "--- a/src/tax.py\n"
                "+++ b/src/tax.py\n"
                "@@ -180,2 +180,2 @@\n"
                "     _r = get_region_rate('RU')\n"
                "-    return amount * 0.20\n"
                "+    return amount * _r\n"
            )
            applier = ResilientPatchApplier(proj, run_ruff=False)
            u_rep = applier.apply(udiff, "unified_diff")
            self.assertTrue(u_rep.ok)
            self.assertIn("return amount * _r", target_py.read_text(encoding="utf-8"))

            # Syntax error patch MUST roll back atomically and log lesson in NAPKIN.md
            clip.text = (
                "FILE: src/tax.py\n"
                "<<<<<<< SEARCH\n"
                "    return amount * _r\n"
                "=======\n"
                "    return amount *** _r\n"
                ">>>>>>> REPLACE"
            )
            bad_caught = orch.catch_reply_from_clipboard()
            apply_bad = orch.apply_patch(bad_caught)
            self.assertFalse(apply_bad.ok)
            self.assertTrue(apply_bad.rolled_back)
            self.assertIn("return amount * _r", target_py.read_text(encoding="utf-8"))
            napkin = (proj / ".antigravity" / "NAPKIN.md").read_text(encoding="utf-8")
            self.assertIn("SyntaxError", napkin)

            # Path traversal attack to sibling prefix-matching directory MUST be blocked
            evil_patch = (
                "FILE: ../billing_service_evil/secret.py\n"
                "<<<<<<< SEARCH\n"
                "TOKEN = 'untouched'\n"
                "=======\n"
                "TOKEN = 'pwned'\n"
                ">>>>>>> REPLACE"
            )
            trav_rep = applier.apply(evil_patch, "search_replace")
            self.assertFalse(trav_rep.ok)
            self.assertEqual((evil / "secret.py").read_text(encoding="utf-8"), "TOKEN = 'untouched'\n")


if __name__ == "__main__":
    unittest.main()
