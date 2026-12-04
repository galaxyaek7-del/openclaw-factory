# -*- coding: utf-8 -*-
"""Read-only pending-verified-sales reconciler tests.

Every case uses temp ledgers. Nothing here calls a platform or writes the
real data/ ledgers.
"""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parent.parent
MOD_PATH = FACTORY_DIR / "scripts" / "pending_verified_sales.py"


def _load():
    spec = importlib.util.spec_from_file_location("pending_verified_sales", MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pending_verified_sales"] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def _write_lines(path, lines):
    with open(path, "w", encoding="utf-8") as handle:
        for line in lines:
            handle.write(line + "\n")


def _sale(platform="gumroad", sale_id="sale_123", price="15.00", **raw):
    payload = {"id": sale_id, "price": price, "product_id": "B14-001"}
    payload.update(raw)
    return json.dumps({"event_type": "sale", "platform": platform, "raw": payload})


class PendingVerifiedSalesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.sales = self.dir / "sales_ledger.jsonl"
        self.verified = self.dir / "verified_transactions.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_files_report_zero(self):
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["sales_events"], 0)
        self.assertEqual(result["verified_ids"], 0)
        self.assertEqual(result["pending"], [])

    def test_real_sale_is_pending_with_ready_call(self):
        _write_lines(self.sales, [_sale()])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(len(result["pending"]), 1)
        item = result["pending"][0]
        self.assertEqual(item["platform"], "gumroad")
        self.assertEqual(item["transaction_id"], "sale_123")
        self.assertEqual(item["product_id"], "B14-001")
        self.assertEqual(item["amount"], 15.0)
        self.assertTrue(item["amount_known"])
        self.assertIn("record_transaction", item["suggested_call"])
        self.assertIn("sale_123", item["suggested_call"])

    def test_already_verified_is_not_pending(self):
        _write_lines(self.sales, [_sale()])
        _write_lines(self.verified, [json.dumps({"transaction_id": "sale_123"})])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["verified_ids"], 1)
        self.assertEqual(result["pending"], [])

    def test_test_sale_is_excluded(self):
        _write_lines(self.sales, [_sale(test=True)])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["pending"], [])
        self.assertEqual(len(result["excluded"]), 1)
        self.assertEqual(result["excluded"][0]["reason"], "test/simulation sale")

    def test_simulation_flag_is_excluded(self):
        _write_lines(self.sales, [_sale(simulation=True)])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["excluded"][0]["reason"], "test/simulation sale")

    def test_test_id_prefix_is_excluded(self):
        _write_lines(self.sales, [_sale(sale_id="test_abc")])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["excluded"][0]["reason"], "test/simulation sale")

    def test_duplicate_deliveries_count_once(self):
        _write_lines(self.sales, [_sale(), _sale()])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["sales_events"], 2)
        self.assertEqual(len(result["pending"]), 1)

    def test_malformed_lines_are_ignored(self):
        _write_lines(self.sales, ["{not json", _sale()])
        _write_lines(self.verified, ["{not json", json.dumps({"transaction_id": "other"})])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(len(result["pending"]), 1)
        self.assertEqual(result["verified_ids"], 1)

    def test_missing_transaction_id_is_excluded(self):
        line = json.dumps({"event_type": "sale", "platform": "gumroad", "raw": {"price": "5"}})
        _write_lines(self.sales, [line])
        result = mod.pending_sales(self.sales, self.verified)
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["excluded"][0]["reason"], "no platform transaction id")

    def test_unknown_amount_has_no_ready_call(self):
        line = json.dumps({
            "event_type": "sale",
            "platform": "gumroad",
            "raw": {"id": "sale_999", "product_id": "B14-001"},
        })
        _write_lines(self.sales, [line])
        result = mod.pending_sales(self.sales, self.verified)
        item = result["pending"][0]
        self.assertFalse(item["amount_known"])
        self.assertIsNone(item["amount"])
        self.assertIsNone(item["suggested_call"])

    def test_json_cli_output(self):
        _write_lines(self.sales, [_sale()])
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = mod.main(["--json", "--sales", str(self.sales), "--verified", str(self.verified)])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(len(payload["pending"]), 1)
        self.assertEqual(payload["pending"][0]["transaction_id"], "sale_123")

    def test_text_report_says_zero_when_empty(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            mod.main(["--sales", str(self.sales), "--verified", str(self.verified)])
        self.assertIn("Verified revenue remains 0", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
