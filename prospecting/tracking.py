#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Response tracking (own ledger, never revenue) + learning funnel.
Stages: IDENTIFIED->QUALIFIED->AUTHORIZED->SENT->RESPONSE->POSITIVE->
MEETING->OPPORTUNITY->PURCHASE. No stage inferred from another. Prospect
counts are never revenue; only verified external transactions touch
financial truth (and this module cannot write there)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

_FACTORY_ROOT = Path(__file__).resolve().parent.parent
EVENTS_PATH = _FACTORY_ROOT / "data" / "prospect_events.jsonl"

STAGES = ("IDENTIFIED", "QUALIFIED", "AUTHORIZED", "SENT", "RESPONSE",
          "POSITIVE_RESPONSE", "MEETING", "OPPORTUNITY", "PURCHASE")


def record_event(prospect_id: str, stage: str, evidence: str = "",
                 simulation: bool = False) -> dict:
    if stage not in STAGES:
        return {"ok": False, "error": "unknown stage: %s" % stage}
    if stage in ("PURCHASE",) and simulation:
        pass  # simulated purchases still never touch revenue (no path exists)
    row = {"prospect_id": prospect_id, "stage": stage, "evidence": evidence,
           "SIMULATION_ONLY": simulation,
           "at": datetime.now(timezone.utc).isoformat()}
    with open(EVENTS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"ok": True, "stage": stage, "simulation": simulation}


def funnel_bottleneck(simulation: bool = False) -> dict:
    rows = []
    if EVENTS_PATH.exists():
        with open(EVENTS_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    if r.get("SIMULATION_ONLY") == simulation:
                        rows.append(r)
                except json.JSONDecodeError:
                    continue
    counts = {s: sum(1 for r in rows if r.get("stage") == s) for s in STAGES}
    for i, s in enumerate(STAGES):
        if counts[s] == 0:
            prev = STAGES[i - 1] if i else None
            if prev is None or counts[prev] > 0:
                return {"bottleneck": "NO_%s_YET" % s, "counts": counts,
                        "note": "upstream validated before downstream optimized"}
    return {"bottleneck": "FLOWING", "counts": counts}
