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
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from social_distribution import metricool  # noqa: E402

# Evidence that actually proves a Pin exists: Metricool's own read-back. A free
# text note or a bare HTTP status is NOT proof of publication.
ALLOWED_VERIFICATION = ("getScheduledPosts", "getScheduledPosts:post_id", "connector-readback")
_HTTP_ONLY = re.compile(r"^\s*(HTTP\s*)?[1-5]\d{2}\b", re.IGNORECASE)


def latest_batch() -> Path:
    """The newest batch by ISO filename; a hardcoded date went stale overnight."""
    files = sorted((ROOT / "data").glob("pinterest_submission_batch_*.json"))
    return files[-1] if files else (ROOT / "data" / "pinterest_submission_batch_2026-11-30.json")


BATCH = latest_batch()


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
    ap.add_argument("--read-back-post-id",
                    help="the id returned by getScheduledPosts; must equal --post-id")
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
        # Guard 1: a creation needs a real read-back id, not a blank one.
        if not str(a.post_id or "").strip():
            print(json.dumps({"action": "refused", "kept": True,
                              "detail": "created=true requires --post-id (the Metricool read-back id)"},
                             ensure_ascii=False))
            return 1
        # Guard 2: the evidence must be a recognised read-back, not free text.
        if str(a.verified_by or "").strip() not in ALLOWED_VERIFICATION:
            print(json.dumps({"action": "refused", "kept": True,
                              "detail": f"--verified-by must be one of {list(ALLOWED_VERIFICATION)}"},
                             ensure_ascii=False))
            return 1
        # Guard 3: an HTTP status alone is reachability, never publication.
        if _HTTP_ONLY.match(str(a.response or "")):
            print(json.dumps({"action": "refused", "kept": True,
                              "detail": "an HTTP status is not publication evidence; pass the connector reply"},
                             ensure_ascii=False))
            return 1
        # Guard 4: the payload must belong to the batch item's exact offer.
        expected = metricool._offer_id_from_call(item["call"])
        want = str(offer_id).lower()
        if expected and expected != want:
            print(json.dumps({"action": "refused", "kept": True,
                              "detail": f"payload belongs to {expected!r}, batch item is {want!r}"},
                             ensure_ascii=False))
            return 1
        # Guard 5: the recorded id must match the id read back from Metricool.
        if a.read_back_post_id and str(a.read_back_post_id).strip() != str(a.post_id).strip():
            print(json.dumps({"action": "refused", "kept": True,
                              "detail": f"--post-id {a.post_id!r} does not match read-back {a.read_back_post_id!r}"},
                             ensure_ascii=False))
            return 1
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
