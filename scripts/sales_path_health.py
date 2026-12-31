#!/usr/bin/env python3
"""Read-only health check for the B20-006 sales path and its backup links.

Verifies the primary offer-code checkout URL, the standard-price backup
checkout URL, the public product/calculator/article pages and the Telegraph
mirror. It never posts, creates, buys or changes anything; GET only, $0.

Run: python scripts/sales_path_health.py
Writes only data/sales_path_health.json.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "sales_path_health.json"

TITLE = "Ship Voyage Charter TCE"

PATHS = {
    "b20_primary_offer": "https://aekraft.gumroad.com/l/ship-voyage-charter-tce-model/TCE50",
    "b20_backup_standard": "https://aekraft.gumroad.com/l/ship-voyage-charter-tce-model",
    "site_product": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/b20-006.html",
    "site_calculator": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/tce-calculator.html",
    "site_article": "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/blog-voyage-charter-tce-breakeven-example.html",
    "telegraph_mirror": "https://telegra.ph/Voyage-Charter-TCE-and-Breakeven-Freight-A-Worked-Example-12-24",
}

EXPECT = {
    "b20_primary_offer": TITLE,
    "b20_backup_standard": TITLE,
    "site_product": TITLE,
    "site_calculator": "Voyage Charter TCE",
    "site_article": "Voyage Charter TCE",
    "telegraph_mirror": "Voyage Charter",
}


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


def main() -> int:
    rows = [probe(url, EXPECT[name]) for name, url in PATHS.items()]
    verdicts = {row["verdict"] for row in rows}
    overall = "FAIL" if "FAIL" in verdicts else ("PASS" if verdicts == {"PASS"} else "UNKNOWN")
    out = {
        "probe": "sales_path_health",
        "read_only": True,
        "cost_usd": 0,
        "at": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "primary": PATHS["b20_primary_offer"],
        "backup": PATHS["b20_backup_standard"],
        "backup_ready": next(r["verdict"] == "PASS" for r in rows if r["url"] == PATHS["b20_backup_standard"]),
        "results": rows,
    }
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"overall": overall, "backup_ready": out["backup_ready"],
                      "results": {r["url"].split("/")[-1] or r["url"]: r["verdict"] for r in rows}},
                     ensure_ascii=False))
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
