"""Catalog integrity check (read-only, no network).

Answers one question before any listing or pricing decision: does the
documented catalog still agree with the recorded evidence on disk?

Sources, all local:
  * data/catalog.json                     documented commercial catalog
  * data/cycle88_catalog_reconciliation.json  prior live Gumroad read (snapshot)
  * data/product_batch_12.json            batch-12 registry
  * data/product_batch_12_gumroad_prep.json  batch-12 listing preparation

Every finding carries an evidence class:
  OBSERVED  read directly from a source file
  DERIVED   computed from observed values
  UNKNOWN   cannot be decided from local data (never guessed)

Exit codes: 0 = no ERROR findings, 1 = at least one ERROR finding.
Nothing is written unless --write is passed.

    python -X utf8 scripts/catalog_integrity.py
    python -X utf8 scripts/catalog_integrity.py --json --write
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OBSERVED = "OBSERVED"
DERIVED = "DERIVED"
UNKNOWN = "UNKNOWN"

ERROR = "ERROR"
WARNING = "WARNING"
NOTE = "NOTE"

# Both files name the same batch-12 states in different vocabularies. Only
# pairs listed here are treated as agreement; everything else is a conflict.
EQUIVALENT_BATCH12_STATES = {
    ("READY_FOR_AUTHORIZATION", "LOCAL_READY__AWAITS_FOUNDER_LISTING_AUTHORIZATION"),
}


def _load(path: Path) -> tuple[dict | list | None, str | None]:
    if not path.exists():
        return None, "file not found"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (ValueError, OSError) as exc:
        return None, "%s: %s" % (type(exc).__name__, exc)


def _finding(code, severity, subject, detail, evidence=OBSERVED):
    return {"code": code, "severity": severity, "subject": subject,
            "detail": detail, "evidence": evidence}


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _is_withdrawn(product: dict) -> bool:
    """A deliberately withdrawn listing is not a broken price.

    data/c122_execution_record.json proves the zero-file /l/owtmpe listing
    could not be unpublished or deleted through any public Gumroad API
    route, so its price was set to $0 as harm mitigation. The $0 is
    intentional, not a missing price; the residual defect (still published,
    zero delivery files) remains a founder-dashboard action.
    """
    state = str(product.get("commercial_state") or "").upper()
    flags = {str(f).upper() for f in (product.get("manual_listing_flags") or [])}
    return state == "WITHDRAWN_NOT_FOR_SALE" or "WITHDRAWN_NOT_FOR_SALE" in flags


def _age_days(generated_at, now):
    if not isinstance(generated_at, str):
        return None
    try:
        stamp = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (now - stamp).days


def check_catalog(catalog: dict, findings: list) -> list:
    products = catalog.get("products")
    if not isinstance(products, list):
        findings.append(_finding("CATALOG_UNREADABLE", ERROR, "data/catalog.json",
                                 "products is not a list"))
        return []

    ids, slugs, names = {}, {}, {}
    for index, product in enumerate(products):
        if not isinstance(product, dict):
            findings.append(_finding("CATALOG_ENTRY_NOT_OBJECT", ERROR,
                                     "products[%d]" % index, "entry is not an object"))
            continue
        label = product.get("id") or "products[%d]" % index
        for field in ("id", "name", "status"):
            if not product.get(field):
                findings.append(_finding("CATALOG_MISSING_FIELD", ERROR, label,
                                         "missing required field %r" % field))
        config_id = product.get("id")
        if config_id:
            ids.setdefault(config_id, []).append(index)
        slug = product.get("gumroad_slug")
        if slug:
            slugs.setdefault(slug, []).append(index)
        name = (product.get("name") or "").strip().lower()
        if name:
            names.setdefault(name, []).append(index)

        slug, url = product.get("gumroad_slug"), product.get("gumroad_url")
        if slug and url and not str(url).rstrip("/").endswith("/" + str(slug)):
            findings.append(_finding("CATALOG_URL_SLUG_MISMATCH", ERROR, label,
                                     "gumroad_url %r does not end in slug %r" % (url, slug)))

        if slug:
            price = _num(product.get("price_usd"))
            if price is None or price <= 0:
                if _is_withdrawn(product):
                    if product.get("published") is True:
                        findings.append(_finding(
                            "CATALOG_WITHDRAWN_LISTING_PUBLISHED", WARNING, label,
                            "deliberately withdrawn listing remains published at "
                            "price_usd=%r with zero delivery files; price was set to "
                            "$0 as harm mitigation (c122) and removal needs the "
                            "founder's Gumroad dashboard -- not a missing price"
                            % product.get("price_usd")))
                else:
                    findings.append(_finding("CATALOG_PRICE_INVALID", ERROR, label,
                                             "price_usd is %r for a published catalog entry"
                                             % product.get("price_usd")))

        sales, revenue = _num(product.get("sales")), _num(product.get("revenue_usd"))
        if sales is not None and revenue is not None:
            if sales > 0 and revenue == 0:
                findings.append(_finding("SALES_WITHOUT_REVENUE", ERROR, label,
                                         "%s sales recorded but revenue_usd is 0" % sales))
            if sales == 0 and revenue > 0:
                findings.append(_finding("REVENUE_WITHOUT_SALES", ERROR, label,
                                         "revenue_usd=%s but zero sales recorded" % revenue))

    # A product name is a public title, never an identity key: two live
    # listings can legitimately share one (data/playbook_listing_conflict.json
    # proves two distinct ids/slugs doing exactly that). Only a duplicate
    # id/slug/URL is identity evidence; a shared name is a warning for the
    # founder's dashboard, not a catalog data error.
    for code, bucket, severity in (("CATALOG_DUPLICATE_ID", ids, ERROR),
                                   ("CATALOG_DUPLICATE_SLUG", slugs, ERROR),
                                   ("CATALOG_DUPLICATE_NAME", names, WARNING)):
        for key, indexes in bucket.items():
            if len(indexes) > 1:
                detail = "appears at indexes %s" % indexes
                if code == "CATALOG_DUPLICATE_NAME":
                    detail += ("; distinct ids/slugs can share a public title, "
                               "resolution is founder-dashboard only")
                findings.append(_finding(code, severity, key, detail))

    totals = _num(catalog.get("verified_revenue_usd"))
    if totals is not None:
        summed = sum(_num(p.get("revenue_usd")) or 0 for p in products if isinstance(p, dict))
        if abs(summed - totals) > 0.005:
            findings.append(_finding("CATALOG_TOTAL_MISMATCH", ERROR, "verified_revenue_usd",
                                     "header reports %s, product rows sum to %s (DERIVED)"
                                     % (totals, summed), DERIVED))
    return products


def check_snapshot_age(catalog: dict, findings: list, now: datetime) -> None:
    days = _age_days(catalog.get("generated_at"), now)
    if days is None:
        findings.append(_finding("CATALOG_AGE_UNKNOWN", WARNING, "generated_at",
                                 "catalog has no parseable generated_at timestamp", UNKNOWN))
    elif days > 14:
        findings.append(_finding("CATALOG_SNAPSHOT_STALE", WARNING, "generated_at",
                                 "catalog snapshot is %d days old" % days, DERIVED))


def check_reconciliation(recon: dict, catalog_products: list, findings: list,
                         root: Path = ROOT) -> None:
    entries = recon.get("products")
    if not isinstance(entries, list):
        findings.append(_finding("RECONCILIATION_UNREADABLE", ERROR,
                                 "data/cycle88_catalog_reconciliation.json",
                                 "products is not a list"))
        return

    catalog_by_slug = {p.get("gumroad_slug"): p for p in catalog_products
                       if isinstance(p, dict) and p.get("gumroad_slug")}
    observed_slugs = set()
    untracked = []

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        slug = entry.get("slug")
        if not slug:
            continue
        observed_slugs.add(slug)

        local_file = entry.get("local_file")
        if local_file:
            artifact = root / str(local_file).replace("\\", "/")
            if not artifact.exists():
                findings.append(_finding(
                    "LOCAL_ARTIFACT_MISSING", ERROR, slug,
                    "reconciliation records %r but the file is not on disk" % local_file))

        tracked = catalog_by_slug.get(slug)
        if tracked is None:
            if entry.get("published"):
                untracked.append(slug)
            continue

        recon_price = _num(entry.get("price_usd"))
        cat_price = _num(tracked.get("price_usd"))
        if recon_price is not None and cat_price is not None and abs(recon_price - cat_price) > 0.005:
            findings.append(_finding("PRICE_DRIFT", WARNING, slug,
                                     "catalog %s vs reconciliation %s"
                                     % (cat_price, recon_price), DERIVED))

        recon_name = (entry.get("name") or "").strip().lower()
        cat_name = (tracked.get("name") or "").strip().lower()
        if recon_name and cat_name and recon_name != cat_name:
            findings.append(_finding("NAME_DRIFT", NOTE, slug,
                                     "catalog %r vs reconciliation %r"
                                     % (tracked.get("name"), entry.get("name")), DERIVED))

    if untracked:
        findings.append(_finding(
            "UNTRACKED_PUBLISHED_PRODUCTS", WARNING, "data/catalog.json",
            "%d products are published in the reconciliation snapshot but absent from "
            "the catalog (first 10: %s). The snapshot is not live truth; treat as a "
            "coverage gap to review, not as proof of current publication."
            % (len(untracked), ", ".join(sorted(untracked)[:10])), DERIVED))

    catalog_slugs = set(catalog_by_slug)
    if catalog_slugs and observed_slugs:
        coverage = len(catalog_slugs & observed_slugs)
        findings.append(_finding(
            "CATALOG_COVERAGE", NOTE, "data/catalog.json",
            "catalog tracks %d of %d slugs in the reconciliation snapshot; "
            "catalog has %d Gumroad slugs total"
            % (coverage, len(observed_slugs), len(catalog_slugs)), DERIVED))


def check_batch12(registry: dict, prep: dict, findings: list,
                  root: Path = ROOT) -> None:
    reg_items = registry.get("products")
    prep_items = prep.get("items")
    if not isinstance(reg_items, list) or not isinstance(prep_items, list):
        findings.append(_finding("BATCH12_UNREADABLE", ERROR, "batch 12",
                                 "registry or preparation file has no product list"))
        return

    reg = {p.get("id"): p for p in reg_items if isinstance(p, dict) and p.get("id")}
    prep_by_id = {p.get("id"): p for p in prep_items if isinstance(p, dict) and p.get("id")}

    for product_id in sorted(set(reg) | set(prep_by_id)):
        registry_item = reg.get(product_id) or {}
        prep_item = prep_by_id.get(product_id) or {}
        reg_state = str(registry_item.get("state") or "").upper()
        prep_state = str(prep_item.get("status") or "").upper()

        published_agreement = (
            prep_state.startswith("PUBLISHED_AND_VERIFIED")
            and reg_state in ("PUBLISHED", "PUBLISHED_AND_VERIFIED"))
        if prep_state.startswith("PUBLISHED_AND_VERIFIED") and not published_agreement:
            findings.append(_finding(
                "B12_REGISTRY_LAGS_PUBLICATION", ERROR, product_id,
                "preparation says %r, registry state is %r" % (prep_state, reg_state)))
        elif (reg_state and prep_state and reg_state != prep_state
              and not published_agreement
              and (reg_state, prep_state) not in EQUIVALENT_BATCH12_STATES):
            findings.append(_finding(
                "B12_STATE_CONFLICT", ERROR, product_id,
                "registry %r vs preparation %r" % (reg_state, prep_state)))

        reg_price = _num(registry_item.get("price_usd")) or _num(registry_item.get("price"))
        prep_price = _num(prep_item.get("proposed_price_usd")) or _num(prep_item.get("price_usd"))
        if reg_price is not None and prep_price is not None and abs(reg_price - prep_price) > 0.005:
            findings.append(_finding("B12_PRICE_CONFLICT", ERROR, product_id,
                                     "registry %s vs preparation %s"
                                     % (reg_price, prep_price), DERIVED))

        for name in prep_item.get("files") or registry_item.get("files") or []:
            artifact = root / "books" / "batch12" / str(name)
            if not artifact.exists():
                findings.append(_finding("B12_ARTIFACT_MISSING", ERROR, product_id,
                                         "declared file %r is not on disk" % name))


def build_report(root: Path = ROOT, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    findings: list = []

    catalog, error = _load(root / "data" / "catalog.json")
    products = []
    if error:
        findings.append(_finding("CATALOG_UNREADABLE", ERROR, "data/catalog.json", error))
    else:
        products = check_catalog(catalog, findings)
        check_snapshot_age(catalog, findings, now)

    recon, error = _load(root / "data" / "cycle88_catalog_reconciliation.json")
    if error:
        findings.append(_finding("RECONCILIATION_UNREADABLE", ERROR,
                                 "data/cycle88_catalog_reconciliation.json", error))
    else:
        check_reconciliation(recon, products, findings, root)

    registry, error = _load(root / "data" / "product_batch_12.json")
    if error:
        findings.append(_finding("BATCH12_UNREADABLE", ERROR, "data/product_batch_12.json", error))
    prep, prep_error = _load(root / "data" / "product_batch_12_gumroad_prep.json")
    if prep_error:
        findings.append(_finding("BATCH12_UNREADABLE", ERROR,
                                 "data/product_batch_12_gumroad_prep.json", prep_error))
    if not error and not prep_error:
        check_batch12(registry, prep, findings, root)

    counts = {severity: sum(1 for f in findings if f["severity"] == severity)
              for severity in (ERROR, WARNING, NOTE)}
    return {
        "probe": "catalog_integrity",
        "read_only": True,
        "network": "not used",
        "generated_at": now.isoformat(timespec="seconds"),
        "sources": [
            "data/catalog.json",
            "data/cycle88_catalog_reconciliation.json",
            "data/product_batch_12.json",
            "data/product_batch_12_gumroad_prep.json",
        ],
        "counts": counts,
        "status": ERROR if counts[ERROR] else "PASS",
        "findings": findings,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--write", action="store_true",
                        help="write reports/catalog_integrity_<date>.json")
    args = parser.parse_args(argv)

    report = build_report()
    if args.write:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        target = ROOT / "reports" / ("catalog_integrity_%s.json" % stamp)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("written: %s" % target)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print("catalog_integrity: %s (ERROR=%d WARNING=%d NOTE=%d)"
              % (report["status"], report["counts"][ERROR],
                 report["counts"][WARNING], report["counts"][NOTE]))
        for finding in report["findings"]:
            print("  [%s] %s %s: %s" % (finding["severity"], finding["code"],
                                        finding["subject"], finding["detail"]))
    return 1 if report["counts"][ERROR] else 0


if __name__ == "__main__":
    sys.exit(main())
