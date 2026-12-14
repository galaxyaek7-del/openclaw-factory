#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prospecting controller: scan pipeline, stop conditions, automation level,
$0 cost guard. Scan without a provider returns HOLD (never fabricated
prospects). Stop conditions BLOCK + preserve + notify on: auth expiry,
provider loss, ToS change, rate breach, quality drop, access loss, PII
leak, cost appearance, legal doubt, duplicate-outreach risk."""

from __future__ import annotations

from datetime import datetime, timezone

STOP_CONDITIONS = ("auth_expired", "provider_unavailable", "terms_changed",
                   "rate_limit_exceeded", "data_quality_drop",
                   "linkedin_access_lost", "pii_exposure", "cost_appeared",
                   "legal_uncertainty", "duplicate_outreach_risk")


def automation_level() -> dict:
    """LEVEL 1 (ASSISTED): pipeline built+tested, no live data path.
    Not Level 4: no verified provider session, no measured behavior."""
    return {"level": "LEVEL 1", "name": "ASSISTED",
            "reason": "code exists and passes tests, but no authenticated "
                      "provider session and no measured live behavior"}


def cost_guard(action: str) -> dict:
    paid_markers = ("purchase", "subscribe", "credits", "plan", "upgrade", "pay")
    if any(m in action.lower() for m in paid_markers):
        return {"allowed": False, "reason": "$0 constraint: founder approval required",
                "FOUNDER_GATE_REQUIRED": True}
    return {"allowed": True, "reason": "no-cost local operation"}


def evaluate_stops(signals: dict) -> dict:
    fired = [c for c in STOP_CONDITIONS if (signals or {}).get(c)]
    return {"fired": fired,
            "action": "BLOCK + PRESERVE_STATE + NOTIFY_FOUNDER" if fired else "continue",
            "note": "pre-account, cost_appeared + legal_uncertainty are standing "
                    "context (see final decision), not fired events"}


def scan(signal: dict | None = None) -> dict:
    """One scan cycle. No provider session -> HOLD with reason (no fake leads).
    With NEW_SIGNAL (post-integration): qualify -> dedupe -> match ->
    prioritize -> store -> notify-only-when-meaningful."""
    from prospecting import health as h
    st = h.health_check()
    if st["STATUS"] == "BLOCKED":
        return {"scan": "HOLD", "reason": "blocked_by=%s" % ",".join(st["blocked_by"]),
                "prospects": [], "notify": False}
    return {"scan": "READY", "prospects": [], "notify": False}
