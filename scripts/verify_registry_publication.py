#!/usr/bin/env python3
"""Read-only: compare the product registry's publication state with Gumroad's
authoritative GET /v2/products/:id response.

Why: data/product_registry.json currently marks 21 GR-* products
UPLOAD_COMPLETED with published=false, while their public URLs return HTTP 200.
An HTTP 200 is not proof of publication (a draft/preview URL can return 200),
so this script asks the platform itself and reports PUBLISHED / NOT PUBLISHED
separately from the registry.

Read-only. GET only. No purchase, no create, no update, no enable/disable.
The token is never printed. $0 spend.

Usage:
    python scripts/verify_registry_publication.py
    python scripts/verify_registry_publication.py --state UPLOAD_COMPLETED --json
    python scripts/verify_registry_publication.py --all
    python scripts/verify_registry_publication.py --id GR-04864e2091
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

DEFAULT_REGISTRY = _ROOT / "data" / "product_registry.json"


def _safe_error(exc):
    text = f"{type(exc).__name__}: {exc}"
    return text[:200]


def classify(registry_published, product):
    if not isinstance(product, dict):
        return "BLOCKED_UNREACHABLE", ["empty platform response"]
    if product.get("deleted") is True:
        return "DELETED", []
    api_published = product.get("published")
    if api_published is True and registry_published is True:
        return "CONFIRMED_PUBLISHED", []
    if api_published is False and registry_published is False:
        return "CONFIRMED_UNPUBLISHED", []
    if api_published is True and registry_published is not True:
        return "PUBLICATION_MISMATCH_REGISTRY_STALE", ["platform says published=true; registry says otherwise"]
    if api_published is False and registry_published is True:
        return "PUBLICATION_MISMATCH_REGISTRY_STALE", ["registry says published=true; platform says published=false"]
    return "UNKNOWN", ["platform response has no boolean published field"]


def verify(products, get_product, state=None, ids=None):
    selected = []
    ids = set(ids or [])
    for product in products:
        if ids and product.get("internal_id") not in ids:
            continue
        if not ids and state and product.get("primary_state") != state:
            continue
        selected.append(product)

    results = []
    for product in selected:
        internal_id = product.get("internal_id")
        gumroad_id = (product.get("external_ids") or {}).get("gumroad")
        registry_published = product.get("published")
        record = {
            "internal_id": internal_id,
            "registry_state": product.get("primary_state"),
            "registry_published": registry_published,
            "registry_price_cents": product.get("price_cents"),
            "gumroad_id_present": bool(gumroad_id),
        }
        if not gumroad_id:
            record.update({"state": "NO_GUMROAD_ID", "reviews": ["no gumroad external id on record"]})
            results.append(record)
            continue
        try:
            observed = get_product(gumroad_id)
        except Exception as exc:
            record.update({"state": "BLOCKED_UNREACHABLE", "reviews": [_safe_error(exc)]})
            results.append(record)
            continue
        state_name, reviews = classify(registry_published, observed)
        api_price = observed.get("price")
        if isinstance(api_price, int) and isinstance(record["registry_price_cents"], int) and api_price != record["registry_price_cents"]:
            reviews.append(f"price mismatch: platform {api_price} vs registry {record['registry_price_cents']}")
        record.update({
            "state": state_name,
            "api_published": observed.get("published"),
            "api_deleted": observed.get("deleted"),
            "api_price_cents": api_price,
            "api_name": observed.get("name"),
            "reviews": reviews,
        })
        results.append(record)

    summary = {}
    for record in results:
        summary[record["state"]] = summary.get(record["state"], 0) + 1
    return {"checked": len(results), "results": results, "summary": summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only registry vs Gumroad publication check")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--state", default="UPLOAD_COMPLETED", help="registry primary_state filter (default: UPLOAD_COMPLETED)")
    parser.add_argument("--id", action="append", default=[], help="internal product id (repeatable)")
    parser.add_argument("--all", action="store_true", help="check every registry product")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    registry = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    products = registry.get("products") or []

    try:
        from channels import gumroad_publisher as gp
        token = gp.load_token()
    except Exception as exc:
        print(f"BLOCKED_NO_TOKEN: {_safe_error(exc)}", file=sys.stderr)
        return 2

    result = verify(
        products,
        lambda product_id: gp.get_product(token, product_id),
        state=None if args.all else args.state,
        ids=args.id,
    )
    result["read_only"] = True
    result["purchases_attempted"] = 0
    result["cost_usd"] = 0

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("REGISTRY vs GUMROAD PUBLICATION (read-only; GET only)")
        for record in result["results"]:
            print(
                f"{record['internal_id']:<16} {record['state']:<38} "
                f"registry={record['registry_published']!s:<5} "
                f"platform={record.get('api_published')!s:<5} "
                f"price={record.get('api_price_cents')}"
            )
            for review in record.get("reviews") or []:
                print(f"    REVIEW: {review}")
        print(f"\nsummary: {json.dumps(result['summary'], ensure_ascii=False)}")

    actionable = ("PUBLICATION_MISMATCH_REGISTRY_STALE", "DELETED", "BLOCKED_UNREACHABLE", "NO_GUMROAD_ID")
    return 1 if any(record["state"] in actionable for record in result["results"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
