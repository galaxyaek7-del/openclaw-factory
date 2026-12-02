"""Append the read-back of one Pinterest submission to the attempts ledger.

The Metricool connector is the only writer. This CLI records what the connector
returned, so the queue's offer-level guard cannot re-plan a pin that already
exists in Metricool. It makes no network call, and it refuses to record the same
offer as created twice.

Usage (from the repo root):
  python scripts/record_pinterest_attempt.py --n 1 --post-id 123 --response "ok" \
      --verified-by "getScheduledPosts"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from social_distribution import metricool  # noqa: E402

BATCH = ROOT / "data" / "pinterest_submission_batch_2026-11-30.json"


def find_item(doc: dict, n: int | None, offer_id: str | None) -> dict:
    items = doc.get("items", [])
    if n is not None:
        for it in items:
            if it.get("n") == n:
                return it
        raise SystemExit(f"no item with n={n} in the batch ({len(items)} items)")
    if offer_id:
        for it in items:
            if str(it.get("offer_id", "")).lower() == offer_id.lower():
                return it
        raise SystemExit(f"no item with offer_id={offer_id} in the batch")
    raise SystemExit("pass --n or --offer-id")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(BATCH))
    ap.add_argument("--n", type=int)
    ap.add_argument("--offer-id")
    ap.add_argument("--post-id")
    ap.add_argument("--response", required=True)
    ap.add_argument("--verified-by", required=True)
    ap.add_argument("--not-created", action="store_true",
                    help="record a failed attempt (the offer stays eligible for the queue)")
    ap.add_argument("--attempts-path", default=None)
    a = ap.parse_args(argv)

    doc = json.loads(Path(a.batch).read_text(encoding="utf-8"))
    item = find_item(doc, a.n, a.offer_id)
    ledger = Path(a.attempts_path) if a.attempts_path else metricool.ATTEMPTS
    offer_id = item.get("ledger_offer_id") or str(item["offer_id"]).lower()

    if not a.not_created:
        for row in metricool.read_attempts(ledger):
            if row.get("created") and str(row.get("offer_id", "")).lower() == offer_id:
                print(json.dumps({"action": "refused", "kept": True,
                                  "detail": f"{item['offer_id']} is already recorded as created "
                                            f"(post {row.get('post_id')})"}, ensure_ascii=False))
                return 1

    row = metricool.record_attempt(item["call"], created=not a.not_created, response=a.response,
                                   post_id=a.post_id, verified_by=a.verified_by,
                                   offer_id=offer_id, attempts_path=ledger)
    print(json.dumps({"action": "recorded", **row}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
