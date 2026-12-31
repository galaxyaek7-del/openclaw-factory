#!/usr/bin/env python3
"""Read-only health check for a product sales path and its backup links.

Verifies the primary checkout URL, a standard-price backup checkout URL and
the public supporting pages/mirrors. It never posts, creates, buys or changes
anything; GET only, $0.

Run: python scripts/sales_path_health.py [--product b20|gpsr]
Writes only data/sales_path_health.json (b20) or data/sales_path_health_gpsr.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "sales_path_health.json"

TITLE = "Ship Voyage Charter TCE"

B20 = {
    "title": TITLE,
    "primary": "b20_primary_offer",
    "backup": "b20_backup_standard",
    "out": ROOT / "data" / "sales_path_health.json",
    "paths": {
        "b20_primary_offer": "https://aekraft.gumroad.com/l/ship-voyage-charter-tce-model/TCE50",
        "b20_backup_standard": "https://aekraft.gumroad.com/l/ship-voyage-charter-tce-model",
        "site_product": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/b20-006.html",
        "site_calculator": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/tce-calculator.html",
        "site_article": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/blog-voyage-charter-tce-breakeven-example.html",
        "telegraph_mirror": "https://telegra.ph/Voyage-Charter-TCE-and-Breakeven-Freight-A-Worked-Example-12-24",
    },
    "expect": {
        "b20_primary_offer": TITLE,
        "b20_backup_standard": TITLE,
        "site_product": TITLE,
        "site_calculator": "Voyage Charter TCE",
        "site_article": "Voyage Charter TCE",
        "telegraph_mirror": "Voyage Charter",
    },
}

GPSR = {
    "title": "GPSR EU Seller Action Kit",
    "primary": "gpsr_primary",
    "backup": "gpsr_backup",
    "out": ROOT / "data" / "sales_path_health_gpsr.json",
    "paths": {
        "gpsr_primary": "https://aekraft.gumroad.com/l/fetmu?utm_source=nostr&utm_medium=post&utm_campaign=gpsr_20261231",
        "gpsr_backup": "https://aekraft.gumroad.com/l/fetmu",
        "site_free_checklist": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/gpsr-free-checklist.html",
        "site_landing": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/gpsr-landing.html",
        "telegraph_mirror": "https://telegra.ph/GPSR-EU-Seller-Action-Kit-Non-EU-Seller-Compliance-Guide-2026-10-02",
    },
    "expect": {
        "gpsr_primary": "GPSR",
        "gpsr_backup": "GPSR",
        "site_free_checklist": "GPSR",
        "site_landing": "GPSR EU Seller Action Kit",
        "telegraph_mirror": "GPSR",
    },
}

PRODUCTS = {"b20": B20, "gpsr": GPSR}
PATHS = B20["paths"]
EXPECT = B20["expect"]


def probe(url: str, expected: str, timeout: int = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 GalaxyForge-sales-path"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            status = response.status
        found = expected.lower() in body.lower()
        return {"url": url, "http": status, "expected_text": expected,
                "text_found": found, "verdict": "PASS" if status == 200 and found else "FAIL"}
    except urllib.error.HTTPError as exc:
        return {"url": url, "http": exc.code, "expected_text": expected,
                "text_found": False, "verdict": "FAIL"}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "http": 0, "expected_text": expected,
                "text_found": False, "verdict": "UNKNOWN",
                "error": f"{type(exc).__name__}: {str(exc)[:120]}"}


def run(product: str = "b20") -> dict:
    cfg = PRODUCTS[product]
    paths, expect = cfg["paths"], cfg["expect"]
    rows = [probe(url, expect[name]) for name, url in paths.items()]
    verdicts = {row["verdict"] for row in rows}
    overall = "FAIL" if "FAIL" in verdicts else ("PASS" if verdicts == {"PASS"} else "UNKNOWN")
    backup_url = paths[cfg["backup"]]
    return {
        "probe": "sales_path_health",
        "product": product,
        "read_only": True,
        "cost_usd": 0,
        "at": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "primary": paths[cfg["primary"]],
        "backup": backup_url,
        "backup_ready": next(r["verdict"] == "PASS" for r in rows if r["url"] == backup_url),
        "results": rows,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read-only sales path health check")
    parser.add_argument("--product", choices=sorted(PRODUCTS), default="b20")
    args = parser.parse_args(argv)
    out = run(args.product)
    out_path = PRODUCTS[args.product]["out"]
    out_path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"product": args.product, "overall": out["overall"], "backup_ready": out["backup_ready"],
                      "results": {r["url"].split("/")[-1] or r["url"]: r["verdict"] for r in out["results"]}},
                     ensure_ascii=False))
    return 0 if out["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
