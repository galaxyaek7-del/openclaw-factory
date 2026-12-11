#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Funnel report + kill-criteria verdict (2026-11-06, founder-approved decisions 1 and 5). Read-only.

    python scripts/funnel_report.py            # human summary
    python scripts/funnel_report.py --json

Funnel today, from real local records only: pins scheduled and already due (data/pinterest_manual_posts.jsonl), measured pin outbound
clicks (connector intake via demand_gate), measured sales (demand_gate SALE signal). Visits to the site are NOT MEASURED (no receiver on
GitHub Pages) and are reported as such. Checkpoints come from config/kill_criteria.json:
  OK        threshold met
  WAITING   checkpoint date not reached
  UNKNOWN   date reached but the click metric is not measured: fix the measurement, do not count it as a miss
  TRIGGERED date reached, metric measured, threshold missed: the checkpoint's `if_missed` action is the founder-visible decision
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CRITERIA = ROOT / "config" / "kill_criteria.json"
LEDGER = ROOT / "data" / "pinterest_manual_posts.jsonl"
INTAKE = ROOT / "data" / "connector_intake.jsonl"
QUEUE = ROOT / "data" / "pinterest_queue.json"
PUBLISH_LEDGER = ROOT / "data" / "pinterest_publish_ledger.jsonl"
REGISTRY = ROOT / "data" / "product_registry.json"
OFFERS = ROOT / "data" / "distribution_offers.json"


def pin_counts(ledger=LEDGER, today=None):
    today = today or datetime.now(timezone.utc).date()
    total = due = 0
    try:
        for line in Path(ledger).read_text(encoding="utf-8").splitlines():
            if not line.startswith("{"):
                continue
            total += 1
            try:
                d = date.fromisoformat(json.loads(line).get("scheduled_for", "")[:10])
            except ValueError:
                continue
            if d <= today:
                due += 1
    except OSError:
        pass
    return total, due


def clicks_measured(intake=INTAKE):
    """True only when the newest Metricool record is a pin_metrics row that says measured; never guesses.

    A later NEEDS_AUTH/ERROR probe means clicks are not being measured now, even if an older pin_metrics row said
    measured. Reading that stale row as current would turn a broken measurement into a real miss (C2 on 12-11).
    """
    newest = None
    try:
        for line in Path(intake).read_text(encoding="utf-8").splitlines():
            if not line.startswith("{"):
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("source") != "metricool":
                continue
            newest = rec
    except OSError:
        return None
    if newest is None:
        return None
    if newest.get("kind") != "pin_metrics":
        return False
    return bool((newest.get("payload") or {}).get("measured"))


def catalog_counts(registry_path=None):
    """Production layer: how many products the registry marks published vs not,
    from data/product_registry.json's authoritative `published` flag. None (not
    0) when the file is missing, so absence is never read as 'zero published'."""
    registry_path = Path(registry_path) if registry_path else REGISTRY
    try:
        doc = json.loads(registry_path.read_text(encoding="utf-8"))
        prods = doc.get("products") or []
    except (OSError, ValueError):
        return {"products_total": None, "published": None, "unpublished": None,
                "source": "data/product_registry.json (unavailable)"}
    pub = sum(1 for p in prods if p.get("published") is True)
    unpub = sum(1 for p in prods if p.get("published") is False)
    return {"products_total": len(prods), "published": pub, "unpublished": unpub,
            "source": "data/product_registry.json (published flag)"}


def pinterest_pipeline(queue_path=None, ledger_path=None):
    """Publishing layer: the pin queue by status plus the direct publisher's own
    ledger (SUCCESS/FAILED attempts). Reads only; submits nothing."""
    queue_path = Path(queue_path) if queue_path else QUEUE
    ledger_path = Path(ledger_path) if ledger_path else PUBLISH_LEDGER
    counts = {"ready": 0, "held_manual": 0, "rejected": 0, "published": 0,
              "other": 0, "total": 0}
    try:
        q = json.loads(queue_path.read_text(encoding="utf-8"))
        for it in (q.get("items") or []):
            counts["total"] += 1
            st = str(it.get("status"))
            if st == "READY":
                counts["ready"] += 1
            elif st == "HELD_MANUAL_POST":
                counts["held_manual"] += 1
            elif st == "REJECTED":
                counts["rejected"] += 1
            elif st == "PUBLISHED":
                counts["published"] += 1
            else:
                counts["other"] += 1
    except (OSError, ValueError):
        pass
    ok = failed = 0
    try:
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("event_type") != "pin_attempt":
                continue
            if row.get("status") == "SUCCESS":
                ok += 1
            elif row.get("status") == "FAILED":
                failed += 1
    except OSError:
        pass
    counts["direct_publish_success"] = ok
    counts["direct_publish_failed"] = failed
    counts["source"] = "data/pinterest_queue.json + data/pinterest_publish_ledger.jsonl"
    return counts


def _norm_url(u):
    return (u or "").strip().split("?")[0].rstrip("/")


def catalog_pin_coverage(registry_path=None, offers_path=None, queue_path=None):
    """Production<->publishing bridge: published products whose Gumroad URL has no
    live pin (READY/HELD_MANUAL_POST/PUBLISHED). Joins registry.url to offer.url,
    then offer.offer_id to queue.offer_id. With intact data it reproduces the
    audited 115/116; counts are None (not 0) when a source is missing, never a guess."""
    registry_path = Path(registry_path) if registry_path else REGISTRY
    offers_path = Path(offers_path) if offers_path else OFFERS
    queue_path = Path(queue_path) if queue_path else QUEUE
    try:
        prods = json.loads(registry_path.read_text(encoding="utf-8")).get("products") or []
        offers = json.loads(offers_path.read_text(encoding="utf-8")).get("offers") or []
        items = json.loads(queue_path.read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError):
        return {"published_total": None, "covered": None, "gap": None, "no_offer": None,
                "gaps": [], "source": "registry/offers/queue (unavailable)"}
    url2oid = {}
    for o in offers:
        url2oid[_norm_url(o.get("url"))] = o.get("offer_id")
    live = {it.get("offer_id") for it in items
            if str(it.get("status")) in {"READY", "HELD_MANUAL_POST", "PUBLISHED"}}
    published = [p for p in prods if p.get("published") is True]
    covered = gap = no_offer = 0
    gaps = []
    for p in published:
        oid = url2oid.get(_norm_url(p.get("url")))
        if oid is None:
            no_offer += 1
        elif oid in live:
            covered += 1
        else:
            gap += 1
            gaps.append({"offer_id": oid, "internal_id": p.get("internal_id"), "title": p.get("title")})
    return {"published_total": len(published), "covered": covered, "gap": gap,
            "no_offer": no_offer, "gaps": gaps,
            "source": "registry.url <-> offer.url <-> queue.offer_id"}


def judge(criteria, today, clicks, sales, measured):
    out = []
    for c in criteria.get("checkpoints", []):
        waived = c.get("waived") or {}
        if str(waived.get("by", "")).lower() == "founder":
            # A founder may close a checkpoint after its if_missed action ran. The measured numbers stay visible:
            # a waiver closes the decision gate, it never rewrites what was measured.
            out.append({"id": c["id"], "date": c["date"], "verdict": "WAIVED", "waived_at": waived.get("at"),
                        "waived_ref": waived.get("decision_ref"), "measured_pin_clicks": clicks, "measured_sales": sales})
            continue
        due = date.fromisoformat(c["date"])
        if today < due:
            out.append({"id": c["id"], "date": c["date"], "verdict": "WAITING", "days_left": (due - today).days})
            continue
        met_clicks = clicks >= c.get("min_clicks", c.get("min_pin_clicks", 0))
        met_sales = sales >= c.get("min_sales", 0)
        ok = (met_clicks or met_sales) if c.get("either") else (met_clicks and met_sales)
        if ok:
            v = "OK"
        elif not measured and c.get("min_pin_clicks", 0) > 0 and not met_clicks and (c.get("either") or met_sales):
            v = "UNKNOWN"  # clicks not measured: never a miss
        else:
            v = "TRIGGERED"
        out.append({"id": c["id"], "date": c["date"], "verdict": v, **({"if_missed": c["if_missed"]} if v in ("TRIGGERED", "UNKNOWN") else {})})
    return out


def report(today=None):
    today = today or datetime.now(timezone.utc).date()
    import demand_gate
    sig = demand_gate.evaluate().get("signals", {})
    clicks, sales = int(sig.get("PIN_CLICKS", 0) or 0), int(sig.get("SALE", 0) or 0)
    total, due = pin_counts(today=today)
    measured = clicks_measured()
    crit = json.loads(CRITERIA.read_text(encoding="utf-8"))
    stages = {
        "production": catalog_counts(),
        "publishing": pinterest_pipeline(),
        "coverage": catalog_pin_coverage(),
        "selling": {"sales": sales, "source": "demand_gate SALE signal"},
        "monitoring": {"pin_clicks_measured": measured,
                       "source": "connector_intake (Metricool); site visits not measured"},
    }
    return {"as_of": today.isoformat(), "pins_scheduled_total": total, "pins_due_by_today": due, "pin_outbound_clicks": clicks,
            "pin_clicks_measured": measured, "sales": sales, "site_visits": "NOT MEASURED (no receiver on static GitHub Pages)",
            "checkpoints": judge(crit, today, clicks, sales, bool(measured)), "stages": stages}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = report()
    if "--json" in argv:
        sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=1) + "\n")
        return 0
    L = [f"FUNNEL {r['as_of']}: pins scheduled {r['pins_scheduled_total']} (due {r['pins_due_by_today']}), measured pin clicks {r['pin_outbound_clicks']} "
         f"(measured={r['pin_clicks_measured']}), sales {r['sales']}, site visits {r['site_visits']}"]
    pr, pu = r["stages"]["production"], r["stages"]["publishing"]
    cv = r["stages"]["coverage"]
    cov = (f" | coverage {cv['covered']}/{cv['published_total']} (gap {cv['gap']})"
           if cv.get("published_total") is not None else " | coverage UNKNOWN")
    L.append(f"  STAGES: products {pr['published']}/{pr['products_total']} published | "
             f"pins ready {pu['ready']}, held {pu['held_manual']}, rejected {pu['rejected']}, published {pu['published']}, "
             f"direct-posted {pu['direct_publish_success']} (failed {pu['direct_publish_failed']})"
             f"{cov} | sales {r['sales']} | clicks_measured {r['pin_clicks_measured']}")
    for c in r["checkpoints"]:
        L.append(f"  {c['id']} {c['date']}: {c['verdict']}" + (f" ({c['days_left']} days)" if "days_left" in c else ""))
    sys.stdout.buffer.write(("\n".join(L) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
