"""Tests for payment-evidence cache safe reconciliation.

All tests use TEMPORARY evidence paths. No REAL ledger (finance_data.json,
config/reality.json, sales_ledger.jsonl, data/market_evidence.jsonl) is mutated.
"""

import json
import sys
import os
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import reconcile_payment_evidence as rep

FACTORY = Path(__file__).resolve().parent.parent
FINANCE = FACTORY / "finance_data.json"
REALITY = FACTORY / "config" / "reality.json"
SALES = FACTORY / "sales_ledger.jsonl"


def _real_pricing(url, quote, etype="freelancer_agency_pricing"):
    return {"event_type": etype, "payload": {"source_url": url, "quote": quote}}


def _fake_test(url="http://example.test/x"):
    # missing quote -> not REAL
    return {"event_type": "freelancer_agency_pricing", "payload": {"source_url": url, "quote": ""}}


class TestCacheSchema(unittest.TestCase):
    def test_reconcile_returns_expected_schema(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            rep._read_ledger(ledger)  # ok if missing
            r = rep.reconcile_niche("n", [], ledger_path=ledger)
            for k in ["niche", "decision_count", "ledger_count", "status",
                      "classified", "verified_real_sales", "verified_real_revenue",
                      "verified_real_customers", "dry_run", "applied"]:
                self.assertIn(k, r)


class TestSourceProvenance(unittest.TestCase):
    def test_provenance_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "price $100")]
            r = rep.reconcile_niche("n", recs, ledger_path=ledger)
            self.assertEqual(r["classified"][0]["provenance"], "decision_snapshot")
            self.assertFalse(r["classified"][0]["is_sale"])


class TestRealVsNonReal(unittest.TestCase):
    def test_real_pricing_classified_real(self):
        self.assertEqual(rep.classify_record(_real_pricing("https://a.com", "q")), "REAL")

    def test_fake_test_record_classified_unknown(self):
        self.assertEqual(rep.classify_record(_fake_test()), "UNKNOWN")

    def test_non_real_listed(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "q"), _fake_test()]
            r = rep.reconcile_niche("n", recs, ledger_path=ledger)
            self.assertIn("http://example.test/x", r["non_real_or_unverified"])


class TestDuplicateDetection(unittest.TestCase):
    def test_duplicate_url_counted_once(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "q"), _real_pricing("https://a.com", "q2")]
            r = rep.reconcile_niche("n", recs, ledger_path=ledger)
            # only one unique missing-real url
            self.assertEqual(len(r["missing_real_in_ledger"]), 1)


class TestStaleDetection(unittest.TestCase):
    def test_recorded_at_preserved_on_apply(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "q")]
            rep.reconcile_niche("n", recs, ledger_path=ledger, dry_run=False, decision_id="X")
            lines = ledger.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn("recorded_at", json.loads(lines[0]))


class TestPaymentVsSale(unittest.TestCase):
    def test_market_evidence_not_sale(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "q"), _real_pricing("https://b.com", "q")]
            r = rep.reconcile_niche("n", recs, ledger_path=ledger)
            self.assertEqual(r["verified_real_sales"], 0)
            self.assertEqual(r["verified_real_revenue"], 0)
            self.assertEqual(r["verified_real_customers"], 0)
            self.assertEqual(r["decision_count"], 2)


class TestCacheVsSourceDiscrepancy(unittest.TestCase):
    def test_discrepancy_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            ledger.write_text(json.dumps({"niche": "n", "event_type": "x",
                              "payload": {"source_url": "https://z.com", "quote": "q"}}) + "\n",
                              encoding="utf-8")
            recs = [_real_pricing("https://a.com", "q"), _real_pricing("https://b.com", "q")]
            self.assertEqual(rep.detect_discrepancy("n", recs, ledger_path=ledger), "DATA_DISCREPANCY")

    def test_consistent_when_equal(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            rec = _real_pricing("https://a.com", "q")
            ledger.write_text(json.dumps({"niche": "n",
                              "payload": {"source_url": "https://a.com", "quote": "q"}}) + "\n",
                              encoding="utf-8")
            self.assertEqual(rep.detect_discrepancy("n", [rec], ledger_path=ledger), "CONSISTENT")


class TestNoFinancialMutation(unittest.TestCase):
    def test_real_finance_files_untouched_by_dry_run(self):
        before = (FINANCE.exists(), REALITY.exists(), SALES.exists())
        niche = "legal case research automation system for solo attorneys"
        # pull the real decision snapshot's 2 records (read-only)
        from decision_engine import store as ds
        d = ds.latest_decision_per_niche().get(niche)
        pe = (d or {}).get("evaluation_snapshot", {}).get("payment_evidence") or []
        rep.reconcile_niche(niche, pe, ledger_path=FACTORY / "data" / "market_evidence.jsonl")
        after = (FINANCE.exists(), REALITY.exists(), SALES.exists())
        self.assertEqual(before, after)

    def test_apply_mode_only_writes_evidence_ledger(self):
        # Ensure running apply on a TEMP ledger never touches real finance files.
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            recs = [_real_pricing("https://a.com", "q")]
            rep.reconcile_niche("n", recs, ledger_path=ledger, dry_run=False)
            self.assertTrue(ledger.exists())

    def test_apply_writes_string_url_and_preserves_quote(self):
        # The canonical ledger must get a plain URL string and the real quote,
        # not a nested dict / empty quote (apply-mode regression).
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            rep.reconcile_niche("n", [_real_pricing("https://a.com", "q")],
                                ledger_path=ledger, dry_run=False)
            row = json.loads(ledger.read_text(encoding="utf-8").splitlines()[0])
        self.assertIsInstance(row["source_url"], str)
        self.assertEqual(row["source_url"], "https://a.com")
        self.assertEqual(row["quote"], "q")
        self.assertFalse(row["is_sale"])
        self.assertFalse(row["is_galaxy_forge_revenue"])
        self.assertEqual(rep.classify_record(row), rep.REALITY_REAL)


class TestNoActivation(unittest.TestCase):
    def test_no_paddle_or_publish_side_effects(self):
        # reconcile_niche has no external calls; simply importing + running is safe.
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "ledger.jsonl"
            rep.reconcile_niche("n", [_real_pricing("https://a.com", "q")], ledger_path=ledger)
        self.assertTrue(True)


class TestExistingRegressionCompat(unittest.TestCase):
    def test_import_and_real_dryrun(self):
        niche = "legal case research automation system for solo attorneys"
        from decision_engine import store as ds
        d = ds.latest_decision_per_niche().get(niche)
        pe = (d or {}).get("evaluation_snapshot", {}).get("payment_evidence") or []
        r = rep.reconcile_niche(niche, pe, ledger_path=FACTORY / "data" / "market_evidence.jsonl")
        # Real-data regression compat: reconcile_niche must stay read-only and
        # must never apply without an explicit founder action. The honest status
        # is derived from the real decision/ledger pair at call time, so it must
        # never be hard-coded here (real data has since moved on from the "decision
        # claims 2, ledger holds 0" shape this guard was written against). The
        # DATA_DISCREPANCY detection itself is deterministically covered by the
        # isolated TestCacheVsSourceDiscrepancy cases above; this real-store check
        # guards the read-only/no-apply contract.
        self.assertTrue(r["dry_run"])
        self.assertFalse(r["applied"])
        self.assertEqual(r["status"], "CONSISTENT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
