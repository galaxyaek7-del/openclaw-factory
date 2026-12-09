#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Galaxy Forge — Gumroad delivery audit (read-only, 2026-10-22).

For every product on the Gumroad account: is it published, what file types
does a buyer actually receive, and does the live description promise a file
type that is not attached (e.g. "spreadsheet", "PDF cost planner")?

Why: GPSR EU Seller Action Kit (fetmu) promises "PDF guide + PDF cost planner"
and its guide's chapter 7 points to a "companion .xlsx", but only the guide
PDF is attached. data/catalog.json recorded attachments as UNKNOWN because
the list endpoint's file_info is often empty; GET /v2/products/:id returns
each file's type.

GET requests only. Never edits, publishes or uploads. The access token is
never printed or written.

    python scripts/gumroad_delivery_audit.py            # writes reports/GUMROAD_DELIVERY_AUDIT_<date>.json
    python scripts/gumroad_delivery_audit.py --stdout   # print only
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHEET_TYPES = {"xlsx", "xls", "csv", "ods"}
ARCHIVE_TYPES = {"zip", "rar", "7z"}
# Extensions of a spreadsheet as it appears *inside* a parsed archive (the API
# only reports the container's type, so this is what the integrity probe sees).
SHEET_EXTS = (".xlsx", ".xls", ".csv", ".ods")
# A paid product whose files total under this many bytes is almost certainly a
# page or two (the $49 FBA "workbook" ships a 3,726-byte PDF). Review, not verdict.
THIN_BYTES = 10_000
# A description promises a spreadsheet deliverable when it names one; "tracker"
# alone is ambiguous (often a PDF table), so it only counts with sheet words.
SHEET_PROMISE = re.compile(r"\b(xlsx|xls|spreadsheet|workbook|excel|google sheets?|csv|-sheet\b|four-sheet|multi-sheet)", re.I)
COUNTED_FILES = re.compile(r"you (?:receive|get)\s*:?\s*([^.]{0,160})", re.I)
INTEGRITY_FILE = ROOT / "data" / "delivery_integrity.json"


def load_integrity(path=INTEGRITY_FILE):
    """slug -> entries of the parsed archive, from a completed integrity probe.

    A record qualifies only when it was fetched, hashed, parsed and every entry
    came back readable. That is the difference between "we opened the ZIP and
    read what is inside" and "the API did not tell us" — the exact gap that made
    ZIP_CONTENTS_UNVERIFIED the single largest issue count (69 of 137 rows,
    2026-12-06) even though every one of those 69 ZIPs had already been opened.

    Returns {} when the file is missing or unparseable: absence of evidence is
    never treated as evidence.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for rec in data.get("results") or []:
        slug = rec.get("short_id")
        entries = [e for f in (rec.get("files") or []) for e in (f.get("entries") or [])]
        if not slug or rec.get("verdict") != "PASS" or not entries:
            continue
        if not all(e.get("readable") for e in entries):
            continue
        out[slug] = entries
    return out


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def classify(product, integrity=None):
    """Pure: product dict from GET /v2/products/:id -> audit row.

    `integrity` is the slug -> parsed-entries map from load_integrity(). It is
    optional so callers that have no probe output keep the older, honest
    "cannot see inside the ZIP" answer instead of a claim nothing supports.
    """
    files = product.get("files") or []
    types = [str(f.get("filetype") or "?").lower() for f in files]
    text = plain(product.get("description"))
    promise = SHEET_PROMISE.findall(text)
    received = COUNTED_FILES.search(text)
    slug = (product.get("short_url") or "").rstrip("/").split("/")[-1]
    has_archive = bool(set(types) & ARCHIVE_TYPES)
    # Only a container we actually parsed counts as knowledge of its contents.
    zip_entries = integrity.get(slug) if (integrity and slug in integrity and has_archive) else None
    issues = []
    if product.get("published") and not files and not product.get("custom_delivery_url"):
        issues.append("PUBLISHED_WITHOUT_DELIVERABLE")
    if promise and not (set(types) & SHEET_TYPES):
        if set(types) & ARCHIVE_TYPES:
            if zip_entries is None:
                issues.append("ZIP_CONTENTS_UNVERIFIED")
            elif not any(str(e.get("name") or "").lower().endswith(SHEET_EXTS) for e in zip_entries):
                # Proven absent, not merely unseen: the promise is broken.
                issues.append("ZIP_NO_SPREADSHEET_INSIDE")
            # else: the spreadsheet is provably inside — nothing to report.
        else:
            issues.append("PROMISES_SPREADSHEET_NOT_ATTACHED")
    total = sum(int(f.get("size") or 0) for f in files)
    if files and (product.get("price") or 0) > 0 and total < THIN_BYTES:
        issues.append("THIN_DELIVERABLE")
    if received:
        n_promised = len(re.findall(r"\bpdf\b|\bxlsx\b|\bcsv\b|\btemplate\b|\bplanner\b", received.group(1), re.I))
        if n_promised > len(files) and len(files) <= 1:
            # One ZIP can carry every promised file (the repaired bundles of
            # 2026-10-31 do). Without a probe that is "unverified".
            if has_archive:
                if zip_entries is None:
                    if "ZIP_CONTENTS_UNVERIFIED" not in issues:
                        issues.append("ZIP_CONTENTS_UNVERIFIED")
                elif len(zip_entries) < 2:
                    # With the archive open the real file count is known, so only
                    # the branch's own minimum is the bar: n_promised counts
                    # keyword *occurrences* and double-counts repeated words
                    # ("...cost planner workbook (Cost planner)" scores 4 for two
                    # real files), which would flag bundles that do carry them.
                    issues.append("PROMISES_MORE_FILES_THAN_ATTACHED")
            else:
                issues.append("PROMISES_MORE_FILES_THAN_ATTACHED")
    if any("preview" in str(f.get("name") or "").lower() for f in files):
        issues.append("PREVIEW_FILE_DELIVERED")
    return {
        "slug": slug,
        "name": product.get("name"),
        "published": bool(product.get("published")),
        "price_usd": (product.get("price") or 0) / 100,
        # "$0+" listings: a buyer can still choose to pay (2026-10-31: owtmpe, iaiyt, wteork).
        "pay_what_you_want": bool(product.get("customizable_price")),
        "attached_types": types,
        "attached_bytes": sum(int(f.get("size") or 0) for f in files),
        "promise_terms": sorted({p.lower() for p in promise}),
        "you_receive": received.group(1).strip()[:160] if received else None,
        # True = archive opened and read; False = archive seen but never opened;
        # None = no archive involved. Keeps the report honest about what was known.
        "zip_contents_verified": True if zip_entries is not None else (False if has_archive else None),
        "issues": issues,
    }


def fetch_all(pause=0.3, integrity=None):
    from channels import gumroad_publisher as g
    if integrity is None:
        integrity = load_integrity()
    token = g.load_token()
    rows = []
    for p in g.list_products(token):
        url = ("https://api.gumroad.com/v2/products/" + urllib.parse.quote(p["id"], safe="")
               + "?" + urllib.parse.urlencode({"access_token": token}))
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                rows.append(classify(json.load(r)["product"], integrity))
        except Exception as e:  # never leak the token in the message
            rows.append({"slug": (p.get("short_url") or "").rstrip("/").split("/")[-1], "name": p.get("name"),
                         "published": bool(p.get("published")), "issues": ["FETCH_FAILED"],
                         "error": type(e).__name__})
        time.sleep(pause)
    return rows


def summarize(rows):
    counts = {}
    for r in rows:
        for i in r["issues"]:
            counts[i] = counts.get(i, 0) + 1
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "method": "GET /v2/products + /v2/products/:id",
            "products": len(rows), "published": sum(1 for r in rows if r["published"]),
            "issue_counts": counts, "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args()
    out = summarize(fetch_all())
    if args.stdout:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return
    path = ROOT / "reports" / f"GUMROAD_DELIVERY_AUDIT_{datetime.now(timezone.utc).date()}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("products", "published", "issue_counts")}, ensure_ascii=False))
    print("written:", path.relative_to(ROOT))


if __name__ == "__main__":
    main()
