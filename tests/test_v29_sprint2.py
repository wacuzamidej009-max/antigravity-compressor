from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.agents.speculative_router import SpeculativeRouter, VerificationOutcome
from antigravity_compressor.modules.command_wrapper import CommandWrapper
from antigravity_compressor.modules.schema_compactor import SchemaCompactor
from antigravity_compressor.modules.test_impact import TestImpactMapper


class TestV29Sprint2(unittest.TestCase):
    def test_schema_compactor_openapi_json_schema_graphql_and_sql_decimal(self) -> None:
        compactor = SchemaCompactor()
        openapi = json.dumps(
            {
                "openapi": "3.0.3",
                "paths": {
                    "/v1/users": {
                        "post": {
                            "requestBody": {
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "required": ["email"],
                                            "properties": {
                                                "email": {"type": "string"},
                                                "role": {"type": "string"},
                                            },
                                        }
                                    }
                                }
                            },
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"$ref": "#/components/schemas/User"}
                                        }
                                    }
                                }
                            },
                        }
                    }
                },
                "components": {
                    "schemas": {
                        "User": {
                            "required": ["id"],
                            "properties": {"id": {"type": "integer"}},
                        }
                    }
                },
            }
        )
        oa_res = compactor.compact_openapi(openapi)
        self.assertIn("POST /v1/users (email:string, role:string?) -> 200:User", oa_res.compact_dsl)
        self.assertIn("/v1/users", oa_res.anchors)
        self.assertIn("User", oa_res.anchors)

        # Verify DECIMAL(10, 2) paren-safe splitting bug fix!
        sql = (
            "CREATE TABLE invoices ("
            "id BIGINT PRIMARY KEY, "
            "email VARCHAR(255) UNIQUE NOT NULL, "
            "amount DECIMAL(10, 2) NOT NULL"
            ");"
        )
        sql_res = compactor.compact_sql_ddl(sql)
        self.assertIn("TABLE invoices(id:BIGINT PK, email:VARCHAR(255) UQ/NN, amount:DECIMAL(10,2) NN)", sql_res.compact_dsl)
        self.assertIn("amount", sql_res.anchors)

        gql = "type Order {\n  id: ID!\n  total: Float!\n}\n"
        gql_res = compactor.compact_graphql(gql)
        self.assertIn("TYPE Order{id: ID!, total: Float!}", gql_res.compact_dsl)

        jschema = json.dumps(
            {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Payment", "required": ["id"], "properties": {"id": {"type": "string"}, "note": {"type": "string"}}}
        )
        js_res = compactor.compact_json_schema(jschema)
        self.assertIn("SCHEMA Payment{id:string, note:string?}", js_res.compact_dsl)

    def test_speculative_router_resolves_locally_and_escalates_on_fail(self) -> None:
        router = SpeculativeRouter(draft_tiers=("local_ollama", "gemini_api"), max_draft_attempts=2)
        ok_res = router.execute(
            "fix bug",
            generator=lambda tier, _: f"patch_from_{tier}",
            verifier=lambda p: VerificationOutcome(passed=True),
        )
        self.assertEqual(ok_res.resolved_by, "local_ollama")
        self.assertFalse(ok_res.escalated_to_antigravity)

        fail_res = router.execute(
            "complex migration",
            generator=lambda tier, _: f"bad_patch_{tier}",
            verifier=lambda p: VerificationOutcome(passed=False, compact_error="AssertionError: schema mismatch"),
        )
        self.assertEqual(fail_res.resolved_by, "antigravity")
        self.assertTrue(fail_res.escalated_to_antigravity)
        self.assertIn("schema mismatch", fail_res.diagnosis_block)

    def test_test_impact_mapper_and_command_wrapper_path_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            sibling = Path(tmp) / "repo_evil"
            (root / "src").mkdir(parents=True)
            (root / "tests").mkdir()
            sibling.mkdir()
            (sibling / "leak.py").write_text("SECRET = 1\n", encoding="utf-8")

            (root / "src" / "billing.py").write_text("def calc_vat(x): return x * 0.2\n", encoding="utf-8")
            (root / "tests" / "test_billing.py").write_text(
                "from src.billing import calc_vat\n\ndef test_calc_vat_basic():\n    assert calc_vat(100) == 20\n",
                encoding="utf-8",
            )

            mapper = TestImpactMapper(root)
            impacted = mapper.find_impacted_tests(["src/billing.py"], ["calc_vat"])
            rendered = mapper.render_for_slices(impacted)
            self.assertIn("tests/test_billing.py", rendered)
            self.assertIn("def test_calc_vat_basic():", rendered)

            wrapper = CommandWrapper(root, auto_copy_clipboard=False)
            res = wrapper.run_wrapped(
                [sys.executable, "-c", f"import sys; print('FAILED tests/test_billing.py:3 {sibling}/leak.py:1'); sys.exit(1)"]
            )
            self.assertEqual(res.returncode, 1)
            self.assertIn("[WRAP_FIX_PACKET]", res.fix_packet)
            self.assertIn("tests/test_billing.py:3", res.traceback_files)
            # Sibling prefix-collision directory must NOT leak into traceback_files
            self.assertFalse(any("leak.py" in ref for ref in res.traceback_files))


if __name__ == "__main__":
    unittest.main()
