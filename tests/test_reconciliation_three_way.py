"""GF-ROS Milestone 4: three-way reconciliation (internal / platform / commission)
and parity between the read model and the legacy treasury kernel.

The matcher is pure: the platform export is injected, never fetched. Persisted
verdicts are append-only and idempotent. An OBSERVED order that reconciles is
reported separately and is never silently promoted to verified revenue.
"""
import json
import os
import tempfile
import unittest

import commercial_reconciliation as cr
import commission_ledger as cl
import revenue_os as r


def _order(rid, amount, system="gumroad", net=None, verification="OBSERVED"):
    return {
        "source_system": system,
        "source_record_id": rid,
        "gross_amount_usd": amount,
        "net_amount_usd": amount if net is None else net,
        "verification": verification,
        "reconciliation_status": "UNRECONCILED",
    }


def _platform(rid, amount, system="gumroad"):
    return {"source_system": system, "source_record_id": rid,
            "gross_amount_usd": amount, "net_amount_usd": amount}


class TestThreeWayMatching(unittest.TestCase):
    def test_match(self):
        res = cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)])
        self.assertEqual(res[0]["status"], "MATCHED")
        self.assertEqual(res[0]["difference_usd"], 0.0)

    def test_disputed_amount(self):
        res = cr.match_transactions([_order("a", 29.0)], [_platform("a", 25.0)])
        self.assertEqual(res[0]["status"], "DISPUTED")
        self.assertEqual(res[0]["difference_usd"], -4.0)

    def test_tolerance(self):
        res = cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.01)])
        self.assertEqual(res[0]["status"], "MATCHED")

    def test_missing_external(self):
        res = cr.match_transactions([_order("a", 29.0)], [])
        self.assertEqual(res[0]["status"], "MISSING_EXTERNAL")
        self.assertIsNone(res[0]["external_amount_usd"])

    def test_missing_internal(self):
        res = cr.match_transactions([], [_platform("x", 12.0)])
        self.assertEqual(res[0]["status"], "MISSING_INTERNAL")
        self.assertIsNone(res[0]["internal_amount_usd"])

    def test_commission_linked_to_order(self):
        res = cr.match_transactions(
            [_order("a", 29.0)], [_platform("a", 29.0)],
            commissions=[{"commission_id": "c1", "external_transaction_id": "a"}])
        self.assertEqual(res[0]["commission_ids"], ["c1"])

    def test_commission_without_order_is_missing_internal(self):
        res = cr.match_transactions([], [], commissions=[
            {"commission_id": "c9", "external_transaction_id": "ghost"}])
        self.assertEqual(res, [])

    def test_summary(self):
        res = cr.match_transactions(
            [_order("a", 10.0), _order("b", 20.0)],
            [_platform("a", 10.0), _platform("b", 15.0), _platform("c", 5.0)])
        s = cr.summarize_matches(res)
        self.assertEqual(s["MATCHED"], 1)
        self.assertEqual(s["DISPUTED"], 1)
        self.assertEqual(s["MISSING_INTERNAL"], 1)
        self.assertEqual(s["disputed_amount_usd"], 5.0)
        self.assertEqual(s["total"], 3)

    def test_no_inputs_is_empty_not_error(self):
        self.assertEqual(cr.match_transactions([], []), [])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _rows(self):
        with open(self.path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_idempotent_when_verdict_unchanged(self):
        res = cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)])
        first = cr.record_reconciliation_results(res, ledger_path=self.path)
        second = cr.record_reconciliation_results(res, ledger_path=self.path)
        self.assertEqual(first["written"], 1)
        self.assertEqual(second["written"], 0)
        self.assertEqual(len(self._rows()), 1)

    def test_changed_verdict_appends(self):
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)]),
            ledger_path=self.path)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 29.0)], [_platform("a", 20.0)]),
            ledger_path=self.path)
        rows = self._rows()
        self.assertEqual([r["status"] for r in rows], ["MATCHED", "DISPUTED"])

    def test_matched_record_ids_reflects_latest_verdict(self):
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)]),
            ledger_path=self.path)
        self.assertEqual(cr.matched_record_ids(self.path), {"a"})
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 29.0)], [_platform("a", 20.0)]),
            ledger_path=self.path)
        self.assertEqual(cr.matched_record_ids(self.path), set())

    def test_persist_writes_nothing_else(self):
        res = cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)])
        before = os.path.getsize(self.path)
        cr.record_reconciliation_results(res, ledger_path=self.path)
        self.assertEqual(len(self._rows()), 1)
        self.assertGreater(os.path.getsize(self.path), before)


class TestReadModelReconciliation(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.orders = os.path.join(self.dir, "orders.jsonl")
        self.payouts = os.path.join(self.dir, "payouts.jsonl")
        self.costs = os.path.join(self.dir, "costs.jsonl")
        self.recon = os.path.join(self.dir, "recon.jsonl")
        self.commissions = os.path.join(self.dir, "commission.jsonl")

    def _model(self):
        return r.revenue_read_model(self.orders, self.payouts, self.costs,
                                    self.recon, commission_ledger_path=self.commissions)

    def test_observed_and_matched_is_separate_from_verified(self):
        r.record_order("gumroad", "a", 29.0, verification="OBSERVED", ledger_path=self.orders)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 29.0)], [_platform("a", 29.0)]),
            ledger_path=self.recon)
        m = self._model()
        self.assertEqual(m["verified_revenue_usd"], 0.0)
        self.assertEqual(m["reconciled_observed_usd"], 29.0)

    def test_real_commission_is_verified_revenue(self):
        cl.record_commission("partner1", "opp1", "CONFIRMED", 100.0, "REAL",
                             external_transaction_id="txn-1", evidence="real payout",
                             ledger_path=self.commissions)
        m = self._model()
        self.assertEqual(m["components"]["verified_commission_usd"], 100.0)
        self.assertEqual(m["verified_revenue_usd"], 100.0)

    def test_test_environment_commission_never_counts(self):
        cl.record_commission("partner1", "opp1", "PAID", 500.0, "TEST",
                             external_transaction_id="txn-test", evidence="test",
                             ledger_path=self.commissions)
        m = self._model()
        self.assertEqual(m["verified_revenue_usd"], 0.0)
        self.assertEqual(m["excluded_synthetic_or_test"]["commission_test_records"], 1)

    def test_parity_with_legacy_treasury_kernel(self):
        cl.record_commission("partner1", "opp1", "PAID", 75.0, "REAL",
                             external_transaction_id="txn-2", evidence="real payout",
                             ledger_path=self.commissions)
        model = self._model()
        treasury = r.treasury_status(commission_ledger_path=self.commissions)
        self.assertEqual(model["verified_revenue_usd"], treasury["verified_revenue_usd"])

    def test_parity_holds_at_zero(self):
        model = self._model()
        treasury = r.treasury_status(commission_ledger_path=self.commissions)
        self.assertEqual(model["verified_revenue_usd"], treasury["verified_revenue_usd"])
        self.assertEqual(model["verified_revenue_usd"], 0.0)

    def test_superseded_matched_verdict_does_not_count_as_verified(self):
        # An order matched once, then a later DISPUTED verdict supersedes it.
        # Only the latest verdict may count; a stale MATCHED line must not keep
        # the sale in verified revenue.
        r.record_order("gumroad", "a", 100.0, verification="VERIFIED",
                       reconciliation_status="UNRECONCILED", ledger_path=self.orders)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 100.0)], [_platform("a", 100.0)]),
            ledger_path=self.recon)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 100.0)], [_platform("a", 105.0)]),
            ledger_path=self.recon)
        m = self._model()
        self.assertEqual(m["verified_revenue_usd"], 0.0)
        self.assertEqual(m["components"]["verified_order_net_usd"], 0.0)

    def test_treasury_status_matches_model_for_order_revenue(self):
        # treasury_status() is consumed live (Mission Control, first_dollar) and
        # used to count only commissions, silently dropping verified order
        # revenue. It must now agree with the canonical read model.
        r.record_order("gumroad", "a", 100.0, verification="VERIFIED",
                       reconciliation_status="MATCHED", ledger_path=self.orders)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 100.0)], [_platform("a", 100.0)]),
            ledger_path=self.recon)
        model = self._model()
        treasury = r.treasury_status(commission_ledger_path=self.commissions,
                                     orders_path=self.orders, payouts_path=self.payouts,
                                     costs_path=self.costs, reconciliation_path=self.recon)
        self.assertEqual(model["verified_revenue_usd"], 100.0)
        self.assertEqual(treasury["verified_revenue_usd"], 100.0)

    def test_treasury_status_parity_when_verdict_superseded(self):
        r.record_order("gumroad", "a", 100.0, verification="VERIFIED",
                       reconciliation_status="UNRECONCILED", ledger_path=self.orders)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 100.0)], [_platform("a", 100.0)]),
            ledger_path=self.recon)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 100.0)], [_platform("a", 105.0)]),
            ledger_path=self.recon)
        model = self._model()
        treasury = r.treasury_status(commission_ledger_path=self.commissions,
                                     orders_path=self.orders, payouts_path=self.payouts,
                                     costs_path=self.costs, reconciliation_path=self.recon)
        self.assertEqual(model["verified_revenue_usd"], 0.0)
        self.assertEqual(treasury["verified_revenue_usd"], 0.0)

    def test_match_in_one_platform_cannot_verify_another_platforms_order(self):
        # The reconciliation ledger is shared across platforms. A MATCHED verdict
        # for (gumroad, "a") must not promote a (paddle, "a") order that merely
        # shares the record id and was never reconciled.
        r.record_order("paddle", "a", 100.0, verification="VERIFIED",
                       reconciliation_status="UNRECONCILED", ledger_path=self.orders)
        r.record_order("gumroad", "a", 50.0, verification="VERIFIED",
                       reconciliation_status="UNRECONCILED", ledger_path=self.orders)
        cr.record_reconciliation_results(
            cr.match_transactions([_order("a", 50.0, system="gumroad")],
                                  [_platform("a", 50.0, system="gumroad")]),
            ledger_path=self.recon)
        self.assertIn(("gumroad", "a"), cr.matched_record_keys(self.recon))
        self.assertNotIn(("paddle", "a"), cr.matched_record_keys(self.recon))
        model = self._model()
        self.assertEqual(model["components"]["verified_order_net_usd"], 50.0)
        self.assertEqual(model["verified_revenue_usd"], 50.0)

    def test_test_environment_order_is_never_verified(self):
        # A row tagged environment=TEST (uppercase), written outside record_order,
        # must not be summed even if it looks VERIFIED and MATCHED.
        with open(self.orders, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "source_system": "gumroad", "source_record_id": "t",
                "gross_amount_usd": 999.0, "net_amount_usd": 999.0,
                "verification": "VERIFIED", "reconciliation_status": "MATCHED",
                "environment": "TEST",
            }) + "\n")
        model = self._model()
        self.assertEqual(model["components"]["verified_order_net_usd"], 0.0)
        self.assertEqual(model["verified_revenue_usd"], 0.0)
        self.assertEqual(model["excluded_synthetic_or_test"]["orders"], 1)


if __name__ == "__main__":
    unittest.main()
