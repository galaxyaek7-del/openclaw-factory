"""Tests for scripts/catalog_integrity.py.

    python -X utf8 -m pytest tests/test_catalog_integrity.py -q

Every test builds a temporary root so no test reads or writes real factory
data. The last test is the only one that runs against the repository itself
and it asserts only that the report is internally consistent -- not that the
real data is clean.
"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import scripts.catalog_integrity as ci


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _product(**overrides):
    product = {
        "id": "P-1",
        "name": "Test Product",
        "status": "KEEP",
        "price_usd": 19.0,
        "sales": 0,
        "revenue_usd": 0,
        "gumroad_slug": "abcde",
        "gumroad_url": "https://example.gumroad.com/l/abcde",
    }
    product.update(overrides)
    return product


class Fixture:
    def __init__(self, tmp):
        self.root = Path(tmp)
        self.now = datetime(2026, 10, 21, tzinfo=timezone.utc)
        self.catalog = {"generated_at": "2026-10-20T00:00:00Z",
                        "verified_revenue_usd": 0, "products": [_product()]}
        self.recon = {"products": [{
            "id": "x", "slug": "abcde", "url": "u", "name": "Test Product",
            "price_usd": 19.0, "published": True, "sales": 0,
            "local_file": "books/test.pdf",
        }]}
        self.registry = {"products": [{"id": "B12-001", "state": "READY_FOR_REVIEW",
                                       "price_usd": 10.0, "files": ["a.pdf"]}]}
        self.prep = {"items": [{"id": "B12-001", "status": "READY_FOR_REVIEW",
                                "proposed_price_usd": 10.0, "files": ["a.pdf"]}]}

    def write(self):
        _write(self.root / "data" / "catalog.json", self.catalog)
        _write(self.root / "data" / "cycle88_catalog_reconciliation.json", self.recon)
        _write(self.root / "data" / "product_batch_12.json", self.registry)
        _write(self.root / "data" / "product_batch_12_gumroad_prep.json", self.prep)
        (self.root / "books").mkdir(parents=True, exist_ok=True)
        (self.root / "books" / "test.pdf").write_bytes(b"pdf")
        (self.root / "books" / "batch12").mkdir(parents=True, exist_ok=True)
        (self.root / "books" / "batch12" / "a.pdf").write_bytes(b"pdf")
        return self

    def report(self):
        return ci.build_report(self.root, now=self.now)

    def codes(self):
        return [f["code"] for f in self.report()["findings"]]


class TestCatalogChecks(unittest.TestCase):
    def test_clean_fixture_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Fixture(tmp).write().report()
            self.assertEqual(report["status"], "PASS", report["findings"])
            self.assertEqual(report["counts"][ci.ERROR], 0)

    def test_duplicate_slug_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"].append(_product(id="P-2"))
            fixture.write()
            self.assertIn("CATALOG_DUPLICATE_SLUG", fixture.codes())

    def test_duplicate_id_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"].append(
                _product(id="P-1", name="Other", gumroad_slug="zzzzz"))
            fixture.write()
            self.assertIn("CATALOG_DUPLICATE_ID", fixture.codes())

    def test_url_slug_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"][0]["gumroad_url"] = "https://x/l/wrong"
            fixture.write()
            self.assertIn("CATALOG_URL_SLUG_MISMATCH", fixture.codes())

    def test_zero_price_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"][0]["price_usd"] = 0
            fixture.write()
            self.assertIn("CATALOG_PRICE_INVALID", fixture.codes())

    def test_deliberately_withdrawn_zero_price_is_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"][0].update({
                "price_usd": 0,
                "published": True,
                "commercial_state": "WITHDRAWN_NOT_FOR_SALE",
                "manual_listing_flags": ["WITHDRAWN_NOT_FOR_SALE"],
            })
            fixture.write()
            report = fixture.report()
            codes = [f["code"] for f in report["findings"]]
            self.assertIn("CATALOG_WITHDRAWN_LISTING_PUBLISHED", codes)
            self.assertNotIn("CATALOG_PRICE_INVALID", codes)
            self.assertEqual(report["status"], "PASS")

    def test_withdrawn_unpublished_zero_price_is_not_price_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"][0].update({
                "price_usd": 0,
                "published": False,
                "commercial_state": "WITHDRAWN_NOT_FOR_SALE",
                "manual_listing_flags": ["WITHDRAWN_NOT_FOR_SALE"],
            })
            fixture.write()
            report = fixture.report()
            codes = [f["code"] for f in report["findings"]]
            self.assertNotIn("CATALOG_PRICE_INVALID", codes)
            self.assertNotIn("CATALOG_WITHDRAWN_LISTING_PUBLISHED", codes)
            self.assertEqual(report["status"], "PASS")

    def test_duplicate_name_is_warning_not_identity_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"].append(
                _product(id="P-2", gumroad_slug="zzzzz",
                         gumroad_url="https://example.gumroad.com/l/zzzzz"))
            fixture.write()
            report = fixture.report()
            duplicate = [f for f in report["findings"]
                         if f["code"] == "CATALOG_DUPLICATE_NAME"]
            self.assertEqual(len(duplicate), 1)
            self.assertEqual(duplicate[0]["severity"], ci.WARNING)
            self.assertEqual(report["status"], "PASS")

    def test_sales_without_revenue_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["products"][0]["sales"] = 2
            fixture.write()
            self.assertIn("SALES_WITHOUT_REVENUE", fixture.codes())

    def test_header_total_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["verified_revenue_usd"] = 50
            fixture.write()
            self.assertIn("CATALOG_TOTAL_MISMATCH", fixture.codes())

    def test_stale_snapshot_is_warning_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.catalog["generated_at"] = (
                fixture.now - timedelta(days=40)).isoformat()
            fixture.write()
            report = fixture.report()
            codes = [f["code"] for f in report["findings"]]
            self.assertIn("CATALOG_SNAPSHOT_STALE", codes)
            self.assertEqual(report["status"], "PASS")


class TestReconciliationChecks(unittest.TestCase):
    def test_untracked_published_is_warning_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.recon["products"].append({
                "id": "y", "slug": "qqqqq", "name": "Other", "published": True,
                "price_usd": 5.0, "sales": 0,
            })
            fixture.write()
            report = fixture.report()
            finding = [f for f in report["findings"]
                       if f["code"] == "UNTRACKED_PUBLISHED_PRODUCTS"]
            self.assertEqual(len(finding), 1)
            self.assertEqual(finding[0]["severity"], ci.WARNING)
            self.assertEqual(report["status"], "PASS")

    def test_unpublished_untracked_is_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.recon["products"].append({
                "id": "z", "slug": "ddddd", "name": "Draft", "published": False,
            })
            fixture.write()
            self.assertNotIn("UNTRACKED_PUBLISHED_PRODUCTS", fixture.codes())

    def test_missing_local_artifact_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.recon["products"][0]["local_file"] = "books/gone.pdf"
            fixture.write()
            self.assertIn("LOCAL_ARTIFACT_MISSING", fixture.codes())

    def test_price_drift_is_warning_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.recon["products"][0]["price_usd"] = 21.0
            fixture.write()
            report = fixture.report()
            drift = [f for f in report["findings"] if f["code"] == "PRICE_DRIFT"]
            self.assertEqual(drift[0]["severity"], ci.WARNING)
            self.assertEqual(report["status"], "PASS")

    def test_name_drift_is_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.recon["products"][0]["name"] = "Test Product (Long Title)"
            fixture.write()
            drift = [f for f in fixture.report()["findings"] if f["code"] == "NAME_DRIFT"]
            self.assertEqual(drift[0]["severity"], ci.NOTE)


class TestBatch12Checks(unittest.TestCase):
    def test_published_prep_but_registry_unpublished_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.prep["items"][0]["status"] = "PUBLISHED_AND_VERIFIED 2026-10-19"
            fixture.write()
            self.assertIn("B12_REGISTRY_LAGS_PUBLICATION", fixture.codes())

    def test_equivalent_state_pair_is_not_a_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.registry["products"][0]["state"] = "READY_FOR_AUTHORIZATION"
            fixture.prep["items"][0]["status"] = (
                "LOCAL_READY__AWAITS_FOUNDER_LISTING_AUTHORIZATION")
            fixture.write()
            codes = fixture.codes()
            self.assertNotIn("B12_STATE_CONFLICT", codes)
            self.assertNotIn("B12_REGISTRY_LAGS_PUBLICATION", codes)

    def test_published_and_verified_registry_state_is_not_a_lag(self):
        for registry_state in ("PUBLISHED_AND_VERIFIED", "PUBLISHED"):
            with self.subTest(registry_state=registry_state):
                with tempfile.TemporaryDirectory() as tmp:
                    fixture = Fixture(tmp).write()
                    fixture.registry["products"][0]["state"] = registry_state
                    fixture.prep["items"][0]["status"] = "PUBLISHED_AND_VERIFIED 2026-10-19"
                    fixture.write()
                    codes = fixture.codes()
                    self.assertNotIn("B12_REGISTRY_LAGS_PUBLICATION", codes)
                    self.assertNotIn("B12_STATE_CONFLICT", codes)

    def test_price_conflict_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.prep["items"][0]["proposed_price_usd"] = 12.0
            fixture.write()
            self.assertIn("B12_PRICE_CONFLICT", fixture.codes())

    def test_missing_batch12_artifact_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(tmp).write()
            fixture.registry["products"][0]["files"] = ["missing.xlsx"]
            fixture.prep["items"][0]["files"] = ["missing.xlsx"]
            fixture.write()
            self.assertIn("B12_ARTIFACT_MISSING", fixture.codes())


class TestUnreadableSources(unittest.TestCase):
    def test_missing_files_are_errors_not_crashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = ci.build_report(Path(tmp), now=datetime.now(timezone.utc))
            self.assertEqual(report["status"], "ERROR")
            self.assertGreaterEqual(report["counts"][ci.ERROR], 4)

    def test_main_exit_code_follows_errors(self):
        from unittest import mock
        error = {"status": "ERROR", "counts": {ci.ERROR: 1, ci.WARNING: 0, ci.NOTE: 0},
                 "findings": [{"severity": ci.ERROR, "code": "X", "subject": "s",
                               "detail": "d"}]}
        clean = {"status": "PASS", "counts": {ci.ERROR: 0, ci.WARNING: 0, ci.NOTE: 0},
                 "findings": []}
        with mock.patch.object(ci, "build_report", return_value=error):
            self.assertEqual(ci.main([]), 1)
        with mock.patch.object(ci, "build_report", return_value=clean):
            self.assertEqual(ci.main([]), 0)


if __name__ == "__main__":
    unittest.main()
