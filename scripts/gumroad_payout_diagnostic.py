"""Cycle 81 / 2026-12-04 -- READ-ONLY Gumroad payout diagnostic.

Strictly read-only. Uses the credential already present in .env for
authenticated GETs and one unauthenticated public page fetch. It never
writes a product, never enables a product, never sends an email, never
touches the filesystem.

Truth notes (OBSERVED 2026-12-04):
  * GET /v2/products is paginated at 10 items per page. Reading only the
    first page reported 10 "published" products while the account holds
    >100; this script follows next_page_key to the end and reports the
    page count, or an explicit INCOMPLETE error.
  * GET /v2/payouts returns 200 {"success":true,"payouts":[]} on this
    account. The payouts LIST is therefore readable; an empty list is
    consistent with 0 sales. /v2/balance, /v2/account and /v2/payout
    return 404, so bank-account/identity verification stays
    founder-account-only.
  * A Gumroad v2 sale's "price" is already a decimal dollar amount, not
    cents (see channels/ledger.py::_extract_sale_amount). Revenue is
    summed from "price", never from "amount"/100.

What this script can prove:
  * token validity            -> API_OBSERVED (HTTP status of a real call)
  * products published        -> API_OBSERVED (complete, paginated)
  * sales                     -> API_OBSERVED (0 rows == 0 revenue)
  * payouts list              -> API_OBSERVED (empty == no payout yet)
  * bank/identity settings    -> NOT_API_OBSERVABLE, founder-account-only

Run:  python scripts/gumroad_payout_diagnostic.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.gumroad.com"
MAX_PAGES = 50


def _token() -> str:
    for line in open(".env", encoding="utf-8", errors="replace"):
        if line.startswith("GUMROAD_ACCESS_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("GUMROAD_ACCESS_TOKEN not found in .env")


def _get(url: str, token: str | None = None, timeout: int = 30):
    """Return (status, body). Never raises, never logs the token."""
    req = urllib.request.Request(url, method="GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001 - diagnostic must never crash
        return 0, f"{type(e).__name__}: {e}"


def _parse(body: str):
    try:
        return json.loads(body)
    except Exception:  # noqa: BLE001
        return None


def fetch_paged(path: str, key: str, token: str, get=_get, max_pages: int = MAX_PAGES):
    """Follow next_page_key to the end.

    Returns a dict: items, pages, status (first HTTP status), error (None or a
    truthful string naming partial progress). A mid-walk failure keeps the
    items fetched so far and sets error, so a caller can never mistake a
    partial inventory for a complete one.
    """
    items: list = []
    seen_ids: set = set()
    seen_keys: set = set()
    page_key = None
    pages = 0
    first_status = None
    while True:
        url = f"{API}{path}"
        if page_key:
            url += "?" + urllib.parse.urlencode({"page_key": page_key})
        status, body = get(url, token)
        if first_status is None:
            first_status = status
        if status != 200:
            return {"items": items, "pages": pages, "status": first_status,
                    "error": f"HTTP {status} after {pages} page(s), {len(items)} item(s)"}
        data = _parse(body)
        if not isinstance(data, dict) or data.get("success") is False:
            return {"items": items, "pages": pages, "status": first_status,
                    "error": f"unreadable/success=false after {pages} page(s), {len(items)} item(s)"}
        page = data.get(key)
        if not isinstance(page, list):
            page = []
        for item in page:
            iid = item.get("id") if isinstance(item, dict) else None
            if iid is not None:
                if iid in seen_ids:
                    continue
                seen_ids.add(iid)
            items.append(item)
        pages += 1
        page_key = data.get("next_page_key")
        if not page_key:
            break
        if page_key in seen_keys:
            return {"items": items, "pages": pages, "status": first_status,
                    "error": f"next_page_key repeated after {pages} page(s), {len(items)} item(s)"}
        seen_keys.add(page_key)
        if pages >= max_pages:
            return {"items": items, "pages": pages, "status": first_status,
                    "error": f"page cap {max_pages} reached with next_page_key still present"}
    return {"items": items, "pages": pages, "status": first_status, "error": None}


def summarize_products(products: list) -> list:
    rows = []
    for p in products:
        if not isinstance(p, dict):
            continue
        price = p.get("price_cents")
        if price is None:
            price = p.get("price")
        url = p.get("short_url")
        if not url and p.get("product_identifier"):
            url = f"https://aekraft.gumroad.com/l/{p['product_identifier']}"
        rows.append({
            "id": p.get("id"),
            "name": p.get("name"),
            "price_cents": price,
            "published": p.get("published"),
            "url": url,
            "archived": p.get("archived"),
        })
    return rows


def summarize_sales(sales: list) -> dict:
    gross = 0.0
    unknown = 0
    refunded = 0
    for s in sales:
        if not isinstance(s, dict):
            unknown += 1
            continue
        price = s.get("price")
        try:
            gross += float(price)
        except (TypeError, ValueError):
            unknown += 1
        if str(s.get("refunded") or "").lower() in ("true", "1"):
            refunded += 1
    return {
        "count": len(sales),
        "gross_usd": round(gross, 2),
        "unknown_price_count": unknown,
        "refunded_count": refunded,
    }


def classify_payout_surface(probes: dict) -> dict:
    def ok(path: str) -> bool:
        return probes.get(path, {}).get("http_status") == 200

    payouts_list = ok("/v2/payouts")
    balance = ok("/v2/balance")
    account = ok("/v2/account")
    return {
        "payouts_list_readable": payouts_list,
        "balance_readable": balance,
        "account_readable": account,
        "user_profile_readable": ok("/v2/user"),
        "payout_state_readable": payouts_list or balance or account,
        "note": "An empty /v2/payouts list is consistent with 0 sales. "
                "Bank-account and identity verification are not exposed by the seller API.",
    }


def build_report(token: str, get=_get) -> dict:
    report: dict = {"probe": "gumroad_payout_diagnostic", "read_only": True}

    products = fetch_paged("/v2/products", "products", token, get)
    report["token_auth_check"] = {
        "http_status": products["status"],
        "verdict": "VALID" if products["status"] == 200 else "INVALID_OR_REJECTED",
    }
    rows = summarize_products(products["items"])
    report["products_pages"] = products["pages"]
    report["products_returned"] = len(rows)
    report["products_inventory_complete"] = products["error"] is None
    if products["error"]:
        report["products_error"] = products["error"]
    report["api_visible_products"] = rows
    report["api_published_count"] = sum(1 for x in rows if x["published"] is True)

    sales = fetch_paged("/v2/sales", "sales", token, get)
    report["sales_check"] = {"http_status": sales["status"]}
    report["sales_check"].update(summarize_sales(sales["items"]))
    report["sales_inventory_complete"] = sales["error"] is None
    if sales["error"]:
        report["sales_check"]["error"] = sales["error"]

    probes = {}
    for path in ("/v2/payouts", "/v2/payout", "/v2/balance", "/v2/user", "/v2/account"):
        status, body = get(f"{API}{path}", token)
        probes[path] = {"http_status": status, "snippet": body[:120]}
    report["payout_api_probe"] = probes
    report["payout_surface"] = classify_payout_surface(probes)

    if rows:
        u = next((x["url"] for x in rows if x["url"]), None)
        if u:
            status, body = get(u, None, timeout=20)
            report["public_page_check"] = {
                "url": u,
                "http_status": status,
                "renders_product_id": '"product_id"' in body or "product_identifier" in body,
                "note": "HTTP 200 proves the page serves. It is NOT evidence of revenue.",
            }

    return report


def main() -> int:
    token = _token()
    report = build_report(token)
    if token in json.dumps(report, ensure_ascii=False):
        report = {"probe": "gumroad_payout_diagnostic", "error": "refused: token would leak"}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
