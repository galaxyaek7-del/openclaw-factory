"""GF-GUMROAD-READONLY-AUDIT — read-only Gumroad inventory + sales audit.

Reuses ``channels.gumroad_publisher.list_products`` (full, paginated catalog)
and ``get_sales``.  It performs NO write of any kind and prints only aggregate
sales figures: buyer emails/names from the sales endpoint are never copied into
the report, so a customer's data cannot leak into a log or an n8n payload.

Honesty rules:
* a missing credential or an unreachable API yields ``UNAVAILABLE`` — never a
  fabricated ``0``;
* ``products`` always records how many items were returned so a partial read is
  visible rather than presented as the complete catalog.
"""

from __future__ import annotations

import json
import sys

UNAVAILABLE = "UNAVAILABLE"


def _product_view(p: dict) -> dict:
    """Whitelist the product fields we report; drop anything unexpected.

    NOTE (honesty, twice corrected): Gumroad's ``/products`` *list* endpoint
    does not expose a ``files[]`` array — it exposes ``file_info`` (a small
    ``{Size, Length}`` summary). An earlier draft read ``files`` and reported
    ~30 published products as "0 files" (fabricated). But the *opposite* error
    was then shipped: ``file_info`` is empty for some products that DO have
    files (verified 2026-10-17 — the $155 EU AI Act toolkit returns
    ``file_info = {}`` on both list and single endpoints while
    ``files[]`` holds 2 real PDFs). So an empty ``file_info`` is an *unconfirmed*
    signal, never proof of absence. ``published_without_file`` is therefore only
    populated for products a single ``get_product`` call *confirms* have an
    empty ``files[]``; anything unverifiable lands in
    ``published_without_file_unconfirmed`` instead of being asserted as missing.
    """
    fi = p.get("file_info") or {}
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "published": bool(p.get("published")),
        "price_usd": round((p.get("price") or 0) / 100, 2),
        "sales_count": p.get("sales_count"),
        "has_file": bool(fi),
        "file_info": ({"size": fi.get("Size"), "length": fi.get("Length")} if fi else None),
        "url": p.get("short_url") or p.get("url"),
    }


def get_listing_files(token: str, product_id: str) -> list[dict]:
    """Real file names for ONE listing (a single read-only GET /products/:id).

    Used by the GPSR deliverable assertion, which must compare the listing's
    description against the formats actually attached.
    """
    from channels import gumroad_publisher as gp
    prod = gp.get_product(token, product_id)
    return [{"name": f.get("name")} for f in (prod.get("files") or []) if isinstance(f, dict)]


def build_report(*, token=None, list_products_fn=None, get_sales_fn=None,
                 get_product_fn=None) -> dict:
    if list_products_fn is None:
        from channels import gumroad_publisher as gp
        list_products_fn = gp.list_products
        get_sales_fn = get_sales_fn or gp.get_sales
        get_product_fn = get_product_fn or gp.get_product
        if token is None:
            try:
                token = gp.load_token()
            except Exception:  # noqa: BLE001
                token = None

    report: dict = {"source": "gumroad", "read_only": True, "scope_complete": None}

    # --- products (inventory + listings) ---
    if not token:
        report["products"] = {"status": UNAVAILABLE, "reason": "no GUMROAD_ACCESS_TOKEN configured"}
        return report
    try:
        products = list_products_fn(token)
        views = [_product_view(p) for p in products or []]
        confirmed_missing, unconfirmed = [], []
        for v in views:
            if not v["published"] or v["has_file"]:
                continue
            if get_product_fn is None:
                unconfirmed.append(v["id"])
                continue
            try:
                real_files = (get_product_fn(token, v["id"]) or {}).get("files") or []
                if not real_files:
                    confirmed_missing.append(v["id"])
            except Exception:  # noqa: BLE001
                unconfirmed.append(v["id"])
        report["products"] = {
            "status": "OK",
            "count": len(views),
            "published_count": sum(1 for v in views if v["published"]),
            "published_without_file": confirmed_missing,
            "published_without_file_unconfirmed": unconfirmed,
            "file_presence_field": "files[] confirmed via get_product; file_info is a hint only",
            "items": views,
        }
        report["scope_complete"] = True
    except Exception as exc:  # noqa: BLE001
        report["products"] = {"status": UNAVAILABLE, "reason": type(exc).__name__}
        report["scope_complete"] = False
        return report

    # --- sales (aggregate only; no buyer PII) ---
    try:
        sales = get_sales_fn(token) or []
        gross_cents = sum((s.get("price") or 0) for s in sales)
        refunded = [s for s in sales if s.get("refunded")]
        report["sales"] = {
            "status": "OK",
            "count": len(sales),
            "refunded_count": len(refunded),
            "gross_usd": round(gross_cents / 100, 2),
            "note": "aggregate only; buyer identifiers deliberately excluded",
        }
    except Exception as exc:  # noqa: BLE001
        report["sales"] = {"status": UNAVAILABLE, "reason": type(exc).__name__}
    return report


def main(argv: list[str] | None = None) -> int:
    report = build_report()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("products", {}).get("status") == "OK" else 2


if __name__ == "__main__":
    raise SystemExit(main())
