#!/usr/bin/env python3
"""Automation health audit for an n8n instance, from its public API (2026-10-29).

The customer-safe counterpart of scripts/n8n_workflow_health.py. That script
reads a copy of the factory's own n8n database, which holds encrypted
credentials: acceptable for the factory, never for a customer (backlog B35).
This one takes only what n8n's public API returns with a read-only API key:

  GET /api/v1/workflows                     -> id, name, active
  GET /api/v1/executions?workflowId=<id>    -> status, startedAt (no payloads)

and the customer's own statement of how often each workflow should run. Same
verdict rules as the internal tool, so "the port answers" is never "OK":

  UNKNOWN   no execution evidence (or no declared schedule to judge freshness)
  FAILING   the latest execution errored or crashed
  STALE     the latest success is older than the declared interval allows
  OK        active, latest run succeeded, and fresh
  INACTIVE  the workflow is switched off (reported, not judged)

Excluded on purpose: execution payloads (includeData) can contain customer
data, so whether a successful run did the right business thing is left to
human review. Nothing here writes to n8n.

    python services/automation_health/audit.py services/automation_health/demo_input.json
    python services/automation_health/audit.py --md services/automation_health/demo_input.json
    python services/automation_health/audit.py --api workflows.json executions.json schedule.json
      (the customer's raw API exports; schedule.json maps workflow name -> minutes, null = manual)
"""
import json
import sys
from datetime import datetime, timedelta, timezone

FRESH_FACTOR = 2          # same tolerance as the internal tool
GRACE = timedelta(minutes=30)


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def assess(workflows, executions, expected_minutes, now):
    """workflows: [{id, name, active}]; executions: [{workflowId, status, startedAt}];
    expected_minutes: {workflow name: minutes between runs, or None for manual}."""
    by_wf = {}
    for e in executions:
        by_wf.setdefault(str(e.get("workflowId")), []).append(e)
    rows = []
    for w in workflows:
        runs = sorted(by_wf.get(str(w.get("id")), []), key=lambda e: str(e.get("startedAt")), reverse=True)
        name = w.get("name")
        rec = {"workflow": name, "active": bool(w.get("active")), "runs": len(runs),
               "errors": sum(1 for e in runs if e.get("status") in ("error", "crashed")),
               "last_status": runs[0].get("status") if runs else None,
               "last_started_at": runs[0].get("startedAt") if runs else None,
               "last_success_at": next((e.get("startedAt") for e in runs if e.get("status") == "success"), None),
               "expected_every_minutes": expected_minutes.get(name), "reasons": []}
        interval = expected_minutes.get(name)
        last_ok = _ts(rec["last_success_at"])
        if not rec["active"]:
            rec["verdict"], rec["reasons"] = "INACTIVE", ["workflow is switched off"]
        elif not runs:
            rec["verdict"], rec["reasons"] = "UNKNOWN", ["no execution evidence"]
        elif rec["last_status"] in ("error", "crashed"):
            rec["verdict"] = "FAILING"
            rec["reasons"].append("latest execution %s" % rec["last_status"])
        elif name not in expected_minutes:
            rec["verdict"], rec["reasons"] = "UNKNOWN", ["no expected schedule declared, freshness cannot be judged"]
        elif interval is not None and (last_ok is None or now - last_ok > timedelta(minutes=interval) * FRESH_FACTOR + GRACE):
            rec["verdict"] = "STALE"
            rec["reasons"].append("no successful run within %d minutes" % (interval * FRESH_FACTOR))
        elif rec["last_status"] == "success":
            rec["verdict"] = "OK"
        else:
            rec["verdict"], rec["reasons"] = "UNKNOWN", ["latest status %s" % rec["last_status"]]
        rows.append(rec)
    counts = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {"generated_at": now.isoformat(timespec="seconds"), "workflows": rows, "counts": counts,
            "needs_attention": [r["workflow"] for r in rows if r["verdict"] in ("FAILING", "STALE", "UNKNOWN")],
            "scope_note": "status and timing only; business results of successful runs need human review"}


VERDICT_ORDER = ("OK", "STALE", "FAILING", "INACTIVE", "UNKNOWN")


def _cell(value):
    return str("never" if value is None else value).replace("|", "\\|").replace("\n", " ")


def render_markdown(out):
    """The written findings document for a customer: counts, the attention
    list, then every workflow with the reason for its verdict. Deterministic
    for a given report; no advice is invented beyond the recorded reasons."""
    counts = out.get("counts") or {}
    lines = ["# Automation health audit",
             "",
             "Generated at: " + str(out.get("generated_at") or "UNKNOWN"),
             "",
             "## Summary",
             "",
             ", ".join("%s: %d" % (v, counts.get(v, 0)) for v in VERDICT_ORDER),
             ""]
    attention = out.get("needs_attention") or []
    lines.append("## Needs attention")
    lines.append("")
    if attention:
        lines.extend("- " + _cell(name) for name in attention)
    else:
        lines.append("None.")
    lines.extend(["", "## All workflows", "",
                  "| Workflow | Verdict | Active | Last status | Last success | Expected every | Reason |",
                  "| --- | --- | --- | --- | --- | --- | --- |"])
    for r in out.get("workflows") or []:
        interval = r.get("expected_every_minutes")
        expected = "manual" if interval is None else "%s min" % interval
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            _cell(r.get("workflow")), _cell(r.get("verdict")), "yes" if r.get("active") else "no",
            _cell(r.get("last_status")), _cell(r.get("last_success_at")), expected,
            _cell("; ".join(r.get("reasons") or []) or "-")))
    notes = out.get("input_notes") or []
    if notes:
        lines.extend(["", "## Input notes", ""])
        lines.extend("- " + _cell(n) for n in notes)
    lines.extend(["", "Scope: " + str(out.get("scope_note") or "status and timing only"),
                  "", "Read-only audit: no workflow payloads, credentials or database were read."])
    return "\n".join(lines) + "\n"


def from_api_exports(workflows_doc, executions_doc):
    """The raw n8n API responses, as the customer exports them: one page
    {"data": [...], "nextCursor": ...}, a list of such pages, or a bare list.
    Only the fields the audit uses are kept; payload fields from an
    includeData export are dropped and counted, never stored."""
    def items(doc):
        pages = doc if isinstance(doc, list) and doc and isinstance(doc[0], dict) and "data" in doc[0] else [doc]
        out = []
        for p in pages:
            out.extend(p.get("data", []) if isinstance(p, dict) else (p if isinstance(p, list) else []))
        return [x for x in out if isinstance(x, dict)]
    wfs = [{"id": w.get("id"), "name": w.get("name"), "active": bool(w.get("active"))} for w in items(workflows_doc)]
    exes, dropped = [], 0
    for e in items(executions_doc):
        if "data" in e or "workflowData" in e:
            dropped += 1
        status = e.get("status")
        if not status and e.get("finished") is True:
            status = "success"           # older n8n versions: finished=true only on success
        exes.append({"workflowId": e.get("workflowId"), "status": status or "unknown", "startedAt": e.get("startedAt")})
    notes = []
    if dropped:
        notes.append("%d execution(s) carried payload data (includeData); it was ignored and not kept" % dropped)
    return wfs, exes, notes


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    markdown = "--md" in argv
    argv = [a for a in argv if a != "--md"]
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--api":
        # --api workflows.json executions.json schedule.json [now-ISO]
        wdoc = json.load(open(argv[1], encoding="utf-8"))
        edoc = json.load(open(argv[2], encoding="utf-8"))
        schedule = json.load(open(argv[3], encoding="utf-8"))
        now = _ts(argv[4]) if len(argv) > 4 else datetime.now(timezone.utc)
        wfs, exes, notes = from_api_exports(wdoc, edoc)
        out = assess(wfs, exes, schedule, now)
        out["input_notes"] = notes
        print(render_markdown(out) if markdown else json.dumps(out, indent=1))
        return 0
    doc = json.load(open(argv[0], encoding="utf-8"))
    now = _ts(doc.get("now")) or datetime.now(timezone.utc)
    out = assess(doc["workflows"], doc["executions"], doc.get("expected_minutes", {}), now)
    print(render_markdown(out) if markdown else json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
