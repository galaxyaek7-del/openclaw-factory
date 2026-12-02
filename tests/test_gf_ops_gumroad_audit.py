"""Cycle 96 — GF-GUMROAD-READONLY-AUDIT report assembly (no live network, no PII)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import gumroad_audit as ga  # noqa: E402


def _products():
    return [
        {"id": "p1", "name": "Kit", "published": True, "price": 7900,
         "sales_count": 0, "file_info": {"Size": "17.8 KB", "Length": "6 pages"}, "short_url": "u1"},
        {"id": "p2", "name": "Empty", "published": True, "price": 1500,
         "sales_count": 0, "file_info": {}, "short_url": "u2"},
    ]


def _sales():
    return [
        {"id": "s1", "price": 5000, "refunded": False, "email": "buyer@example.com"},
        {"id": "s2", "price": 1000, "refunded": True, "email": "other@example.com"},
    ]


class TestGumroadAudit(unittest.TestCase):
    def test_ok_path_and_aggregates(self):
        rep = ga.build_report(token="fake", list_products_fn=lambda t: _products(),
                              get_sales_fn=lambda t: _sales(),
                              get_product_fn=lambda t, pid: {"files": []})
        self.assertEqual(rep["products"]["count"], 2)
        self.assertEqual(rep["products"]["published_count"], 2)
        self.assertEqual(rep["products"]["published_without_file"], ["p2"])
        self.assertTrue(rep["products"]["items"][0]["has_file"])
        self.assertEqual(rep["sales"]["count"], 2)
        self.assertEqual(rep["sales"]["refunded_count"], 1)
        self.assertEqual(rep["sales"]["gross_usd"], 60.0)

    def test_empty_file_info_is_not_proof_of_missing_file(self):
        # Cycle 97 regression: the real $155 EU AI Act listing returns
        # file_info={} while files[] holds 2 real PDFs. An empty file_info must
        # never be reported as "published without file".
        rep = ga.build_report(
            token="fake", list_products_fn=lambda t: _products(), get_sales_fn=lambda t: [],
            get_product_fn=lambda t, pid: {"files": [{"name": "real.pdf", "size": 12345}]})
        self.assertEqual(rep["products"]["published_without_file"], [])
        self.assertEqual(rep["products"]["published_without_file_unconfirmed"], [])

    def test_unverified_candidates_are_unconfirmed_never_asserted_missing(self):
        rep = ga.build_report(token="fake", list_products_fn=lambda t: _products(),
                              get_sales_fn=lambda t: [])
        self.assertEqual(rep["products"]["published_without_file"], [])
        self.assertEqual(rep["products"]["published_without_file_unconfirmed"], ["p2"])

    def test_no_buyer_pii_in_report(self):
        rep = ga.build_report(token="fake", list_products_fn=lambda t: _products(),
                              get_sales_fn=lambda t: _sales())
        blob = json.dumps(rep)
        self.assertNotIn("buyer@example.com", blob)
        self.assertNotIn('"email"', blob)

    def test_missing_token_is_unavailable_not_zero(self):
        rep = ga.build_report(token=None, list_products_fn=lambda t: _products(),
                              get_sales_fn=lambda t: _sales())
        self.assertEqual(rep["products"]["status"], "UNAVAILABLE")

    def test_api_failure_is_unavailable(self):
        def boom(_t):
            raise RuntimeError("api down")
        rep = ga.build_report(token="fake", list_products_fn=boom, get_sales_fn=lambda t: [])
        self.assertEqual(rep["products"]["status"], "UNAVAILABLE")
        self.assertFalse(rep["scope_complete"])

    def test_sales_failure_keeps_products_ok(self):
        def boom(_t):
            raise RuntimeError("sales down")
        rep = ga.build_report(token="fake", list_products_fn=lambda t: _products(), get_sales_fn=boom)
        self.assertEqual(rep["products"]["status"], "OK")
        self.assertEqual(rep["sales"]["status"], "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
