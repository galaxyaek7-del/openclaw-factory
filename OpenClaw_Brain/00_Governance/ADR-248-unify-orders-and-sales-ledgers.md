# ADR-248 — One Verified-Revenue Truth Across Two Observed Ledgers (Proposal)

**Date:** 2026-12-10
**Status:** PROPOSED — not adopted. No code, publish, spend, or ledger change is
authorised by this document. It needs the founder's explicit signature before any
implementing change.

---

## Context (the real, verified finding)

The factory records observed revenue in **two separate files** with **two separate
writers**, and the two "read" surfaces consume different ones:

- `data/orders.jsonl` — written *only* by `customer_pipeline.py:463-489`
  (`revenue_os.record_order`, `verification=OBSERVED`, `reconciliation_status=UNRECONCILED`).
  Consumed by `revenue_os.revenue_read_model` (`revenue_os.py:923`).
- `data/sales_ledger.jsonl` — written by the channel poller
  (`scripts/poll_sales.py:164 → channels/ledger.py::record_sale`), which does **not**
  write orders. Consumed by `financial_connectivity.sales_summary`.

Consequence today: `revenue_read_model` cannot see channel-arm sales that live only
in `sales_ledger.jsonl`, while `financial_connectivity` cannot see customer-site
orders in `orders.jsonl`. Both currently report 0 because there are no real sales,
so nothing is mis-stated *today* — but the two definitions will diverge the moment
a real sale arrives, which is exactly when the first paying customer is at stake.

A naive "unify to the model" (swap `financial_connectivity` to read
`revenue_read_model`) would **hide** channel revenue. A naive "sum both ledgers"
would **double-count** a Paddle purchase that appears both as a `customer_pipeline`
order and as a polled `sales_ledger` sale. Neither is acceptable under Truth First.

## Decision (proposed, not executed)

Make `revenue_os.revenue_read_model` the single verified-revenue truth by having it
ingest **both** ledgers as *observed* rows, then verify only what an independent
reconciliation proves:

1. **Observed ingestion (union).** Read `orders.jsonl` rows and real `sales_ledger`
   `sale` events as observed records. Exclude `test/sandbox/simulation/mock`,
   `synthetic`, and `dry_run` (already the rule for `sales_summary` via
   `_is_test_event`, extended in cycle 32 to honour `synthetic`/`dry_run`).
2. **Dedup by a canonical key** — never by amount or product. Orders key on
   `(source_system, source_record_id)`; channel sales key on `(platform, external_id)`.
   A row present in both is counted once.
3. **Verification stays reconciliation-only.** A dollar is verified only when
   `commercial_reconciliation.matched_record_keys()` reports a MATCHED verdict for
   the **exact** `(source_system, record_id)` key (cycle 32 already keys promotion by
   the tuple, so one platform's match cannot verify another platform's colliding id).
4. **Report, never silently add.** Expose `observed_*` totals and `verified_*`
   totals separately; the headline "verified" figure equals the reconciliation-backed
   net (orders + commissions + confirmed payouts − verified refunds − approved costs).
5. `financial_connectivity` delegates its headline `verified_revenue` to this model;
   `sales_summary` stays as the observed gross/commission diagnostic with its
   explicit definition and the two-source disclosure added in cycle 30.

## The blocking open question (why this is only a proposal)

Step 2 is only safe **if the exact correlation between the two ledgers is proven.**
For Paddle specifically, a single purchase may be emitted by `customer_pipeline`
(order) *and* polled by `scripts/poll_sales.py` (sale). Merging them requires a
verified join key (e.g. the Paddle transaction id `source_record_id` equals the
polled sale `external_id`) that has been demonstrated on real data — not assumed.
Until that join is proven, the safe state is: keep both ledgers separate, show both,
**never sum them** — which is what the current code does after cycles 30–32.

## What this ADR does NOT do

- Does not change any current number, ledger row, or report.
- Does not authorise publish, spend, outreach, account creation, or a test/synthetic
  row promotion.
- Does not relax `profit_oracle`, Quality Gate, `channels/write_gate.py`, or any
  standing founder gate.

## Test plan (for the implementing change, if adopted)

- Repro: a channel sale in `sales_ledger` reconciled MATCHED → verified includes it.
- Repro: the same Paddle purchase in `orders.jsonl` and `sales_ledger` → counted once.
- Exclusion: `test`/`synthetic`/`dry_run` sale and settlement never verify.
- Superseded: MATCHED then DISPUTED → 0 (already locked, cycle 23).
- Cross-platform id collision: gumroad `"a"` match never verifies paddle `"a"`
  (already locked, cycle 32).
- Parity: `treasury_status == revenue_read_model == financial_connectivity.verified`
  once the model ingests both ledgers (cycle 27 locked treasury parity for orders).

## Cross-reference

- `revenue_os.revenue_read_model` (`revenue_os.py:905`), `treasury_status`.
- `commercial_reconciliation.matched_record_keys` (`commercial_reconciliation.py:425`).
- `financial_connectivity.sales_summary` / `settlement_summary` (cycles 30–31).
- `customer_pipeline.py:460-489`, `scripts/poll_sales.py:159-174`,
  `channels/ledger.py::record_sale`.
