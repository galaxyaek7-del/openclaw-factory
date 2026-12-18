#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Factory doctor round: one read-only command that lists everything needing attention (2026-11-06).

    python scripts/doctor_round.py            # human report
    python scripts/doctor_round.py --json

Sections: (1) stage check: BLOCKED/WAITING with owner; (2) loop steps that FAILED in the last 24 h, by step;
(3) connector intake freshness (a Claude session must refresh it: the loop cannot call connectors);
(4) approvals that expire within 36 h; (5) unpublished local commits and site difference.
Exit code 1 when an agent-owned problem exists (failed steps, stale intake, expiring approval), 0 otherwise.
Everything is read from live files; nothing is written, sent or changed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


SUSPEND_MS = 30 * 60 * 1000


def _looks_suspended(action):
    """A timeout whose wall-clock duration is far beyond any real step is a
    system-sleep artifact: the Node timer does not run while the machine is
    asleep, so it fires only on wake and stamps hours of elapsed_ms. A real
    hang still shows the normal timeout duration and stays a problem."""
    ms = action.get("elapsed_ms")
    if not isinstance(ms, (int, float)) or ms < SUSPEND_MS:
        return False
    detail = str(action.get("detail") or "").lower()
    return "timed out" in detail or "timeout" in detail or "مهلة" in detail


def failed_steps(log_path, now, hours=24):
    """Per step with failures in the window: how many, the last detail, and whether it is failing NOW (its most recent
    action is a failure). A step that failed and then ran fine is recovered: listed, not raised as a problem. A timeout
    that only fired after the machine woke is marked suspended, not failing."""
    since = (now - timedelta(hours=hours)).isoformat()
    c, last, latest, suspended = Counter(), {}, {}, {}
    try:
        for line in Path(log_path).read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if str(d.get("timestamp", "")) < since:
                continue
            # `diagnose` writes an action only when it fails or acts; a healthy tick carries its result in `diagnosis` instead.
            # A later tick with diagnosis checks therefore means the step ran fine (the doctor flagged a 19:28 health timeout as "failing
            # now" two hours after it had recovered).
            if (d.get("diagnosis") or {}).get("checks") and "diagnose" in latest and latest["diagnose"] == "failed":
                latest["diagnose"] = "recovered"
            for a in d.get("actions", []) or []:
                st = a.get("step")
                latest[st] = a.get("action")
                if a.get("action") == "failed":
                    c[st] += 1
                    last[st] = str(a.get("detail"))[:110].replace("\n", " ")
                    suspended[st] = _looks_suspended(a)
    except OSError:
        pass
    return [{"step": s, "failures": n, "last": last[s], "failing_now": latest.get(s) == "failed" and not suspended.get(s),
             "suspended": bool(suspended.get(s))} for s, n in c.most_common()]


def published_product_ids(root=None):
    """Product ids with a LIVE publish result that created the listing (a product_id): their approval is spent, its expiry is not a problem."""
    import glob
    out = set()
    for f in glob.glob(str((root or ROOT) / "data" / "batch*_publish_results.json")):
        try:
            runs = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for run in runs if isinstance(runs, list) else []:
            if str(run.get("mode", "")).upper() != "LIVE":
                continue
            for r in run.get("results", []):
                if isinstance(r, dict) and r.get("product_id") and r.get("status") in ("PASS", "BLOCKED"):
                    out.add(r.get("id"))
    return out


def expiring_approvals(path, now, hours=36, spent=frozenset()):
    out = []
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    items = d.get("approvals", d) if isinstance(d, dict) else d
    rows = items.items() if isinstance(items, dict) else enumerate(items or [])
    for k, v in rows:
        if not isinstance(v, dict):
            continue
        exp = v.get("expires_at") or v.get("expires") or v.get("valid_until")
        try:
            t = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
        except ValueError:
            continue
        left = (t - now).total_seconds() / 3600
        pid = v.get("product_id") or v.get("id") or str(k)
        if 0 < left <= hours and pid not in spent:
            out.append({"product": pid, "hours_left": round(left, 1)})
    return out


def git_counts():
    def g(*a):
        return subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    try:
        ahead = len(g("rev-list", "origin/main..main").split())
        site = len([l for l in g("diff", "--name-status", "--no-renames", "origin/main", "HEAD", "--", "customer_site", "sitemap.xml").splitlines() if l.strip()])
    except Exception:  # noqa: BLE001
        return {"unpublished_commits": None, "site_files_differ": None}
    return {"unpublished_commits": ahead, "site_files_differ": site}


def direct_publisher_status(root=None):
    """READY pins awaiting the direct Pinterest publisher and how many it has
    posted (from the queue + its own ledger). Data only: never reads a secret.
    Counts are None (not 0) when the queue is unreadable, so absence is not a guess."""
    root = Path(root) if root is not None else ROOT
    try:
        q = json.loads((root / "data" / "pinterest_queue.json").read_text(encoding="utf-8"))
        ready = sum(1 for i in (q.get("items") or []) if str(i.get("status")) == "READY")
    except (OSError, ValueError):
        return {"ready": None, "published_via_direct": None}
    posted = 0
    try:
        for line in (root / "data" / "pinterest_publish_ledger.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("event_type") == "pin_attempt" and row.get("status") == "SUCCESS":
                posted += 1
    except OSError:
        pass
    return {"ready": ready, "published_via_direct": posted}


def latest_pinterest_batch(root=None):
    """The newest build_pinterest_batch.py file, if one is readable.
    Used so the doctor tells the founder to post the reviewed batch, never --all."""
    root = Path(root) if root is not None else ROOT
    try:
        files = sorted((root / "data").glob("pinterest_submission_batch_*.json"))
    except OSError:
        return None
    if not files:
        return None
    try:
        doc = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    items = doc.get("items") or []
    offers = [i.get("offer_id") for i in items if i.get("offer_id")]
    if not offers:
        return None
    return {"path": files[-1].name, "count": len(items), "offers": offers}


def latest_connector_auth(records):
    """The last recorded connector_status that carries a real state (AUTHENTICATED / NEEDS_AUTH / ...).
    Surfaces a dead measurement source instead of letting "pin clicks 0" read as "no demand"."""
    last = None
    for r in records:
        pl = r.get("payload") if isinstance(r, dict) else None
        if isinstance(r, dict) and r.get("kind") == "connector_status" and isinstance(pl, dict) and pl.get("state"):
            last = r
    if not last:
        return None
    pl = last.get("payload") or {}
    return {"source": last.get("source"), "state": pl.get("state"), "fetched_at": last.get("fetched_at"),
            "detail": str(pl.get("detail") or "")[:200]}


def live_delivery_flags(root=None):
    """Live registry listings still carrying issues from the newest Gumroad
    delivery audit. That audit is weekly, and issues on listings later
    unpublished must not be reported as live. Read-only."""
    root = Path(root) if root is not None else ROOT
    try:
        reports = sorted((root / "reports").glob("GUMROAD_DELIVERY_AUDIT_*.json"))
    except OSError:
        return []
    if not reports:
        return []
    try:
        audit = json.loads(reports[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    try:
        registry = json.loads((root / "data" / "product_registry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    live = set()
    for product in registry.get("products", []) if isinstance(registry, dict) else []:
        if not isinstance(product, dict):
            continue
        if product.get("published") is not True:
            continue
        if product.get("primary_state") != "PUBLIC_LISTING_VERIFIED":
            continue
        slug = str(product.get("url") or "").rstrip("/").rsplit("/", 1)[-1]
        if slug:
            live.add(slug)
    flags = []
    for row in audit.get("rows", []) if isinstance(audit, dict) else []:
        if not isinstance(row, dict) or row.get("slug") not in live:
            continue
        issues = row.get("issues") or []
        if issues:
            flags.append({"slug": row.get("slug"), "issues": issues,
                          "audit": reports[-1].name,
                          "generated_at": audit.get("generated_at")})
    return flags


def run(now=None):
    now = now or datetime.now(timezone.utc)
    import autonomy_selfcheck
    import connector_intake
    stages = autonomy_selfcheck.collect()
    ci = connector_intake.summary(ROOT / "data" / "connector_intake.jsonl", now)
    ages = [r["age_hours"] for r in ci["last_intake"]]
    try:
        auth = latest_connector_auth(connector_intake.read(ROOT / "data" / "connector_intake.jsonl"))
    except Exception:  # noqa: BLE001  a broken ledger must not stop the round
        auth = None
    rep = {
        "at": now.isoformat(timespec="seconds"),
        "needs_founder": [{"stage": s["name"], "need": s["owner"]} for s in stages if s["status"] == "BLOCKED"],
        "waiting_on_reality": [s["name"] for s in stages if s["status"] == "WAITING"],
        "failed_steps_24h": failed_steps(ROOT / "factory_loop.log", now),
        "connector_intake": {"newest_age_hours": min(ages) if ages else None, "pin_outbound_clicks": ci["pin_outbound_clicks"]},
        "connector_auth": auth,
        "approvals_expiring": expiring_approvals(ROOT / "data" / "publication_approvals.json", now, spent=published_product_ids()),
        "git": git_counts(),
    }
    if auth and auth.get("state") == "NEEDS_AUTH":
        rep["needs_founder"].append({"stage": f"{auth.get('source')} measurement",
                                     "need": "refresh the token: pin clicks are NOT measured while state is NEEDS_AUTH"})
    try:
        import agent_kpis
        ak = agent_kpis.gather(now)
        rep["agents"] = {"cost_usd": ak["total_cost_usd"], "llm_calls": ak["llm_calls"],
                         "flagged": {r["agent"]: r["flags"] for r in ak["agents"] if r["flags"]}}
    except Exception as e:  # noqa: BLE001
        rep["agents"] = {"error": type(e).__name__}
    try:
        import company_scorecard
        sc = company_scorecard.score(company_scorecard.evaluate(*company_scorecard.gather(now)))
        rep["company_automation"] = {"percent": sc["percent"], "automatic_or_gated": sc["automatic_or_gated"], "of": sc["capabilities"]}
    except Exception as e:  # noqa: BLE001  the scorecard must never stop the round
        rep["company_automation"] = {"error": type(e).__name__}
    problems = []
    for f in rep["failed_steps_24h"]:
        if f["failing_now"]:
            problems.append(f"step {f['step']} is failing now ({f['failures']}x in 24h; last: {f['last']})")
    if rep["connector_intake"]["newest_age_hours"] is None or rep["connector_intake"]["newest_age_hours"] > 48:
        problems.append("connector intake older than 48 h: run the connector part of the doctor round")
    for a in rep["approvals_expiring"]:
        if a["hours_left"] <= 12:  # an approval that outlives the next publishing window is not yet a problem
            problems.append(f"approval for {a['product']} expires in {a['hours_left']} h")
    try:
        rg = json.loads((ROOT / "data" / "regression_status.json").read_text(encoding="utf-8"))
        if rg.get("failed"):
            problems.append(f"regression gate: {rg['failed']} failing ({', '.join(rg.get('failures', [])[:4])})")
    except (OSError, ValueError):
        pass
    try:
        lh = json.loads((ROOT / "data" / "listing_health.json").read_text(encoding="utf-8"))
        for f in lh.get("findings", []):
            if f.get("severity") in ("CRITICAL", "HIGH"):
                problems.append(f"listing {f['slug']}: {f['kind']} ({f['detail']})")
    except (OSError, ValueError):
        pass
    try:
        df = live_delivery_flags(ROOT)
        rep["live_delivery_audit"] = {
            "audit": df[0]["audit"] if df else None,
            "flagged": len(df),
        }
        for f in df:
            problems.append(f"live listing {f['slug']}: {', '.join(f['issues'])} (delivery audit {str(f.get('generated_at') or '')[:10]})")
    except Exception as e:  # noqa: BLE001  the delivery-audit check must never stop the round
        rep["live_delivery_audit"] = {"error": type(e).__name__}
    try:
        import data_integrity_check as dic
        bj, bl = dic.scan()
        try:
            known = json.loads(dic.KNOWN.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {"json": [], "jsonl": {}}
        nj, nl_ = dic.compare(bj, bl, known)
        for f in nj:
            problems.append(f"data integrity: {f} no longer parses (new corruption)")
        for f, n in nl_.items():
            problems.append(f"data integrity: {f} has {n} bad line(s) (new or grown)")
    except Exception:  # noqa: BLE001  the integrity scan must never stop the round
        pass
    try:
        import funnel_report
        fr = funnel_report.report(now.date())
        rep["funnel"] = {"pins_due": fr["pins_due_by_today"], "pin_clicks": fr["pin_outbound_clicks"], "clicks_measured": fr["pin_clicks_measured"], "sales": fr["sales"],
                         "checkpoints": {c["id"]: c["verdict"] for c in fr["checkpoints"]}}
        for c in fr["checkpoints"]:
            if c["verdict"] == "TRIGGERED":
                rep["needs_founder"].append({"stage": "kill criterion " + c["id"], "need": "founder decision: " + c["if_missed"]})
            elif c["verdict"] == "UNKNOWN":
                problems.append("kill criterion " + c["id"] + " cannot be judged: pin clicks are not measured (fix the Metricool/connector measurement)")
    except Exception:  # noqa: BLE001  the funnel must never stop the round
        pass
    try:  # subtle cross-source contradictions (scripts/subtle_audit.py); HIGH findings are agent problems
        import subtle_audit
        found = subtle_audit.run_all()
        rep["subtle_audit"] = {"high": sum(f["severity"] == "HIGH" for f in found), "medium": sum(f["severity"] == "MEDIUM" for f in found)}
        for f in found:
            if f["severity"] == "HIGH":
                problems.append(f"subtle audit [{f['area']}]: {f['what']} -> {f['next']}")
        reg = subtle_audit.jf(subtle_audit.ROOT / "data" / "product_registry.json", {}) or {}
        if (reg.get("drift") or {}).get("live_missing_from_catalog"):
            problems.append("live products missing from data/catalog.json: run scripts/catalog_sync.py --write, then product_registry.run()")
    except Exception:  # noqa: BLE001  the audit must never stop the round
        pass
    try:  # can a visitor reach a purchase? (scripts/sales_path_audit.py, local); HIGH = a broken path
        import sales_path_audit
        sp = sales_path_audit.audit()
        rep["sales_path"] = {"high": sum(f["severity"] == "HIGH" for f in sp), "medium": sum(f["severity"] == "MEDIUM" for f in sp)}
        for f in sp:
            if f["severity"] == "HIGH":
                problems.append(f"sales path: {f['what']} -> {f['next']}")
    except Exception:  # noqa: BLE001  the audit must never stop the round
        pass
    try:  # pins due in the next 3 days must still lead to a buyable page at the price promised (HTTP GET, paced, ~15 s)
        import pin_destination_audit
        pins = pin_destination_audit.audit(3)
        rep["pin_destinations"] = {"checked": len(pins), "broken": [r["offer_id"] for r in pins if r["status"] == "BROKEN"],
                                   "unknown": [r["offer_id"] for r in pins if r["status"] == "UNKNOWN"]}
        for r in pins:
            if r["status"] == "BROKEN":
                problems.append(f"pin {r['offer_id']} ({r['scheduled_for']}) leads to a broken or mispriced page: {r['detail']}")
    except Exception:  # noqa: BLE001  the audit must never stop the round
        pass
    try:  # a silent board is a dead channel: compare the newest PUBLIC pin with now (read-only RSS, ~1 s)
        import pin_destination_audit as pda
        cad = pda.public_cadence()
        rep["pinterest_cadence"] = cad
        if cad.get("state") == "OBSERVED" and (cad.get("age_hours") or 0) > 48:
            rep["needs_founder"].append({"stage": "Pinterest cadence",
                                         "need": f"last public pin {cad['age_hours']:.0f} h ago ({cad['last_pin_at'][:10]}); post manually or refresh Metricool"})
    except Exception as e:  # noqa: BLE001
        rep["pinterest_cadence"] = {"state": "UNKNOWN", "detail": type(e).__name__}
    try:  # the direct Pinterest publisher needs its own credentials before it can post (data-only; no secret read)
        ds = direct_publisher_status()
        rep["pinterest_direct"] = ds
        if ds.get("ready") and ds.get("published_via_direct") == 0:
            batch = latest_pinterest_batch()
            if batch:
                args = " ".join(f"--offer {o}" for o in batch["offers"])
                cmd = f"python scripts/pinterest_publish.py {args} --live --confirm-live"
                scope = f"only the fresh {batch['count']}-pin batch ({batch['path']})"
            else:
                cmd = "python scripts/pinterest_publish.py --next 1 --live --confirm-live"
                scope = "one reviewed pin"
            rep["needs_founder"].append({"stage": "Pinterest direct publisher",
                                         "need": f"{ds['ready']} ready pins and none posted directly: add PINTEREST_ACCESS_TOKEN + PINTEREST_LIVE_PUBLISH=true, then publish {scope}: {cmd}"})
    except Exception as e:  # noqa: BLE001  the doctor must never stop on this
        rep["pinterest_direct"] = {"state": "UNKNOWN", "detail": type(e).__name__}
    try:  # the operating-doctrine gate the Master Constitution names as the single gate (scripts/check_doctrine.py, read-only, ~2 s)
        import subprocess
        gate = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve().parent / "check_doctrine.py")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        doc = json.loads(gate.stdout[gate.stdout.index("{"):])
        rep["doctrine_gate"] = {"ok": bool(doc.get("ok")), "failed": [c["name"] for c in doc.get("checks", []) if not c.get("ok")]}
        for name in rep["doctrine_gate"]["failed"]:
            problems.append(f"doctrine gate: check '{name}' fails (python scripts/check_doctrine.py)")
    except Exception:  # noqa: BLE001  the gate must never stop the round
        pass
    try:  # every module the constitution cites must still exist and be reachable from the running factory
        import constitution_wiring
        cw = constitution_wiring.classify(constitution_wiring.cited().keys())
        rep["constitution_wiring"] = {k: sum(r["status"] == k for r in cw) for k in ("WIRED", "MANUAL", "DORMANT", "MISSING")}
        for r in cw:
            if r["status"] in ("MISSING", "DORMANT"):
                problems.append(f"constitution cites {r['module']} but it is {r['status']}")
    except Exception:  # noqa: BLE001
        pass
    rep["agent_problems"] = problems
    return rep


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    rep = run()
    if "--json" in argv:
        # The Windows console codec is cp1252 and cannot encode the Arabic that
        # routinely appears in needs_founder/agent_problems, so a plain write
        # crashed the doctor before it could report anything. ASCII-escaped JSON
        # is valid JSON and decodes back to the same text.
        sys.stdout.write(json.dumps(rep, ensure_ascii=True, indent=1) + "\n")
    else:
        L = [f"DOCTOR ROUND {rep['at']}", "", f"Needs the founder ({len(rep['needs_founder'])}):"]
        L += [f"  - {x['stage']}: {x['need']}" for x in rep["needs_founder"]]
        L += ["", "Waiting for real data: " + ", ".join(rep["waiting_on_reality"]), "", "Agent problems:"]
        L += [f"  ! {p}" for p in rep["agent_problems"]] or ["  none"]
        rec = [f for f in rep["failed_steps_24h"] if not f["failing_now"] and not f["suspended"]]
        if rec:
            L += ["", "Recovered in the last 24 h (failed, then ran fine): " + ", ".join(f"{f['step']} x{f['failures']}" for f in rec)]
        sus = [f for f in rep["failed_steps_24h"] if f["suspended"]]
        if sus:
            L += ["", "Suspended during system sleep (not a step failure): " + ", ".join(f"{f['step']} x{f['failures']}" for f in sus)]
        L += ["", f"Connector intake: newest {rep['connector_intake']['newest_age_hours']} h, pin outbound clicks {rep['connector_intake']['pin_outbound_clicks']}"]
        a = rep.get("connector_auth")
        if a:
            L += [f"Connector auth: {a.get('source')} {a.get('state')} (last probe {a.get('fetched_at')})"]
        c = rep.get("pinterest_cadence") or {}
        if c.get("state") == "OBSERVED":
            L += [f"Pinterest: last public pin {str(c.get('last_pin_at'))[:10]} ({c.get('age_hours')} h ago), {c.get('pins_in_feed')} in feed"]
        dd = rep.get("pinterest_direct") or {}
        if dd.get("ready") is not None:
            L += [f"Pinterest direct: {dd.get('ready')} ready, {dd.get('published_via_direct')} published via API v5"]
        L += [f"Git: {rep['git']}", f"Company automation: {rep.get('company_automation')}", f"Agents: {rep.get('agents')}"]
        sys.stdout.buffer.write(("\n".join(L) + "\n").encode("utf-8"))
    return 1 if rep["agent_problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
