"""Build a submission-ready batch from the READY rows of the Pinterest queue.

For each READY row it re-checks the pin image over HTTP (the connector silently
schedules a post without media when the URL is not publicly reachable), keeps the
exact createScheduledPostForReview arguments, and drops any row whose slot has
already passed. It submits nothing.

Usage:
  python scripts/build_pinterest_batch.py [--limit 25] [--out <path>] [--queue <path>]
  python scripts/build_pinterest_batch.py --offers B14-001,B14-006 --start 2026-12-03 \
      --limit 5 --out data/pinterest_submission_batch_2026-12-02_five.json
"""
from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Paris")
QUEUE = ROOT / "data" / "pinterest_queue.json"


def check_image(url: str) -> tuple[int, str]:
    for _ in range(2):
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "gf-audit/1.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, ""
        except Exception:  # noqa: BLE001 -- a network blip is "unknown", never "missing"
            continue
    return 0, ""


def _slot(start: datetime.date, index: int) -> str:
    return (start + datetime.timedelta(days=index)).isoformat() + "T10:00:00"


def build(limit: int = 25, out: Path | None = None, queue_path=None, image_check=None,
          offers=None, start=None) -> dict:
    today = datetime.datetime.now(TZ).date().isoformat()
    out = out or (ROOT / "data" / f"pinterest_submission_batch_{today}.json")
    queue_path = Path(queue_path) if queue_path else QUEUE
    image_check = image_check or check_image
    q = json.loads(queue_path.read_text(encoding="utf-8"))
    ready_all = [i for i in q["items"] if i["status"] == "READY" and "call" in i]
    if offers:
        by_id = {str(i["offer_id"]).lower(): i for i in ready_all}
        missing = [o for o in offers if str(o).lower() not in by_id]
        if missing:
            raise ValueError("not READY in the queue: " + ", ".join(missing))
        ready = [by_id[str(o).lower()] for o in offers]
    else:
        ready = sorted(ready_all, key=lambda i: i["when_local"])
    urls = [i["image"] for i in ready]
    with ThreadPoolExecutor(max_workers=8) as ex:
        states = dict(zip(urls, ex.map(image_check, urls)))

    now = datetime.datetime.now(TZ)
    items, skipped_past, skipped_img = [], 0, 0
    for index, it in enumerate(ready):
        if start is not None:
            when = _slot(start, index)
            dt = datetime.datetime.fromisoformat(when).replace(tzinfo=TZ)
        else:
            when = it["when_local"]
            dt = datetime.datetime.fromisoformat(when).replace(tzinfo=TZ)
        if dt <= now:
            skipped_past += 1
            continue
        status, ctype = states.get(it["image"], (0, ""))
        if status != 200 or not ctype.startswith("image/"):
            skipped_img += 1
            continue
        call = copy.deepcopy(it["call"])
        info = json.loads(call["info"])
        if when != it["when_local"]:
            call["date"] = dt.isoformat()
            info["publicationDate"]["dateTime"] = when
            call["info"] = json.dumps(info, ensure_ascii=False)
        blob = json.dumps(call, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        items.append({
            "n": len(items) + 1,
            "offer_id": it["offer_id"],
            "ledger_offer_id": it["offer_id"].lower(),
            "title": it["title"],
            "scheduled_local": when,
            "timezone": "Europe/Paris",
            "image_url": it["image"],
            "image_http": status,
            "image_type": ctype,
            "board_id": info["pinterestData"]["boardId"],
            "destination_url": info["pinterestData"]["pinLink"],
            "autoPublish_in_payload": info["autoPublish"],
            "payload_sha256": hashlib.sha256(blob).hexdigest(),
            "call": call,
        })
        if len(items) >= limit:
            break

    doc = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "source": ("data/pinterest_queue.json (READY rows) + live HEAD on each image"
                   + ("; slots overridden by --offers/--start" if (offers or start) else "")),
        "executor": "Claude session with claude.ai connector Metricool_Social_Media_Management; "
                    "tool createScheduledPostForReview only (createScheduledPost and updateScheduledPost are DENY)",
        "rule": "per-item founder approval (data/gates.lock.json per_item_publish_approval=true); "
                "nothing here has been submitted",
        "count": len(items),
        "window": {"first": items[0]["scheduled_local"] if items else None,
                   "last": items[-1]["scheduled_local"] if items else None},
        "queue_ready": len(ready_all),
        "skipped_past_slot": skipped_past,
        "skipped_image_unverified": skipped_img,
        "record_after_submit": (
            "After Metricool confirms creation, run: python scripts/record_pinterest_attempt.py "
            f"--batch {out.as_posix()} --n <N> --post-id <id> --response '<reply>' "
            "--verified-by '<how you read it back>'"),
        "warnings": [
            "Dates are fixed wall-clock Europe/Paris times. If a slot has passed by the time the "
            "batch runs, rebuild the batch instead of forcing the old date.",
            "Every payload carries autoPublish=true: approving it in Metricool publishes it at the "
            "scheduled time without a second review.",
            "After a batch is submitted, re-run scripts/pinterest_queue.py --once then this script: "
            "booked pins keep their day and the rest continue from the next free day.",
        ] + (["This batch overrides the queue's own slots (--offers/--start); the queue file "
              "itself is unchanged. Record each submission before rebuilding."] if (offers or start) else []),
        "items": items,
    }
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--out", default=None)
    ap.add_argument("--queue", default=None)
    ap.add_argument("--offers", default=None,
                    help="comma-separated offer IDs to submit in this order (overrides queue order)")
    ap.add_argument("--start", default=None,
                    help="YYYY-MM-DD; assign consecutive 10:00 Paris slots from this day")
    a = ap.parse_args(argv)
    offers = [s.strip() for s in a.offers.split(",") if s.strip()] if a.offers else None
    start = datetime.date.fromisoformat(a.start) if a.start else None
    doc = build(limit=a.limit, out=Path(a.out) if a.out else None,
                queue_path=Path(a.queue) if a.queue else None, offers=offers, start=start)
    print(json.dumps({k: doc[k] for k in ("count", "window", "queue_ready",
                                          "skipped_past_slot", "skipped_image_unverified")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
