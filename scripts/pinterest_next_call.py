"""Print the next Pinterest submission call, or check the batch before a session.

It builds nothing, submits nothing and calls no network: it reads the batch and the
attempts ledger and emits exactly what createScheduledPostForReview must receive.
A Claude session (the only place the connector exists) runs --check first, then
--next once per pin, recording each result with record_pinterest_attempt.py.

Usage:
  python scripts/pinterest_next_call.py --check
  python scripts/pinterest_next_call.py --next
  python scripts/pinterest_next_call.py --all
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from social_distribution import metricool  # noqa: E402

TZ = ZoneInfo("Europe/Paris")
FALLBACK_BATCH = ROOT / "data" / "pinterest_submission_batch_2026-11-30.json"


def _latest_batch() -> Path:
    # A hardcoded date went stale the next morning: on 2026-12-01 --check read the
    # 11-30 batch and reported NO-GO on a file that had already been rebuilt. The
    # filenames are ISO dates, so the lexical maximum is the newest build.
    files = sorted((ROOT / "data").glob("pinterest_submission_batch_*.json"))
    return files[-1] if files else FALLBACK_BATCH


def _done(ledger: Path) -> set[str]:
    return {str(r.get("offer_id", "")).lower() for r in metricool.read_attempts(ledger)
            if r.get("created") and r.get("offer_id")}


def _stale(item: dict, now: datetime) -> bool:
    try:
        return datetime.fromisoformat(item["scheduled_local"]).replace(tzinfo=TZ) <= now
    except Exception:  # noqa: BLE001 -- a malformed slot is stale, never sendable
        return True


def remaining(doc: dict, ledger: Path, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(TZ)
    done = _done(ledger)
    return [i for i in doc.get("items", [])
            if str(i.get("offer_id", "")).lower() not in done and not _stale(i, now)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(_latest_batch()))
    ap.add_argument("--attempts-path", default=None)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true")
    g.add_argument("--next", action="store_true")
    g.add_argument("--all", action="store_true")
    a = ap.parse_args(argv)

    ledger = Path(a.attempts_path) if a.attempts_path else metricool.ATTEMPTS
    doc = json.loads(Path(a.batch).read_text(encoding="utf-8"))
    items = doc.get("items", [])
    now = datetime.now(TZ)
    done = _done(ledger)
    left = remaining(doc, ledger, now)
    stale = [i for i in items if _stale(i, now)]
    done_count = sum(1 for i in items if str(i.get("offer_id", "")).lower() in done)

    if a.check or not (a.next or a.all):
        verdict = "GO" if left and not stale else ("DONE" if not left else "NO-GO")
        print(json.dumps({"verdict": verdict, "batch": str(a.batch), "items": len(items),
                          "recorded_created": done_count, "remaining": len(left),
                          "stale_slots": len(stale),
                          "detail": ("rebuild the batch: scheduled slots have passed"
                                     if stale else "batch is fresh; submit the remaining items one at a time")},
                         ensure_ascii=False))
        return 0 if verdict == "GO" else (2 if verdict == "DONE" else 1)

    if a.next:
        if not left:
            print(json.dumps({"action": "none", "detail": "every item is recorded or stale"}, ensure_ascii=False))
            return 2
        it = left[0]
        out = {"action": "submit", "n": it["n"], "offer_id": it["offer_id"],
               "scheduled_local": it["scheduled_local"], "image_url": it["image_url"],
               "call": it["call"],
               "after_success": (f"python scripts/record_pinterest_attempt.py --batch {a.batch} "
                                 f"--n {it['n']} --post-id <id> --response '<reply>' --verified-by getScheduledPosts")}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    print(json.dumps([{"n": i["n"], "offer_id": i["offer_id"], "scheduled_local": i["scheduled_local"]}
                      for i in left], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
