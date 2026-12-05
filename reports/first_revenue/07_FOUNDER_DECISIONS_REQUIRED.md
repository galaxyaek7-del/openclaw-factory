# Founder Decisions Required

Only real approve/refuse gates are listed. Everything an engineer could resolve in this session was resolved and removed (prompt-pack automated tests, TOC fix, Paddle deferral, worktree review procedure).

Each row: **Question** · **Recommendation** · **Risk if approved** · **Cost**.

| ID | Question (approve or refuse) | Recommendation | Risk | Cost |
|---|---|---|---|---|
| D1 | Approve **one** no-spend organic Pinterest pin for `B14-001` on the `Small Business Finance Tools` board? | **Approve one pin, not a batch.** It is the shortest controlled demand test with an already-prepared asset. A fresh one-pin GO batch is prepared locally at `data/pinterest_submission_batch_2026-12-05_d1.json` (untracked); rebuild it with `python scripts/build_pinterest_batch.py --offers B14-001 --start <today> --limit 1`, then `python scripts/pinterest_next_call.py --next` prints the exact submission call. | Board permission via Metricool is currently blocked; a pin may fail to submit. | $0 |
| D2 | Approve completing the **Gumroad payout profile** (identity + BADR bank details, DZD) now, without changing products or prices? | **Approve.** Platform docs support Algeria/DZD; the specific account is unverified and no payout has landed. | None material; it is account verification only. | $0 |
| D3 | Keep `FACTORY_LIVE_PUBLISH=false` until the first verified sale (the live loop was restarted with it forced false), or restore `true`? | **Keep false.** The distribution path would otherwise run live, and no verified sale exists. | Restoring `true` could publish without a founder-approved per-item gate. | $0 |
| D4 | Approve shipping the Arabic prompt packs to a paid listing **without** the human quality rating (18/20 and 23/25 GOOD minimum)? | **Refuse.** Automated tests pass, but no human rating exists; listing a pack that fails the rubric risks refunds and reputation. | Delaying listing; no revenue from these packs yet. | $0 |
| D5 | Authorize recording the **first real sale** into `data/verified_transactions.jsonl` (this also updates `finance_data.json` and `config/reality.json`) once a real sale is observed? | **Approve only after the sale is observed.** Preview it read-only with `python scripts/pending_verified_sales.py`, then record with `commercial_governance.record_transaction(...)` using the platform's own sale id and amount. | Recording is a real financial write; a wrong id/amount would corrupt the verified ledger. | $0 |
| D6 | Publish the **21 Gumroad drafts** currently at `UPLOAD_COMPLETED` (or delete the test/withdrawn ones) so they can be distributed? | **Refuse for now.** Gumroad's own API confirms all 21 are `published:false`; 116 listings are already public with 0 sales, so more supply is not the bottleneck. Delete only the `DO NOT BUY` test item and the `[Unavailable]` item when convenient. | Publishing is a live action; the set includes a test product and an unavailable item. | $0 |

## Minimum decision set for progress

If only one decision is made, choose **D2** (payment path must be real before any traffic is driven). If two, choose **D2 + D1** (verify money can land, then run the cheapest demand test). Without D2, a sale may be collectible in principle but unverified in practice; without D1, the factory stays in the same zero-demand state.

D5 is not actionable until a real sale exists. When it does, `scripts/pending_verified_sales.py` (read-only) shows the exact unverified sale and the exact `record_transaction(...)` call to authorize; the script itself never records revenue.

D6 is a supply question, not a demand one: `scripts/verify_registry_publication.py` (read-only, `GET /v2/products/:id`) confirmed the 21 are drafts, not stale state. No registry state was changed.
