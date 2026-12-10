"""Payment Evidence Cache Safe Reconciliation (ADR-style utility).

READ-ONLY by default. Designed to reconcile the discrepancy where a decision
snapshot claims N payment-evidence records but the canonical evidence ledger
(data/market_evidence.jsonl, what profit_oracle / get_payment_evidence read)
holds M (possibly 0).

Policy (per founder directive):
- Do NOT invent evidence.
- Do NOT normalize blindly (2 -> 0 or 0 -> 2).
- FLAG discrepancy, PRESERVE source provenance, classify honestly.
- REAL market pricing evidence (competitor pricing pages) is REAL but is NOT
  a Galaxy Forge sale / payment / revenue / customer.
- No write to finance_data.json / config/reality.json / sales_ledger.jsonl.
- dry_run=True by default: never mutates real stores.

Apply mode (dry_run=False) writes only to the non-protected evidence ledger,
and ONLY verified-REAL records with explicit reconciliation provenance.
Applying is FOUNDER-ACTION-REQUIRED in the directive's governance.
"""

import json
from pathlib import Path
from datetime import datetime, timezone

FACTORY_ROOT = Path(__file__).resolve().parent
DEFAULT_LEDGER = FACTORY_ROOT / "data" / "market_evidence.jsonl"
DEFAULT_CACHE = FACTORY_ROOT / "data" / "payment_evidence_cache.json"

REAL_MARKET_EVENT_TYPES = {
    "complaining_review", "paid_job_posting",
    "freelancer_agency_pricing", "subscription_escape",
}

REALITY_REAL = "REAL"
REALITY_UNKNOWN = "UNKNOWN"
REALITY_STALE = "STALE"


def classify_record(rec):
    """Classify a payment-evidence record honestly.

    A record with a real public source_url + quote of a competitor pricing
    page is REAL (market payment evidence) but NEVER a Galaxy Forge sale.
    """
    if not isinstance(rec, dict):
        return REALITY_UNKNOWN
    url = (rec.get("payload") or {}).get("source_url") or rec.get("source_url")
    quote = (rec.get("payload") or {}).get("quote") or rec.get("quote")
    etype = rec.get("event_type")
    if url and quote and etype in REAL_MARKET_EVENT_TYPES:
        return REALITY_REAL
    return REALITY_UNKNOWN


def _read_ledger(ledger_path):
    if not ledger_path.exists():
        return []
    out = []
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def reconcile_niche(niche, decision_payment_evidence, ledger_path=DEFAULT_LEDGER,
                    cache_path=DEFAULT_CACHE, dry_run=True, decision_id=None):
    """Reconcile decision-snapshot payment evidence vs canonical ledger.

    Returns a structured report. In dry_run (default) nothing is written.
    Applies provenance tags, never fabricates, never converts market evidence
    into a Galaxy Forge sale.
    """
    ledger = _read_ledger(ledger_path)
    ledger_for_niche = [e for e in ledger if e.get("niche") == niche]

    decision_recs = decision_payment_evidence or []
    classified = []
    seen_urls = set()
    for r in decision_recs:
        reality = classify_record(r)
        url = (r.get("payload") or {}).get("source_url") or r.get("source_url")
        if url in seen_urls:
            continue
        seen_urls.add(url)
        classified.append({
            "event_type": r.get("event_type"),
            "source_url": (r.get("payload") or {}).get("source_url") or r.get("source_url"),
            "reality": reality,
            "is_sale": False,
            "is_galaxy_forge_revenue": False,
            "provenance": "decision_snapshot",
        })

    seen = {c["source_url"] for c in classified if c["source_url"]}
    ledger_urls = {(e.get("payload") or {}).get("source_url") for e in ledger_for_niche}
    missing_real = [c for c in classified
                    if c["reality"] == REALITY_REAL and c["source_url"] not in ledger_urls]

    discrepancy = len(decision_recs) != len(ledger_for_niche)
    status = "CONSISTENT" if not discrepancy else "DATA_DISCREPANCY"

    report = {
        "niche": niche,
        "decision_count": len(decision_recs),
        "ledger_count": len(ledger_for_niche),
        "status": status,
        "classified": classified,
        "missing_real_in_ledger": [c["source_url"] for c in missing_real],
        "verified_real_sales": 0,
        "verified_real_revenue": 0,
        "verified_real_customers": 0,
        "non_real_or_unverified": [c["source_url"] for c in classified
                                   if c["reality"] != REALITY_REAL],
        "dry_run": dry_run,
        "applied": False,
    }

    if discrepancy and missing_real and not dry_run:
        ts = datetime.now(timezone.utc).isoformat()
        by_url = {}
        for x in decision_recs:
            xurl = (x.get("payload") or {}).get("source_url") or x.get("source_url")
            by_url[xurl] = x
        with open(ledger_path, "a", encoding="utf-8") as f:
            for c in missing_real:
                url = c["source_url"]
                src = by_url.get(url, {})
                payload = src.get("payload") or {}
                rec = {
                    "niche": niche,
                    "event_type": c.get("event_type") or src.get("event_type")
                                  or "freelancer_agency_pricing",
                    "source_url": url,
                    "quote": payload.get("quote") or src.get("quote") or "",
                    "recorded_at": ts,
                    "provenance": "reconciliation",
                    "reconciled_from_decision": decision_id,
                    "reality": REALITY_REAL,
                    "is_sale": False,
                    "is_galaxy_forge_revenue": False,
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        report["applied"] = True
        report["ledger_count_after"] = len(ledger_for_niche) + len(missing_real)
    return report


def detect_discrepancy(niche, decision_payment_evidence, ledger_path=DEFAULT_LEDGER):
    """Lightweight check used by the consistency rule: flag if sources disagree."""
    ledger = _read_ledger(ledger_path)
    ledger_for_niche = [e for e in ledger if e.get("niche") == niche]
    if len(decision_payment_evidence or []) != len(ledger_for_niche):
        return "DATA_DISCREPANCY"
    return "CONSISTENT"
