from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from antigravity_compressor import cli
from antigravity_compressor.agents.router_egress import (
    AdaptiveBudgeter,
    QuotaCircuitBreaker,
    RouterEgress,
    SwarmDecomposerAgent,
)
from antigravity_compressor.app.bundle_exporter import BundleExporter
from antigravity_compressor.modules.mcp_server import MCPToolDispatcher
from antigravity_compressor.modules.semantic_cache import SqliteVecSemanticCache
from antigravity_compressor.modules.shadow_simulator import ShadowSimulator
from antigravity_compressor.modules.symbol_graph import SymbolGraph

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestV32Step5BundleAndUpgrades(unittest.TestCase):
    def test_four_tier_router_circuit_breaker_and_adaptive_budgeter(self) -> None:
        cb = QuotaCircuitBreaker(max_failures=2, cooldown_seconds=60)
        router = RouterEgress(max_local_chars=2000, circuit_breaker=cb)

        self.assertEqual(
            router.route("fix typo", 1, 500, semantic_cache_hit=True).tier,
            "semantic_cache",
        )
        self.assertEqual(
            router.route("fix typo", 1, 500, ollama_available=True, gemini_available=False).tier,
            "local_ollama",
        )
        self.assertEqual(
            router.route("update helper", 2, 3000, ollama_available=True, gemini_available=True).tier,
            "gemini_api",
        )
        self.assertEqual(
            router.route("security architecture migration", 4, 8000, ollama_available=True, gemini_available=True).tier,
            "antigravity",
        )

        # Trip circuit breaker
        cb.record_failure(now=100.0)
        self.assertTrue(cb.record_failure(now=101.0))
        dec = router.route("architecture migration", 4, 8000, now=110.0)
        self.assertTrue(dec.circuit_breaker_tripped)
        self.assertEqual(dec.tier, "local_ollama")

        budget = AdaptiveBudgeter().allocate("local_ollama", has_logs=True, file_count=1)
        self.assertLessEqual(budget.code_chars, 5000)

    def test_semantic_cache_exact_cosine_and_ast_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteVecSemanticCache(Path(tmp) / "sem.db", similarity_threshold=0.80, ttl_seconds=600)
            cache.put("ast_hash_1", "Fix tax calculation rounding in billing.py", "[PACKET_V1]", "antigravity", now=100.0)

            hit_exact = cache.get("ast_hash_1", "Fix tax calculation rounding in billing.py", now=120.0)
            self.assertTrue(hit_exact.hit)
            self.assertEqual(hit_exact.match_type, "exact")

            hit_sem = cache.get("ast_hash_1", "Fix tax calculation rounding inside billing.py", now=125.0)
            self.assertTrue(hit_sem.hit)
            self.assertEqual(hit_sem.match_type, "semantic")

            # Repo AST changed -> automatic cache invalidation
            miss_stale = cache.get("ast_hash_2", "Fix tax calculation rounding in billing.py", now=130.0)
            self.assertFalse(miss_stale.hit)

    def test_symbol_graph_and_swarm_decomposer_and_mcp_dispatcher(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("import b\ndef fn_a(): return b.fn_b()\n", encoding="utf-8")
            (root / "b.py").write_text("def fn_b(): return 42\n", encoding="utf-8")
            (root / "c.py").write_text("def fn_c(): return 99\n", encoding="utf-8")

            graph = SymbolGraph(root)
            s1 = graph.refresh()
            self.assertEqual(s1["updated"], 3)
            s2 = graph.refresh()
            self.assertEqual(s2["skipped"], 3)

            comps = SwarmDecomposerAgent.decompose(["a.py", "b.py", "c.py"], graph)
            self.assertEqual(len(comps), 2)
            self.assertIn(["a.py", "b.py"], comps)
            self.assertIn(["c.py"], comps)

            mcp = MCPToolDispatcher(root)
            qres = mcp.query_symbol_graph("fn_b")
            self.assertTrue(any(f["rel_path"] == "b.py" for f in qres["files"]))
            nres = mcp.record_napkin("ZeroDivisionError", "Guard denominator != 0")
            self.assertTrue(nres["ok"])

    def test_bundle_exporter_verify_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_zip = Path(tmp) / "bundle.zip"
            exporter = BundleExporter(REPO_ROOT)
            rep = exporter.export_bundle(output_path=out_zip)
            self.assertGreater(rep.file_count, 20)
            self.assertTrue(out_zip.is_file())

            v_ok = BundleExporter.verify_bundle(out_zip)
            self.assertTrue(v_ok.ok)
            self.assertEqual(v_ok.verified_files, rep.file_count)

            # Tamper with one archived file and verify SHA-256 catches it
            tampered_zip = Path(tmp) / "tampered.zip"
            with zipfile.ZipFile(out_zip, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename.endswith("README.md"):
                        data += b"\nTAMPERED"
                    zout.writestr(info, data)

            v_bad = BundleExporter.verify_bundle(tampered_zip)
            self.assertFalse(v_bad.ok)
            self.assertTrue(any("SHA-256 mismatch" in e for e in v_bad.errors))

    def test_shadow_simulator_and_cli_smoke(self) -> None:
        bench = ShadowSimulator().run(REPO_ROOT)
        self.assertGreaterEqual(len(bench.scenarios), 4)
        self.assertEqual(bench.min_anchor_retention_pct, 100.0)
        self.assertGreater(bench.mean_saving_pct, 40.0)
        self.assertGreater(bench.kv_hit_rate_pct, 50.0)

        self.assertEqual(cli.main(["doctor"]), 0)
        self.assertEqual(cli.main(["index", "--repo", str(REPO_ROOT), "--quiet"]), 0)


if __name__ == "__main__":
    unittest.main()
