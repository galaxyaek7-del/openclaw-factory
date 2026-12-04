# -*- coding: utf-8 -*-
"""Read-only registry-vs-Gumroad publication reconciler tests.

All API responses are injected fakes. Nothing here calls Gumroad or writes a
registry.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parent.parent
MOD_PATH = FACTORY_DIR / "scripts" / "verify_registry_publication.py"


def _load():
    spec = importlib.util.spec_from_file_location("verify_registry_publication", MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_registry_publication"] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def product(internal_id="GR-1", published=False, state="UPLOAD_COMPLETED", price=900, gumroad="gid-1"):
    return {
        "internal_id": internal_id,
        "primary_state": state,
        "published": published,
        "price_cents": price,
        "external_ids": {"gumroad": gumroad} if gumroad else {},
    }


class VerifyRegistryPublicationTest(unittest.TestCase):
    def test_confirmed_unpublished(self):
        result = mod.verify([product()], lambda _pid: {"published": False, "deleted": False, "price": 900})
        self.assertEqual(result["results"][0]["state"], "CONFIRMED_UNPUBLISHED")
        self.assertEqual(result["summary"]["CONFIRMED_UNPUBLISHED"], 1)

    def test_confirmed_published(self):
        result = mod.verify([product(published=True)], lambda _pid: {"published": True, "deleted": False, "price": 900})
        self.assertEqual(result["results"][0]["state"], "CONFIRMED_PUBLISHED")

    def test_registry_stale_when_platform_published(self):
        result = mod.verify([product(published=False)], lambda _pid: {"published": True, "deleted": False, "price": 900})
        self.assertEqual(result["results"][0]["state"], "PUBLICATION_MISMATCH_REGISTRY_STALE")

    def test_registry_stale_when_platform_unpublished(self):
        result = mod.verify([product(published=True)], lambda _pid: {"published": False, "deleted": False, "price": 900})
        self.assertEqual(result["results"][0]["state"], "PUBLICATION_MISMATCH_REGISTRY_STALE")

    def test_deleted(self):
        result = mod.verify([product()], lambda _pid: {"published": False, "deleted": True, "price": 900})
        self.assertEqual(result["results"][0]["state"], "DELETED")

    def test_no_gumroad_id(self):
        result = mod.verify([product(gumroad=None)], lambda _pid: self.fail("must not call the API"))
        self.assertEqual(result["results"][0]["state"], "NO_GUMROAD_ID")

    def test_api_error_is_blocked(self):
        def boom(_pid):
            raise RuntimeError("network down")
        result = mod.verify([product()], boom)
        self.assertEqual(result["results"][0]["state"], "BLOCKED_UNREACHABLE")
        self.assertIn("network down", result["results"][0]["reviews"][0])

    def test_price_mismatch_is_a_review_item(self):
        result = mod.verify([product(price=900)], lambda _pid: {"published": False, "deleted": False, "price": 1000})
        reviews = result["results"][0]["reviews"]
        self.assertTrue(any("price mismatch" in item for item in reviews))

    def test_state_filter_selects_only_matching(self):
        products = [product("A", state="UPLOAD_COMPLETED"), product("B", state="PUBLIC_LISTING_VERIFIED")]
        result = mod.verify(products, lambda _pid: {"published": False, "deleted": False, "price": 900}, state="UPLOAD_COMPLETED")
        self.assertEqual([r["internal_id"] for r in result["results"]], ["A"])

    def test_ids_filter_overrides_state(self):
        products = [product("A", state="PUBLIC_LISTING_VERIFIED"), product("B", state="UPLOAD_COMPLETED")]
        result = mod.verify(products, lambda _pid: {"published": False, "deleted": False, "price": 900}, state="UPLOAD_COMPLETED", ids=["A"])
        self.assertEqual([r["internal_id"] for r in result["results"]], ["A"])

    def test_missing_published_field_is_unknown(self):
        result = mod.verify([product()], lambda _pid: {"deleted": False, "price": 900})
        self.assertEqual(result["results"][0]["state"], "UNKNOWN")

    def test_summary_counts_each_state(self):
        products = [product("A"), product("B"), product("C", gumroad=None)]
        result = mod.verify(products, lambda _pid: {"published": False, "deleted": False, "price": 900})
        self.assertEqual(result["checked"], 3)
        self.assertEqual(result["summary"]["CONFIRMED_UNPUBLISHED"], 2)
        self.assertEqual(result["summary"]["NO_GUMROAD_ID"], 1)


if __name__ == "__main__":
    unittest.main()
