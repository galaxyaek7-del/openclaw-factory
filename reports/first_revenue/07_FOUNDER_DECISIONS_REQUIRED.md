# Founder Decisions Required

Only real approve/refuse gates are listed. Everything an engineer could resolve in this session was resolved and removed (prompt-pack automated tests, TOC fix, Paddle deferral, worktree review procedure).

Each row: **Question** · **Recommendation** · **Risk if approved** · **Cost**.

| ID | Question (approve or refuse) | Recommendation | Risk | Cost |
|---|---|---|---|---|
| D1 | Approve **one** no-spend organic Pinterest pin for `B14-001` on the `Small Business Finance Tools` board? | **Approve one pin, not a batch.** It is the shortest controlled demand test with an already-prepared asset. | Board permission via Metricool is currently blocked; a pin may fail to submit. | $0 |
| D2 | Approve completing the **Gumroad payout profile** (identity + BADR bank details, DZD) now, without changing products or prices? | **Approve.** Platform docs support Algeria/DZD; the specific account is unverified and no payout has landed. | None material; it is account verification only. | $0 |
| D3 | Keep `FACTORY_LIVE_PUBLISH=false` until the first verified sale (the live loop was restarted with it forced false), or restore `true`? | **Keep false.** The distribution path would otherwise run live, and no verified sale exists. | Restoring `true` could publish without a founder-approved per-item gate. | $0 |
| D4 | Approve shipping the Arabic prompt packs to a paid listing **without** the human quality rating (18/20 and 23/25 GOOD minimum)? | **Refuse.** Automated tests pass, but no human rating exists; listing a pack that fails the rubric risks refunds and reputation. | Delaying listing; no revenue from these packs yet. | $0 |

## Minimum decision set for progress

If only one decision is made, choose **D2** (payment path must be real before any traffic is driven). If two, choose **D2 + D1** (verify money can land, then run the cheapest demand test). Without D2, a sale may be collectible in principle but unverified in practice; without D1, the factory stays in the same zero-demand state.
