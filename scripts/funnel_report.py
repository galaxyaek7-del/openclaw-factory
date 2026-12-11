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
PINS = ROOT / "data" / "pinterest_pins.json"
X_QUEUE = ROOT / "data" / "x_post_queue.json"

# Machine-readable reason codes for the identity audit. BLOCK_* stop a
# publication candidate; HOLD_* need a fix/review but are not proven broken.
IDENTITY_BLOCK_CODES = frozenset({"ID_MISMATCH", "URL_MISMATCH", "PRICE_MISMATCH",
                                  "PUBLICATION_MISMATCH", "DUPLICATE_DESTINATION", "DUPLICATE_LIVE_TITLE"})
IDENTITY_HOLD_CODES = frozenset({"NO_PRICE", "NO_CURRENCY", "NO_IMAGE", "TRACKING_INVALID"})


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


def _read_json(path):
    """Parsed JSON, or None when the file is missing/unreadable -- absence is
    UNKNOWN, never an empty document pretending to be zero."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_rows(path):
    """JSONL rows, or None when the file is missing (vs [] for an empty file)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    rows = []
    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def _queue_pin_link(item):
    try:
        info = json.loads((item.get("call") or {}).get("info") or "{}")
        return (info.get("pinterestData") or {}).get("pinLink")
    except (ValueError, AttributeError, TypeError):
        return None


def _tracking_problem(link, offer_id, offer_url):
    """None when the queue link carries this offer's identity, else a reason.
    Reuses the same UTM convention as social_distribution.tracking.validate_link."""
    from urllib.parse import urlsplit, parse_qsl
    if not link:
        return "queue item has no pin link"
    p = urlsplit(link)
    q = dict(parse_qsl(p.query))
    if q.get("utm_source") != "pinterest":
        return f"utm_source is {q.get('utm_source')!r}, expected 'pinterest'"
    utm_content = str(q.get("utm_content") or "")
    if not utm_content.lower().startswith(offer_id.lower()):
        return f"utm_content {utm_content!r} does not carry offer id {offer_id!r}"
    if _norm_url(link) != _norm_url(offer_url):
        return "pin link destination differs from the offer url"
    return None


def offer_identity_audit(registry_path=None, offers_path=None, queue_path=None, pins_path=None):
    """Read-only identity integrity of every LIVE digital-product publication
    candidate, joined offers -> canonical registry -> queue -> pin images.

    A candidate is a `digital_product` offer with availability LIVE (the product
    is actually on sale). Each returns PASS / HOLD / BLOCKED / UNKNOWN with
    machine-readable reason codes. BLOCK means positive evidence of a defect
    (id/url/price/publication mismatch, duplicate destination or live title);
    HOLD means a missing piece a human must fix (no price/currency/image, or a
    queue link that lost its tracking); UNKNOWN means a source file is missing.
    Drafts are NOT publication candidates and are counted, not judged."""
    reg = _read_json(registry_path or REGISTRY)
    off = _read_json(offers_path or OFFERS)
    if reg is None or off is None:
        return {"scope": "digital_product LIVE offers", "status": "UNKNOWN",
                "reason": "registry or offers source unavailable",
                "candidates": [], "summary": {"candidates": 0, "pass": 0, "hold": 0,
                                              "blocked": 0, "unknown": 0, "reasons": {}}}
    reg_by = {p.get("internal_id"): p for p in reg.get("products") or []}
    offers = off.get("offers") or []
    q_doc = _read_json(queue_path or QUEUE) or {}
    q_by = {it.get("offer_id"): it for it in q_doc.get("items") or []}
    pins = ((_read_json(pins_path or PINS) or {}).get("pins") or {})

    candidates = [o for o in offers
                  if o.get("type") == "digital_product" and o.get("availability") == "LIVE"]
    dest, titles = {}, {}
    for o in candidates:
        d = _norm_url(o.get("url"))
        if d:
            dest.setdefault(d, []).append(o["offer_id"])
        t = (o.get("title") or "").strip().lower()
        if t:
            titles.setdefault(t, []).append(o["offer_id"])

    results = []
    for o in candidates:
        oid = o["offer_id"]
        r = reg_by.get(oid)
        reasons, checks, warnings = [], {}, []

        def flag(code, detail):
            checks[code] = False
            reasons.append({"code": code, "detail": detail})

        if not r:
            flag("ID_MISMATCH", "offer id is not present in the product registry")
            results.append({"offer_id": oid, "title": o.get("title"), "status": "BLOCKED",
                            "reasons": reasons, "checks": checks, "warnings": warnings})
            continue
        checks["ID_MATCH"] = True

        if _norm_url(o.get("url")) != _norm_url(r.get("url")):
            flag("URL_MISMATCH", f"offer url {o.get('url')!r} != registry url {r.get('url')!r}")
        else:
            checks["URL_MATCH"] = True

        if o.get("price_cents") is None:
            flag("NO_PRICE", "offer has no price_cents")
        elif o.get("price_cents") != r.get("price_cents"):
            flag("PRICE_MISMATCH", f"offer {o.get('price_cents')} != registry {r.get('price_cents')}")
        else:
            checks["PRICE_MATCH"] = True

        if not o.get("currency"):
            flag("NO_CURRENCY", "offer has no currency")
        else:
            checks["CURRENCY"] = True

        if r.get("published") is not True:
            flag("PUBLICATION_MISMATCH",
                 f"offer is LIVE but registry published={r.get('published')!r}")
        else:
            checks["PUBLICATION_MATCH"] = True

        image = (o.get("cover_url") or (pins.get(oid) or {}).get("public_url")
                 or (q_by.get(oid) or {}).get("image"))
        if image:
            checks["IMAGE"] = True
            if not o.get("cover_url"):
                warnings.append({"code": "NO_STOREFRONT_COVER",
                                 "detail": "promotable via pin/queued image, but the listing has no cover_url"})
        else:
            flag("NO_IMAGE", "no cover, pin image, or queued image for this live offer")

        d = _norm_url(o.get("url"))
        shared = [x for x in (dest.get(d) or []) if x != oid]
        if d and shared:
            flag("DUPLICATE_DESTINATION", f"destination shared with {sorted(shared)}")
        t = (o.get("title") or "").strip().lower()
        twins = [x for x in (titles.get(t) or []) if x != oid]
        if t and twins:
            flag("DUPLICATE_LIVE_TITLE", f"live title shared with {sorted(twins)}")

        it = q_by.get(oid)
        if it and it.get("status") == "READY":
            problem = _tracking_problem(_queue_pin_link(it), oid, o.get("url"))
            if problem:
                flag("TRACKING_INVALID", problem)
            else:
                checks["TRACKING"] = True

        if any(x["code"] in IDENTITY_BLOCK_CODES for x in reasons):
            status = "BLOCKED"
        elif any(x["code"] in IDENTITY_HOLD_CODES for x in reasons):
            status = "HOLD"
        else:
            status = "PASS"
        results.append({"offer_id": oid, "title": o.get("title"), "status": status,
                        "reasons": reasons, "checks": checks, "warnings": warnings})

    from collections import Counter
    by_status = Counter(x["status"] for x in results)
    codes = Counter(x["code"] for res in results for x in res["reasons"])
    return {"scope": "digital_product LIVE offers",
            "status": "OK",
            "candidates": results,
            "summary": {"candidates": len(results), "pass": by_status.get("PASS", 0),
                        "hold": by_status.get("HOLD", 0), "blocked": by_status.get("BLOCKED", 0),
                        "unknown": by_status.get("UNKNOWN", 0),
                        "drafts_not_judged": sum(1 for o in offers
                                                 if o.get("type") == "digital_product"
                                                 and o.get("availability") != "LIVE"),
                        "reasons": dict(codes.most_common())}}


def _cls(value, evidence_class, source=None, note=None):
    out = {"value": value, "evidence_class": evidence_class}
    if source:
        out["source"] = source
    if note:
        out["note"] = note
    return out


def attribution_readout(sales=None, clicks=None, measured=None, queue_path=None, ledger_path=None,
                        manual_path=None, registry_path=None, x_queue_path=None):
    """Read-only per-channel readout, one stable identity (offer_id) across
    channels. Every value carries an evidence class. A READY/scheduled item is
    reported as `prepared`, never as published; a view/impression is never a
    sale; missing analytics stay UNKNOWN, never 0."""
    from collections import Counter
    q_doc = _read_json(queue_path or QUEUE) or {}
    items = q_doc.get("items") or []
    attempts = _read_rows(ledger_path or PUBLISH_LEDGER)
    manual = _read_rows(manual_path or LEDGER) or []
    reg = _read_json(registry_path or REGISTRY) or {"products": []}
    x_rows = _read_json(x_queue_path or X_QUEUE)

    statuses = Counter(str(i.get("status")) for i in items)
    direct_ok = sum(1 for a in (attempts or [])
                    if a.get("event_type") == "pin_attempt" and a.get("status") == "SUCCESS")
    direct_failed = sum(1 for a in (attempts or [])
                        if a.get("event_type") == "pin_attempt" and a.get("status") == "FAILED")
    manual_offers = {str(m.get("offer_id")).lower() for m in manual if m.get("offer_id")}
    reg_products = reg.get("products") or []
    published = [p for p in reg_products if p.get("published") is True]
    recorded_sales = sum(int(p.get("sales_count") or 0) for p in reg_products)

    ledger_known = attempts is not None
    clicks_known = measured is True

    pinterest = {
        "prepared": _cls(statuses.get("READY", 0), "OBSERVED", "pinterest_queue.json READY (scheduled, not posted)"),
        "held_manual": _cls(statuses.get("HELD_MANUAL_POST", 0), "OBSERVED", "pinterest_queue.json HELD_MANUAL_POST"),
        "rejected": _cls(statuses.get("REJECTED", 0), "OBSERVED", "pinterest_queue.json REJECTED"),
        "submitted_direct": _cls(direct_ok, "OBSERVED" if ledger_known else "UNKNOWN",
                                 "pinterest_publish_ledger.jsonl SUCCESS"),
        "failed_direct": _cls(direct_failed, "OBSERVED" if ledger_known else "UNKNOWN",
                              "pinterest_publish_ledger.jsonl FAILED"),
        "submitted_manual": _cls(len(manual_offers), "OBSERVED", "pinterest_manual_posts.jsonl rows"),
        "verified_published": _cls(statuses.get("PUBLISHED", 0), "OBSERVED",
                                   "queue status PUBLISHED (local state; not a public-read proof)"),
        "impressions": _cls(None, "UNKNOWN", note="no impression source observed"),
        "link_clicks": _cls(clicks if clicks_known else None,
                            "OBSERVED" if clicks_known else "UNKNOWN",
                            "Metricool/connector intake" if clicks_known else None,
                            None if clicks_known else "pin clicks not currently measured; not zero"),
        "conversion": _cls(None, "UNKNOWN", note="no sale is attributed to a pin"),
    }

    gumroad = {
        "published_listings": _cls(len(published), "OBSERVED", "product_registry.json published"),
        "recorded_sales": _cls(recorded_sales, "OBSERVED",
                               "product_registry.json sales_count (platform-recorded)"),
        "verified_sales": (_cls(sales, "OBSERVED", "demand_gate SALE signal") if sales is not None
                           else _cls(None, "UNKNOWN", note="sales not read this run")),
    }

    if isinstance(x_rows, list):
        x_states = Counter(str(i.get("status")) for i in x_rows)
        x_blocked = any(("402" in s) or ("payment" in s.lower()) for s in x_states)
        x_channel = {
            "prepared": _cls(len(x_rows), "OBSERVED", "x_post_queue.json rows"),
            "states": dict(x_states),
            "submitted": _cls(None, "UNKNOWN", note="no verified X publish in records"),
            "note": ("X writes previously returned HTTP 402 (credits depleted); posting needs paid credits"
                     if x_blocked else None),
        }
    else:
        x_channel = {"prepared": _cls(None, "UNKNOWN", note="no local X queue")}

    absent = {"prepared": _cls(None, "UNKNOWN", note="no local queue or verified publish record")}
    return {
        "stable_identity": "offer_id",
        "channels": {"pinterest": pinterest, "gumroad": gumroad, "x": x_channel,
                     "linkedin": dict(absent), "youtube": dict(absent)},
        "separation": "a READY/scheduled item is not a published post; a view or impression is not a sale",
        "note": "READ ONLY; missing analytics stay UNKNOWN, never zero",
    }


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
        "identity": offer_identity_audit(),
        "attribution": attribution_readout(sales=sales, clicks=clicks, measured=measured),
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
    idt = r["stages"]["identity"]
    if idt.get("status") == "OK":
        isum = idt["summary"]
        L.append(f"  IDENTITY: {isum['candidates']} live candidates | pass {isum['pass']}, hold {isum['hold']}, "
                 f"blocked {isum['blocked']}, unknown {isum['unknown']} | reasons {isum['reasons'] or 'none'}")
    else:
        L.append(f"  IDENTITY: UNKNOWN ({idt.get('reason', 'source unavailable')})")
    pch = r["stages"]["attribution"]["channels"]["pinterest"]
    L.append(f"  ATTRIBUTION: pinterest prepared {pch['prepared']['value']}, held {pch['held_manual']['value']}, "
             f"submitted {pch['submitted_direct']['value']}+{pch['submitted_manual']['value']} manual, "
             f"verified_published {pch['verified_published']['value']}, "
             f"clicks {pch['link_clicks']['value']} ({pch['link_clicks']['evidence_class']})")
    for c in r["checkpoints"]:
        L.append(f"  {c['id']} {c['date']}: {c['verdict']}" + (f" ({c['days_left']} days)" if "days_left" in c else ""))
    sys.stdout.buffer.write(("\n".join(L) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
