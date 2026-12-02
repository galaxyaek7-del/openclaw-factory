# Governance precedence and contradiction register

Created 2026-11-18 under the founder's governance-arbitration instruction of the
same date. This document **does not repeal anything**. It records, in one place,
which document wins when two disagree, and what minimal correction each real
contradiction needs. Historical decisions and audit trails are preserved: no
existing doctrine file is rewritten, only cited.

## 1. Precedence order

Higher rows win. A lower row may narrow a higher rule but never loosen it.

| # | Layer | Authority | Examples |
|---|---|---|---|
| 1 | `OPENCLAW_OS_CONSTITUTION.md` | Supreme law; Truth First | "system before individuals", nine absence terms, no invented data |
| 2 | Dated founder directives | Binding, chronological: later supersedes earlier | `PROGRESS.md` T-rows, `FOUNDER_ACTIONS` items, this session's arbitration |
| 3 | `CONSTITUTION.md`, `MASTER_OPERATING_CONSTITUTION.md`, `OpenClaw_Brain/00_Governance/PERMANENT_OPERATING_DOCTRINE.md` | Company operating law, under layer 1 | human gates, quality gate, release states |
| 4 | ADRs (`OpenClaw_Brain/00_Governance/ADR-*.md`) | Binding architecture decisions; superseded only by a later ADR or a layer-2 directive | ADR-014 single account, ADR-157 no always-on runtime |
| 5 | `CLAUDE.md` | Operating handbook. Must *reflect* layers 1-4; never creates new authority | run commands, module map, current priorities |
| 6 | Session plans: `AUTONOMY_CHARTER.md`, `TASKS.md`, `WORKLOG.md`, mission briefs | Intent for the next work cycle. Cannot authorize what layers 1-4 forbid | seven-item autonomy plan |
| 7 | Working notes, cycle reports, one-off scripts | Evidence and drafts | `reports/`, `*_REPORT.md` |

Precedence rule of thumb: **date beats rank only inside the same layer.** A 2026-11-18
session plan (layer 6) does not beat a 2026-08 ADR (layer 4); a 2026-11-05 founder
order (layer 2) does beat a 2026-08 ADR.

## 2. Non-overridable invariants

No layer may relax these without a new dated founder directive at layer 2:

1. Truth First: no invented metric, customer, sale, revenue, integration or status.
2. No live external publishing without explicit authorization; `FACTORY_LIVE_PUBLISH=false` unless the founder opens it.
3. No spending, subscriptions, paid APIs or advertising (`TOTAL_NEW_SPEND = $0`).
4. The four permanent human gates: evolution-proposal execution, capital reallocation, business closure, new/high-risk channel publication.
5. All live platform writes pass `channels/write_gate.py`; paid listing creation needs `channels/publication_clearance.py`; no override.
6. Secrets stay in `.env`; the repository is public, paid product files under `books/` are never committed.

## 3. Contradiction register

| ID | Contradiction | Evidence | Resolution (who wins) | Minimal correction |
|---|---|---|---|---|
| C1 | `CLAUDE.md` carries two opposite freezes in one file: "`GF_FREEZE_NEW_PRODUCTS=true`" in the priority block, and "2026-11-07 … `GF_FREEZE_NEW_PRODUCTS=false`" later | `.env`: `GF_FREEZE_NEW_PRODUCTS=false`, `FACTORY_AUTO_PRODUCE=false` | Layer 2, later date: `false`. Production stays off independently (`FACTORY_AUTO_PRODUCE=false`) | Mark the first block `SUPERSEDED 2026-11-07` in place; do not delete it |
| C2 | `CLAUDE.md`: "Claude Code is the only agent; OpenCode is stopped" | This session is OpenCode, executing at the founder's request | Layer 2, later date | Replace that sentence with "the founder's current agent session is the only writer; check `git diff` before every commit" |
| C3 | `AUTONOMY_CHARTER.md` §Guard and `TASKS.md` item 3 require `scripts/autopilot.ps1`, an unattended recurring agent loop | ADR-107/110/115/142/147/157; ADR-157: no always-on runtime, "6th time this exact question has been declined"; `CLAUDE.md`: "do not reopen" | Layer 4 + layer 5 beat layer 6: **autopilot must not be built** without a new founder ADR that explicitly reverses ADR-157 | Mark `TASKS.md` item 3 `BLOCKED — needs founder ADR`; keep item 1, 2, 4, 5, 6, 7 (all compatible) |
| C4 | Mission brief: "build nine commercial arms" | `CLAUDE.md`: no expansion before the first real dollar; ADR-157: "Do NOT create new divisions" | Layer 2 arbitration of 2026-11-18: arms may be **audited, designed, prepared**; execution must be justified by evidence and resources. Nothing may be implemented before the current audit is complete | Record the nine arms as a design registry only; no code |
| C5 | ADR-157: "`factory_loop.js` remains manually invoked" | Founder order 2026-11-05 installed `GalaxyForge-Factory-Autostart` (PROGRESS T12); supervisor + autostart now run it | Layer 2 (2026-11-05) beats ADR-157: a **supervised** loop with a crash guard is permitted. ADR-157 continues to forbid *new* autonomous runtimes and event buses | Add one line to the ADR's own amendment log; do not rewrite its body |
| C6 | `CLAUDE.md`: "no independent scheduler and no daemon" vs `AUTONOMY_CHARTER.md`'s self-guard | Same as C3 | Same as C3 | Same as C3 |
| C7 | `docs/distribution/PINTEREST_METRICOOL_WORKFLOW.md` title says "Status: HOLD (needs a Pinterest board)" | `data/pinterest_queue.json` board `Small Business Finance Tools` (id `1106619008379856440`, public), regenerated 2026-11-18 with 93 READY | Live evidence beats a stale status line; the blocker is now the founder's ask-rule approval, not a missing board | Add a dated status line above the old one; never delete the history |
| C8 | `CLAUDE.md`: paid product files under `books/` are never committed, while the tree holds 1,740 untracked files including 126 under `books/` | `git status --porcelain`: 1,740 `??`, 212 `M`; `.gitignore` already covers `books/**/*.pdf|docx|epub|xlsx` | Layer 1/2 invariant: ignore or leave untracked; commit only manifests/JSON that carry no paid content | Publish a per-prefix classification and commit policy (see §4) |
| C9 | Gumroad page for an unpublished draft returns HTTP 200 and `schema.org/InStock` | 21/21 `UPLOAD_COMPLETED` rows: API `published:false`; `reports/GUMROAD_UPLOAD_COMPLETED_AUDIT_2026-11-18.md` | Truth First: only the API `published` field may be used to claim "live"; URL probes cannot | Add that rule to the listing-health doc (no code change) |
| C10 | `data/factory_state.json` still shows `recovery_info.interrupted: true` from 2026-11-15 after a clean 2026-11-18 tick | `updated_at 2026-11-18T20:36Z`, `interrupted.detected_at 2026-11-15T09:10Z` | Not a doctrine conflict; a stale recovery record | Clear it only when a tick reaches a new successful checkpoint; do not hand-edit state |

## 4. Git classification (evidence for C8)

`git status --porcelain` on 2026-11-18: **1,952 entries** = 212 modified + 1,740
untracked. Unpushed commits: **185** (`git log origin/main..HEAD`), spanning
2026-11-05 → 2026-11-18. A secret-pattern scan over `git diff origin/main..HEAD`
(`ghp_`, `sk-`, `xox[baprs]-`, `AIza`, `gsk_`, Telegram bot tokens, PEM private
keys) returned **0 matches** (OBSERVED).

| Prefix | Untracked | Classification | Commit policy |
|---|---|---|---|
| `books/**` | 126 | Paid product payloads (PDF/DOCX/EPUB/XLSX), already in `.gitignore`; manifests are safe | Manifests only; never payloads |
| `data/` | 399 | Runtime state, ledgers, JSONL event logs, approvals | Case by case; never credentials, never `*/secrets/*`, never `publication_approvals.json` |
| `reports/` | 171 | Audit evidence | Safe to commit |
| `customer_site/` | 83 | Public site + **12 untracked pin images** that GitHub Pages must serve | Site text and pin images are safe and needed; ask before push |
| `scripts/`, `tests/` | 439 | Code | Safe, with tests |
| root | 485 | Mixed: real modules plus one-off scratch (`_gen_*.py`, `read_*.py`, `search_*.py`) | Module-by-module; scratch scripts need an explicit keep/delete decision |

`git add .` is forbidden for this repository (founder instruction 2026-11-18).

## 5. Corrections status

Applied in this round: this document only, plus one index row in `CLAUDE.md`.
**Gate reform 2026-11-28:** `profit_score` advisory (not blocking), `niche_quarantine` advisory,
`launch_checklist` (technical_tests_pass + orchestrator_review + explicit_founder_approval),
`per_item_publish_approval=true` from `data/offer_registry.json`, `gate_guard=green`,
`total_new_spend=0`. No publishing, spend, or payments executed. See `CLAUDE.md` line 16
for the founder's signed record `DEC-2026-11-28-GATE-REFORM`.
Everything else in §3 is a **proposal awaiting the founder's word** — the rule
"never silently overwrite existing doctrine" is kept.
