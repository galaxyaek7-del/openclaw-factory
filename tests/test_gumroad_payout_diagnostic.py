# -*- coding: utf-8 -*-
"""Read-only Gumroad payout diagnostic tests.

All API responses are injected fakes. Nothing here calls Gumroad or reads .env.
"""
import importlib.util
import json
import sys
import unittest
import urllib.parse
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parent.parent
MOD_PATH = FACTORY_DIR / "scripts" / "gumroad_payout_diagnostic.py"


def _load():
    spec = importlib.util.spec_from_file_location("gumroad_payout_diagnostic", MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gumroad_payout_diagnostic"] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def _resp(data, status=200):
    return status, json.dumps(data)


def make_get(products_by_key, sales=None, probes=None):
    def get(url, token=None, timeout=30):
        p = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(p.query)
        key = q.get("page_key", [None])[0]
        if p.path.endswith("/products"):
            if key not in products_by_key:
                return 404, '{"success":false}'
            return _resp(products_by_key[key])
        if p.path.endswith("/sales"):
            return _resp({"success": True, "sales": (sales or []) if key is None else []})
        if probes and p.path in probes:
            return probes[p.path]
        return 404, '{"success":false}'
    return get


def product(i, published=True, price=None):
    return {
        "id": f"id-{i}",
        "name": f"Product {i}",
        "price": 900 if price is None else price,
        "published": published,
        "short_url": f"https://x.gumroad.com/l/p{i}",
    }


PAGES = {
    None: {"success": True, "products": [product(i) for i in range(10)], "next_page_key": "k2"},
    "k2": {"success": True, "products": [product(i) for i in range(10, 20)], "next_page_key": "k3"},
    "k3": {"success": True, "products": [product(i) for i in range(20, 25)]},
}

PROBES = {
    "/v2/payouts": (200, '{"success":true,"payouts":[]}'),
    "/v2/payout": (404, '{"status":404,"error":"Not Found"}'),
    "/v2/balance": (404, '{"status":404,"error":"Not Found"}'),
    "/v2/user": (200, '{"success":true,"user":{"name":"x"}}'),
    "/v2/account": (404, '{"status":404,"error":"Not Found"}'),
}


class GumroadPayoutDiagnosticTest(unittest.TestCase):
    def test_pagination_reaches_every_product(self):
        report = mod.build_report("t", make_get(PAGES, probes=PROBES))
        self.assertEqual(report["products_returned"], 25)
        self.assertEqual(report["products_pages"], 3)
        self.assertEqual(report["api_published_count"], 25)
        self.assertTrue(report["products_inventory_complete"])

    def test_field_fallbacks_price_and_short_url(self):
        rows = mod.summarize_products([{"id": "a", "price": 1499, "short_url": "u"}])
        self.assertEqual(rows[0]["price_cents"], 1499)
        self.assertEqual(rows[0]["url"], "u")

    def test_payouts_list_readable_but_bank_is_not(self):
        surface = mod.classify_payout_surface({
            "/v2/payouts": {"http_status": 200},
            "/v2/user": {"http_status": 200},
            "/v2/balance": {"http_status": 404},
            "/v2/account": {"http_status": 404},
        })
        self.assertTrue(surface["payouts_list_readable"])
        self.assertTrue(surface["payout_state_readable"])
        self.assertFalse(surface["balance_readable"])
        self.assertFalse(surface["account_readable"])
        self.assertTrue(surface["user_profile_readable"])

    def test_user_profile_alone_is_not_payout_state(self):
        surface = mod.classify_payout_surface({"/v2/user": {"http_status": 200}})
        self.assertFalse(surface["payout_state_readable"])

    def test_sale_price_is_dollars_not_cents(self):
        summary = mod.summarize_sales([
            {"id": "s1", "price": 29.0},
            {"id": "s2", "price": 9.5, "refunded": True},
        ])
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["gross_usd"], 38.5)
        self.assertEqual(summary["refunded_count"], 1)
        self.assertEqual(summary["unknown_price_count"], 0)

    def test_repeated_page_key_is_reported_not_looped(self):
        pages = {
            None: {"success": True, "products": [product(1)], "next_page_key": "same"},
            "same": {"success": True, "products": [product(2)], "next_page_key": "same"},
        }
        report = mod.build_report("t", make_get(pages, probes=PROBES))
        self.assertFalse(report["products_inventory_complete"])
        self.assertIn("repeated", report["products_error"])
        self.assertEqual(report["products_returned"], 2)

    def test_http_error_keeps_partial_inventory(self):
        def get(url, token=None, timeout=30):
            p = urllib.parse.urlparse(url)
            key = urllib.parse.parse_qs(p.query).get("page_key", [None])[0]
            if p.path.endswith("/products"):
                if key is None:
                    return _resp(PAGES[None])
                return 500, "boom"
            if p.path in PROBES:
                return PROBES[p.path]
            return 404, '{"success":false}'

        report = mod.build_report("t", get)
        self.assertEqual(report["products_returned"], 10)
        self.assertFalse(report["products_inventory_complete"])
        self.assertIn("HTTP 500", report["products_error"])

    def test_token_never_appears_in_report(self):
        report = mod.build_report("SECRET-TOKEN-123", make_get(PAGES, probes=PROBES))
        self.assertNotIn("SECRET-TOKEN-123", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
