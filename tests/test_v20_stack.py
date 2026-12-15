from __future__ import annotations

import json
import unittest
import urllib.request

from antigravity_compressor.core.optional_deps import OptionalDeps
from antigravity_compressor.core.secret_sanitizer import SecretSanitizerAgent
from antigravity_compressor.modules.context_pruner import ContextPruner, StructuredPayloadCompactor
from antigravity_compressor.modules.gateway import serve_gateway_background


class TestV20Stack(unittest.TestCase):
    def test_optional_deps_reports_cleanly(self) -> None:
        rep = OptionalDeps.capability_report()
        self.assertIn("python_modules", rep)
        self.assertIn("cli_binaries", rep)
        self.assertIsNone(OptionalDeps.get_module("nonexistent_module_xyz_999"))

    def test_structured_payload_compactor_json_to_tsv(self) -> None:
        records = [
            {"id": i, "module": f"mod_{i}", "status": "ok", "tokens": 100 + i}
            for i in range(25)
        ]
        raw = json.dumps(records, indent=2)
        compact = StructuredPayloadCompactor.compact_json_text(raw)
        self.assertTrue(compact.startswith("[TSV_TABLE]\n"))
        self.assertIn("id\tmodule\tstatus\ttokens", compact)
        self.assertLess(len(compact), len(raw) * 0.5)

    def test_context_pruner_strips_vendor_frames_and_keeps_force_tokens(self) -> None:
        raw_log = (
            "Traceback (most recent call last):\n"
            '  File "/usr/lib/python3.12/site-packages/uvicorn/main.py", line 99, in run\n'
            "    server.run()\n"
            '  File "src/app/billing.py", line 17, in charge\n'
            "    raise ValueError('bad_amount')\n"
            + ("INFO: heartbeat ok\n" * 10)
        )
        pruned = ContextPruner(max_log_chars=2000).prune(raw_log, force_tokens=["src/app/billing.py"])
        self.assertIn("src/app/billing.py", pruned)
        self.assertNotIn("uvicorn/main.py", pruned)
        self.assertIn("PRUNED 1 vendor", pruned)
        self.assertEqual(pruned.count("INFO: heartbeat ok"), 1)

    def test_secret_sanitizer_masks_and_restores_roundtrip(self) -> None:
        agent = SecretSanitizerAgent()
        secret_key = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"
        gh_tok = "ghp_1234567890abcdefghijklmnopqrstuvwx"
        db_url = "postgresql://admin:SuperSecretPass99@db.internal:5432/prod"
        raw = f"OPENAI_API_KEY={secret_key}\nTOKEN={gh_tok}\nDATABASE_URL={db_url}\n"

        res = agent.sanitize(raw)
        self.assertGreaterEqual(res.redacted_count, 3)
        self.assertNotIn(secret_key, res.sanitized_text)
        self.assertNotIn(gh_tok, res.sanitized_text)
        self.assertNotIn("SuperSecretPass99", res.sanitized_text)
        self.assertIn("<REDACTED_SECRET_1>", res.sanitized_text)

        restored = agent.restore(res.sanitized_text)
        self.assertEqual(restored, raw)

    def test_local_http_gateway_health_and_chat_compaction(self) -> None:
        server, _thread = serve_gateway_background(host="127.0.0.1", port=0)
        port = server.server_address[1]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")

            payload = {
                "model": "antigravity-local",
                "messages": [
                    {"role": "system", "content": "STATIC_RULES"},
                    {"role": "assistant", "content": "<<<<<<< SEARCH\n" + ("x" * 500) + "\n=======\ny\n>>>>>>> REPLACE"},
                    {"role": "user", "content": "Use key sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"},
                    {"role": "assistant", "content": "ok"},
                    {"role": "user", "content": "next turn"},
                    {"role": "assistant", "content": "recent"},
                    {"role": "user", "content": "final check"},
                ],
            }
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                stats = data["ag_compressor_stats"]
                self.assertLess(stats["compressed_chars"], stats["raw_chars"])
                self.assertEqual(stats["redacted_secrets"], 1)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
