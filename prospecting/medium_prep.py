#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Medium draft prep audit (read-only). Verdict: READY_BEHIND_GATE with one
softening note ('mistakes I see most' implies field experience; reframe as
commonly-flagged). Correct product URL (fetmu) with UTM observed; disclosure
present; no fake customers; no legal guarantees; problem/solution clear."""

from __future__ import annotations

from pathlib import Path

_FACTORY_ROOT = Path(__file__).resolve().parent.parent
DRAFT = _FACTORY_ROOT / "drafts" / "medium_gpsr_etsy_guide.md"
PRODUCT_URL = "https://aekraft.gumroad.com/l/fetmu"


def audit() -> dict:
    if not DRAFT.exists():
        return {"verdict": "MISSING", "checks": {}}
    t = DRAFT.read_text(encoding="utf-8")
    low = t.lower()
    checks = {
        "problem_solution_structure": "listing editor" in low and "fix routine" in low,
        "correct_product_url": PRODUCT_URL in t,
        "utm_tagged": "utm_source=medium" in t,
        "disclosure_present": "disclosure" in low and "linked at the end" in low,
        "no_fake_customers": not any(k in low for k in ("testimonial", "review by", "customer said")),
        "no_legal_guarantees": "guarantee" not in low,
        "stands_alone": "stands alone" in low or "don't need to buy" in low,
        "soften_authority_claim": "mistakes i see most" not in low,
    }
    failed = [k for k, v in checks.items() if not v]
    notes = []
    if "soften_authority_claim" in failed:
        notes.append("reframe 'mistakes I see most' -> 'most commonly flagged' (field experience unobserved)")
    ready = [k for k in failed if k != "soften_authority_claim"]
    return {"verdict": "READY_BEHIND_GATE" if not ready else "NEEDS_WORK",
            "checks": checks, "failed": failed, "notes": notes,
            "measurement": "Medium stats (founder-read) + Gumroad sales poll; "
                           "UTM lands on dashboard-only referrers (gap disclosed)",
            "gate": "founder publishes from own account; factory measures after"}
