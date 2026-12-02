"""GF-WEBSITE-INTEGRITY — read-only live-site checks (Cycle 96 workflow B).

Answers, with evidence, whether the live customer site is actually intact:

* required pages return 200 (reachability),
* no page silently redirects elsewhere,
* canonical links are present and self-referential,
* the Open Graph block is not duplicated/conflicting,
* required pages are listed in ``sitemap.xml``,
* internal ``.html`` links resolve.

It never fetches a checkout, never submits a form and never writes.  Network
I/O lives in ``fetch``; every decision is a pure function over the returned
HTML so the logic is unit-tested without live calls.

Honesty note: a reachable product page is NOT proof of "checkout ready" — that
depends on the marketplace side (Gumroad) and is reported separately.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_BASE = "https://galaxyaek7-del.github.io/openclaw-factory/customer_site/"

# Required live pages (relative to the base URL). Kept to pages confirmed to
# exist; a 200 here is "reachable", nothing more.
REQUIRED_PAGES = [
    "index.html",
    "products.html",
    "gpsr-landing.html",
    "gpsr-free-checklist.html",
    "b12-freelancer-rate-calculator.html",
]

CANONICAL_RE = re.compile(r'<link[^>]+rel=["\']canonical["\'][^>]*>', re.I)
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
OG_RE = re.compile(r'<meta[^>]+property=["\']og:([a-zA-Z:_]+)["\'][^>]*>', re.I)


def fetch(url: str, timeout: int = 20) -> dict:
    """GET ``url`` read-only. Returns status/final_url/body without raising."""
    req = urllib.request.Request(url, headers={"User-Agent": "gf-ops-website-integrity/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return {"ok": True, "status": resp.status, "final_url": resp.geturl(), "body": body, "error": None}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "final_url": url, "body": "", "error": f"HTTP {exc.code}"}
    except Exception as exc:  # noqa: BLE001 - report, never crash the ops run
        return {"ok": False, "status": None, "final_url": url, "body": "", "error": type(exc).__name__}


def analyze_og(html: str) -> dict:
    """Detect duplicated or conflicting Open Graph tags (pure)."""
    tags = [m.group(1).lower() for m in OG_RE.finditer(html or "")]
    counts: dict[str, int] = {}
    for t in tags:
        counts[t] = counts.get(t, 0) + 1
    duplicates = sorted(k for k, v in counts.items() if v > 1)
    issues = []
    if duplicates:
        issues.append({"code": "OG_DUPLICATE", "tags": duplicates})
    og_types = re.findall(r'<meta[^>]+property=["\']og:type["\'][^>]*content=["\']([^"\']+)["\']', html or "", re.I)
    if len(set(t.lower() for t in og_types)) > 1:
        issues.append({"code": "OG_TYPE_CONFLICT", "values": sorted(set(og_types))})
    return {"count": len(tags), "duplicates": duplicates, "issues": issues}


def analyze_canonical(html: str, expected_url: str) -> dict:
    """Return the canonical href and whether it is self-referential (pure)."""
    m = CANONICAL_RE.search(html or "")
    href = None
    if m:
        cm = re.search(r'href=["\']([^"\']+)["\']', m.group(0), re.I)
        href = cm.group(1) if cm else None
    return {"href": href, "self_referential": bool(href) and href.rstrip("/") == expected_url.rstrip("/")}


def extract_internal_links(html: str, base: str) -> list[str]:
    """Relative ``.html`` links on the same site, de-duplicated (pure)."""
    out, seen = [], set()
    for m in HREF_RE.finditer(html or ""):
        href = m.group(1)
        if href.startswith(("http://", "https://", "mailto:", "#", "javascript:")):
            continue
        if href.endswith(".html") and href not in seen:
            seen.add(href)
            out.append(base + href.lstrip("./"))
    return out


def parse_sitemap(xml_text: str) -> list[str]:
    """Location URLs from a urlset sitemap (pure, tolerant)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    locs = []
    for el in root.iter():
        if el.tag.endswith("loc") and el.text:
            locs.append(el.text.strip())
    return locs


def build_report(base: str = DEFAULT_BASE, fetch_fn=fetch) -> dict:
    """Run the full integrity pass. ``fetch_fn`` is injectable for tests."""
    pages = []
    for rel in REQUIRED_PAGES:
        r = fetch_fn(base + rel)
        entry = {
            "path": rel,
            "status": r.get("status"),
            "ok": bool(r.get("ok")),
            "redirected": bool(r.get("final_url")) and r["final_url"].rstrip("/") != (base + rel).rstrip("/"),
            "error": r.get("error"),
        }
        if r.get("ok") and r.get("body"):
            entry["og"] = analyze_og(r["body"])
            entry["canonical"] = analyze_canonical(r["body"], base + rel)
            entry["internal_links"] = extract_internal_links(r["body"], base)
        pages.append(entry)

    sm = fetch_fn(base + "../sitemap.xml")
    sitemap = {"ok": bool(sm.get("ok")), "count": 0, "locs": []}
    if sm.get("ok") and sm.get("body"):
        locs = parse_sitemap(sm["body"])
        sitemap = {"ok": True, "count": len(locs), "locs": locs}
    missing_from_sitemap = [
        p["path"] for p in pages
        if not any(p["path"] in loc for loc in sitemap["locs"])
    ]

    broken_internal = []
    seen = set()
    for p in pages:
        for link in p.get("internal_links", []):
            if link in seen:
                continue
            seen.add(link)
            lr = fetch_fn(link)
            if not lr.get("ok"):
                broken_internal.append({"link": link, "status": lr.get("status"), "error": lr.get("error")})

    return {
        "base": base,
        "pages": pages,
        "pages_unreachable": [p["path"] for p in pages if not p["ok"]],
        "pages_redirected": [p["path"] for p in pages if p.get("redirected")],
        "og_issues": {p["path"]: p["og"]["issues"] for p in pages if p.get("og", {}).get("issues")},
        "sitemap": sitemap,
        "missing_from_sitemap": missing_from_sitemap,
        "broken_internal_links": broken_internal,
        "checkout_readiness": "NOT_MEASURED (marketplace-side; see GF-GUMROAD-READONLY-AUDIT)",
    }


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    base = DEFAULT_BASE
    if "--base" in argv:
        base = argv[argv.index("--base") + 1]
    report = build_report(base=base)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if not report["pages_unreachable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
