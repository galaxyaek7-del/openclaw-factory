#!/usr/bin/env python3
"""Read-only: list real sales in data/sales_ledger.jsonl that are not yet in
data/verified_transactions.jsonl.

This never records revenue. It only shows which sale(s) await an authorized
commercial_governance.record_transaction(...) call, the sole writer of the
verified ledger. No network, no writes, no financial action.

Usage:
    python scripts/pending_verified_sales.py
    python scripts/pending_verified_sales.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from channels import ledger  # noqa: E402

DEFAULT_SALES_PATH = _ROOT / "data" / "sales_ledger.jsonl"
DEFAULT_VERIFIED_PATH = _ROOT / "data" / "verified_transactions.jsonl"

_TEST_FLAGS = ("test", "is_test", "simulation", "is_simulation", "sandbox", "is_sandbox")
_TEST_ID_PREFIXES = ("test", "sim_", "sim-")


def _is_test_sale(event):
    raw = event.get("raw") or {}
    for source in (event, raw):
        if not isinstance(source, dict):
            continue
        for key in _TEST_FLAGS:
            if source.get(key) is True:
                return True
    transaction_id = ledger._sale_transaction_id(raw) or ""
    return transaction_id.lower().startswith(_TEST_ID_PREFIXES)


def _read_verified_ids(path):
    ids = set()
    path = Path(path)
    if not path.exists():
        return ids
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            transaction_id = record.get("transaction_id")
            if isinstance(transaction_id, str) and transaction_id.strip():
                ids.add(transaction_id.strip())
    return ids


def _product_id(raw):
    for key in ("product_id", "product", "permalink", "name"):
        value = raw.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text
    return "UNKNOWN"


def _suggested_call(platform, transaction_id, product_id, amount):
    if amount is None:
        return None
    evidence_source = f"{platform}:{transaction_id}"
    return (
        'python -c "import commercial_governance as c; '
        f"c.record_transaction(transaction_id={transaction_id!r}, "
        f"product_id={product_id!r}, gross_amount={amount!r}, "
        f"payment_processor={platform!r}, "
        f"evidence_source={evidence_source!r})\""
    )


def pending_sales(sales_path=DEFAULT_SALES_PATH, verified_path=DEFAULT_VERIFIED_PATH):
    verified_ids = _read_verified_ids(verified_path)
    seen = set()
    pending = []
    excluded = []
    sales_events = 0

    for event in ledger.read_events(event_type="sale", ledger_path=sales_path):
        sales_events += 1
        platform = event.get("platform") or "UNKNOWN"
        raw = event.get("raw") or {}
        transaction_id = ledger._sale_transaction_id(raw)

        if _is_test_sale(event):
            excluded.append({
                "platform": platform,
                "transaction_id": transaction_id,
                "reason": "test/simulation sale",
            })
            continue
        if not transaction_id:
            excluded.append({
                "platform": platform,
                "transaction_id": None,
                "reason": "no platform transaction id",
            })
            continue

        key = (platform, transaction_id)
        if key in seen:
            continue
        seen.add(key)

        if transaction_id in verified_ids:
            continue

        amount = ledger._extract_sale_amount(raw, platform)
        product_id = _product_id(raw)
        pending.append({
            "platform": platform,
            "transaction_id": transaction_id,
            "product_id": product_id,
            "amount": amount,
            "amount_known": amount is not None,
            "suggested_call": _suggested_call(platform, transaction_id, product_id, amount),
        })

    return {
        "sales_events": sales_events,
        "verified_ids": len(verified_ids),
        "pending": pending,
        "excluded": excluded,
    }


def _print_report(result):
    pending = result["pending"]
    excluded = result["excluded"]
    print("PENDING VERIFIED SALES (read-only; writes nothing)")
    print(
        f"sales events: {result['sales_events']} | "
        f"verified ids: {result['verified_ids']} | "
        f"pending: {len(pending)} | excluded: {len(excluded)}"
    )
    if not pending:
        if result["sales_events"] == 0:
            print("No real sale events found in the ledger. Verified revenue remains 0.")
        else:
            print("No pending real sales. Every real sale is already verified.")
        return
    for item in pending:
        amount = f"${item['amount']:.2f}" if item["amount_known"] else "UNKNOWN"
        print(
            f"- {item['platform']} {item['transaction_id']} "
            f"product={item['product_id']} amount={amount}"
        )
        if item["suggested_call"]:
            print(f"  authorize: {item['suggested_call']}")
        else:
            print("  authorize: amount UNKNOWN -- read the platform sale before recording")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--sales", default=str(DEFAULT_SALES_PATH), help="sales ledger path")
    parser.add_argument("--verified", default=str(DEFAULT_VERIFIED_PATH), help="verified ledger path")
    args = parser.parse_args(argv)

    result = pending_sales(sales_path=args.sales, verified_path=args.verified)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
