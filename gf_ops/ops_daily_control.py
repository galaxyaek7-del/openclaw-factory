"""GF-OPS-DAILY-CONTROL — one consolidated, evidence-only daily record.

Runs the three read-only probes (website integrity, Gumroad read-only audit,
n8n nervous-system health), labels each result PASS / HOLD / BLOCKED / FAIL, and
writes a single dated record to ``data/ops_daily/<date>.json``.

Honesty rules mirrored from the whole series:
* a probe that could not run is ``MISSING`` — never treated as zero;
* no probe here performs any write, publish or purchase;
* the record never invents a "healthy" verdict: any n8n error category or an
  unreachable page is surfaced verbatim.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_DIR = os.path.join(ROOT, "data", "ops_daily")


def _label_website(rep: dict) -> tuple[str, list[str]]:
    findings = []
    if rep.get("pages_unreachable"):
        findings = [f"unreachable: {', '.join(rep['pages_unreachable'])}"]
        return "FAIL", findings
    if rep.get("pages_redirected"):
        findings.append(f"redirected: {', '.join(rep['pages_redirected'])}")
    for path, issues in (rep.get("og_issues") or {}).items():
        findings.append(f"og issue on {path}: {[i['code'] for i in issues]}")
    if rep.get("missing_from_sitemap"):
        findings.append(f"missing from sitemap: {', '.join(rep['missing_from_sitemap'])}")
    if rep.get("broken_internal_links"):
        findings.append(f"broken links: {len(rep['broken_internal_links'])}")
    return ("HOLD", findings) if findings else ("PASS", [])


def _label_gumroad(rep: dict) -> tuple[str, list[str]]:
    prod = rep.get("products", {})
    if prod.get("status") != "OK":
        return "BLOCKED", [f"products UNAVAILABLE: {prod.get('reason')}"]
    findings = []
    if prod.get("published_without_file"):
        findings.append(f"published without an attached file: {', '.join(prod['published_without_file'])}")
    if prod.get("published_without_file_unconfirmed"):
        findings.append(f"file presence unconfirmed (needs a get_product check): {', '.join(prod['published_without_file_unconfirmed'])}")
    if rep.get("sales", {}).get("status") != "OK":
        findings.append(f"sales UNAVAILABLE: {rep['sales'].get('reason')}")
    return ("HOLD", findings) if findings else ("PASS", [])


def _label_n8n(rep: dict) -> tuple[str, list[str]]:
    if rep.get("status") != "OK":
        return "MISSING", [rep.get("reason", "n8n state unavailable")]
    current_cats = rep.get("current_error_categories")
    cats = current_cats if current_cats is not None else (rep.get("error_categories") or {})
    if cats:
        return "FAIL", [f"{k} x{v}" for k, v in cats.items()]
    if rep.get("active_workflows") == 0:
        return "HOLD", ["no active n8n workflows"]
    unverified = rep.get("unverified_active_workflows") or []
    if unverified:
        return "HOLD", [f"no current success evidence: {u['name']} ({u['reason']})" for u in unverified]
    return "PASS", []


def collect(*, website_fn=None, gumroad_fn=None, n8n_fn=None) -> dict:
    from gf_ops import website_integrity, gumroad_audit, n8n_health
    website = (website_fn or website_integrity.build_report)()
    gumroad = (gumroad_fn or gumroad_audit.build_report)()
    n8n = (n8n_fn or n8n_health.build_report)()
    return {"website": website, "gumroad": gumroad, "n8n": n8n}


def build_record(*, probes: dict | None = None, store_dir: str = STORE_DIR, now=None) -> dict:
    probes = probes if probes is not None else collect()
    now = now or _dt.datetime.now(_dt.timezone.utc)
    labels = {}
    findings = []
    for area, labeller in (("website", _label_website), ("gumroad", _label_gumroad), ("n8n", _label_n8n)):
        label, area_findings = labeller(probes.get(area, {}))
        labels[area] = label
        findings += [{"area": area, "label": label, "detail": d} for d in area_findings]

    order = {"FAIL": 3, "BLOCKED": 3, "MISSING": 2, "HOLD": 1, "PASS": 0}
    overall = max(labels.values(), key=lambda v: order.get(v, 0))

    record = {
        "generated_at": now.isoformat(timespec="seconds"),
        "date": now.date().isoformat(),
        "labels": labels,
        "overall": overall,
        "findings": findings,
        "evidence": {
            "website_pages": len(probes.get("website", {}).get("pages", [])),
            "gumroad_products": probes.get("gumroad", {}).get("products", {}).get("count"),
            "gumroad_sales": probes.get("gumroad", {}).get("sales", {}).get("count"),
            "n8n_error_categories": probes.get("n8n", {}).get("error_categories"),
            "n8n_current_error_categories": probes.get("n8n", {}).get("current_error_categories"),
            "n8n_unverified_active_workflows": probes.get("n8n", {}).get("unverified_active_workflows"),
        },
        "probes": probes,
    }
    os.makedirs(store_dir, exist_ok=True)
    path = os.path.join(store_dir, f"{record['date']}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
    record["record_path"] = path
    return record


def main(argv: list[str] | None = None) -> int:
    record = build_record()
    print(json.dumps({k: record[k] for k in ("generated_at", "labels", "overall", "findings", "record_path")},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
