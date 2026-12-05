# Payment Collectibility Audit

Status: **HOLD — supported in principle, NOT verified on the account, no payout received**

No payment setting was changed in this session. No credential was read or exposed. No live checkout or payout was attempted.

Evidence classes used below:
- **OBSERVED** — read directly from a repo file or a logged/observable signal.
- **FOUNDER_PROVIDED_EVIDENCE** — stated by the founder in this session; not independently verified here.
- **DERIVED** — computed from observed facts.
- **UNKNOWN** — no reliable evidence in the repo or logs.

## 1. OBSERVED in the repo/logs

| Item | Finding | Evidence |
|---|---|---|
| Gumroad checkout | **LIVE** (buy form on product) | `data/payment_connectivity.json`: “checkout: LIVE (buy form on product)”. |
| Gumroad API reads/writes | **CONNECTED** | Token valid; products/sales reads OK; writes previously verified live. |
| Gumroad sales | **0** | `data/gumroad_sales.json` transactions empty. |
| Gumroad auth state | **VERIFIED but stale** | `data/gumroad_auth_state.json` at 2026-11-22; write gate age ~1,058,835 s at audit time. |
| Gumroad payout route (platform docs) | **Algeria / DZD supported** | Gumroad Help, “Getting paid by Gumroad”: lists `Algeria | DZD` under bank payouts; says Payoneer, Wise, check, money order, and wire transfer are not supported. |
| Gumroad payout account (specific seller) | **UNVERIFIED** | Read-only `GET /v2/payouts` returns 200 with an empty list (0 payouts, consistent with 0 sales); `/v2/balance` and `/v2/account` return 404, so bank-account/identity approval stays founder-account-only. |
| Gumroad fees | **PARTIALLY KNOWN** | `config/economics.json` uses a 90% royalty. Actual payout/FX/bank fees are UNKNOWN. |
| Paddle checkout | **BLOCKED** | `data/payment_connectivity.json`: onboarding incomplete. |
| Paddle API | **CONNECTED** | Key valid; 7 products listed. |
| Paddle webhook | **NOT_CONFIGURED** | Needs dashboard URL and secret; founder-gated. |
| Paddle payout methods (platform docs) | **WIRE_OR_PAYONEER** | Paddle Help: monthly payout, minimum $100, wire transfer or Payoneer. |
| Paddle payout currency (platform docs) | **DZD NOT LISTED** | Paddle’s local payout currency list does not include DZD; a USD/EUR wire and possible SWIFT fee is likely. |
| Verified transactions | **NONE** | `data/verified_transactions.jsonl` absent/empty; registry and finance totals show 0 sales. |

## 2. FOUNDER_PROVIDED_EVIDENCE (this session, not independently verified)

| Item | Founder statement | Status |
|---|---|---|
| Gumroad account status | **Verified** | FOUNDER_PROVIDED_EVIDENCE — accepted for planning, not treated as repo-observed. |
| Payout currency | **DZD** | FOUNDER_PROVIDED_EVIDENCE — matches platform docs but the specific account is not observable here. |
| Bank | **BADR** | FOUNDER_PROVIDED_EVIDENCE — no bank record exists in the repo. |
| Actual payout received | **None yet** | FOUNDER_PROVIDED_EVIDENCE — consistent with 0 verified transactions. |

## 3. UNKNOWN

- Whether the specific Gumroad seller payout profile is complete and approved (identity + BADR bank details).
- The real payout fee, FX spread, and settlement delay from Gumroad to BADR in DZD.
- Whether a future payout will actually land in the BADR account.
- Paddle seller onboarding status and payout settings.

## 4. Practical conclusion

- **Gumroad is the shortest candidate path**: live checkout, live API, and a platform-documented Algeria/DZD bank payout route.
- The missing verification is **not** “can Gumroad pay Algeria?” — platform documentation says yes. It is “is this specific seller account’s payout profile complete and approved, and has a real payout landed?”
- **Paddle is not a near-term path**: checkout is blocked and payout details are unverified.
- **Payments remain HOLD.** Nothing here makes payments “collectible” or revenue “verified”. Only a real payout or transaction record in `data/verified_transactions.jsonl` can move this off HOLD.

## 5. Free alternatives if the Gumroad → BADR path proves risky (options only — NOT acted on)

| Option | How it would work | Evidence level | Cost | Notes / risk |
|---|---|---|---|---|
| A. Gumroad local bank payout to BADR (DZD) | Keep Gumroad; complete payout profile; receive DZD to BADR. | OBSERVED docs + FOUNDER_PROVIDED account | $0 to set up | Platform says Algeria/DZD supported; fee/FX/settlement UNKNOWN; no payout yet. |
| B. Paddle wire / Payoneer (USD/EUR) | Move checkout to Paddle; monthly payout ≥ $100; wire or Payoneer. | OBSERVED docs | $0 to configure; possible SWIFT fee ($/€/£15) + conversion margin up to 1.5% | Checkout currently BLOCKED; DZD not a listed payout currency. |
| C. Local Algerian gateway (CIB/SATIM, Baridimob, Chargily) | Build a local checkout and settle to a local bank. | UNKNOWN / PLANNED | Unknown; likely setup/integration effort | Not integrated in this repo; would be a new module; regulatory/merchant onboarding required. |
| D. Direct bank transfer / manual invoice | Sell services or bundles; buyer pays by bank transfer; manual reconciliation. | PLANNED | $0 platform fee | Manual, low volume, no automated delivery; suitable only for B2B/services. |
| E. Payoneer / Wise as intermediaries | Receive on Gumroad then withdraw via a third party. | OBSERVED docs say **not supported** by Gumroad as payout methods | — | Not a valid Gumroad payout route per official help. |
| F. Crypto (e.g., USDT) | Accept stablecoin and convert locally. | UNKNOWN / not in repo | Network fees | Regulatory and accounting risk; no existing integration; not recommended now. |

Recommendation: pursue **Option A** first (free, shortest, already integrated). Keep **B** as fallback only if A’s real payout fails. Do not build **C–F** without a founder decision.

## 6. Founder action required

Verify the Gumroad payout profile in the dashboard **without changing products or prices**, and report whether a real payout has landed. Until then this audit stays **HOLD**.
