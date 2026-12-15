"""Publish ready Pinterest pins directly via the Pinterest API v5.

Default is a no-network dry run that validates every selected pin and prints
the exact body that would be sent. Live posting is double-gated
(PINTEREST_LIVE_PUBLISH=true in `.env` AND channels/write_gate.py), requires an
explicit --confirm-live, and is idempotent across runs.

Examples
  python scripts/pinterest_publish.py --next 1                 # dry run today's next pin
  python scripts/pinterest_publish.py --check                 # validate every READY pin
  python scripts/pinterest_publish.py --next 1 --live --confirm-live
  python scripts/pinterest_publish.py --offer B13-001 --live --confirm-live

On a successful live post the queue item is marked PUBLISHED with its pin id,
and the attempt is appended to data/pinterest_publish_ledger.jsonl.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from channels import pinterest_publish as pp  # noqa: E402

DEFAULT_QUEUE = ROOT / "data" / "pinterest_queue.json"


def _load_env_into_environ(path: Path = ROOT / ".env") -> None:
    """Make `.env` values visible to os.environ (write_gate reads os.environ).
    Never overrides an already-set variable; never prints anything."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[len("export "):].strip()
                key, sep, value = line.partition("=")
                if not sep:
                    continue
                key = key.strip()
                if key and key not in os.environ:
                    os.environ[key] = value.strip()
    except FileNotFoundError:
        pass


def _pin_from_item(item: dict) -> dict:
    info = {}
    try:
        info = json.loads((item.get("call") or {}).get("info") or "{}")
    except ValueError:
        info = {}
    pd = info.get("pinterestData") or {}
    media = info.get("media") or []
    return {
        "board_id": pd.get("boardId"),
        "title": pd.get("pinTitle") or item.get("title"),
        "description": info.get("text"),
        "link": pd.get("pinLink"),
        "image_url": media[0] if media else None,
    }


def _when(item: dict) -> str:
    return str(item.get("when_local") or "")


def _select(items: list, args) -> list:
    ready = [i for i in items if str(i.get("status")) == "READY"]
    if args.offer:
        wanted = set(args.offer)
        return [i for i in sorted(ready, key=_when) if i.get("offer_id") in wanted]
    if args.all:
        return sorted(ready, key=_when)
    n = args.next if args.next and args.next > 0 else 1
    return sorted(ready, key=_when)[:n]


def _write_queue_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".pinterest_queue.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Publish ready Pinterest pins (direct API v5).")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--next", type=int, help="post the next N READY pins by schedule (default N=1)")
    g.add_argument("--offer", action="append", help="post only these offer_id(s); repeatable")
    g.add_argument("--all", action="store_true", help="post every READY pin")
    g.add_argument("--check", action="store_true", help="validate every READY pin (dry run all)")
    ap.add_argument("--queue", default=str(DEFAULT_QUEUE))
    ap.add_argument("--ledger", default=str(pp.DEFAULT_LEDGER))
    ap.add_argument("--live", action="store_true", help="perform a real publish (gated)")
    ap.add_argument("--confirm-live", action="store_true", help="required together with --live")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    queue_path = Path(args.queue)
    try:
        data = json.loads(queue_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: queue not found: {queue_path}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"ERROR: queue is not valid JSON: {e}", file=sys.stderr)
        return 2

    _load_env_into_environ()

    items = data.get("items") or []
    if args.check:
        selected = [i for i in items if str(i.get("status")) == "READY"]
    else:
        selected = _select(items, args)

    if args.live and not args.confirm_live:
        print("REFUSED: --live requires --confirm-live (live Pinterest publishing is gated).",
              file=sys.stderr)
        return 2

    if args.live:
        missing = []
        if not pp._env_true(pp.LIVE_ENV):
            missing.append(f"{pp.LIVE_ENV}=true")
        try:
            pp._token()
        except Exception:
            missing.append(f"{pp.TOKEN_ENV} set")
        if missing:
            print("REFUSED: live publish needs " + " and ".join(missing) + " in .env; "
                  "nothing was posted.", file=sys.stderr)
            return 2

    dry_run = not args.live
    gate = None
    if not dry_run:
        from channels.write_gate import check_platform_write
        gate = check_platform_write("pinterest", "post")

    results = []
    changed = False
    for item in selected:
        offer_id = item.get("offer_id")
        res = pp.post_pin(
            _pin_from_item(item), offer_id=offer_id, dry_run=dry_run,
            ledger_path=Path(args.ledger), gate=gate,
        )
        res = dict(res)
        res["offer_id"] = offer_id
        res["title"] = item.get("title")
        results.append(res)
        if (not dry_run) and res.get("status") == "PUBLISHED":
            item["status"] = "PUBLISHED"
            item["pinterest_pin_id"] = res.get("pin_id")
            item["pinterest_pin_url"] = res.get("url")
            item["published_at"] = res.get("published_at") or datetime.now(timezone.utc).isoformat()
            changed = True

    if changed:
        data["items"] = items
        _write_queue_atomic(queue_path, data)

    summary = {
        "mode": "live" if not dry_run else "dry-run",
        "selected": len(selected),
        "published": sum(1 for r in results if r.get("status") == "PUBLISHED"),
        "already_published": sum(1 for r in results if r.get("status") == "ALREADY_PUBLISHED"),
        "dry_run": sum(1 for r in results if r.get("status") == "DRY_RUN"),
        "blocked": sum(1 for r in results if r.get("status") == "BLOCKED"),
        "failed": sum(1 for r in results if r.get("status") == "FAILED"),
    }

    if args.json:
        # ASCII-safe so a Windows cp1252 console/pipe can always read it back.
        print(json.dumps({"summary": summary, "results": results}, ensure_ascii=True, indent=2))
    else:
        print(f"MODE {summary['mode']} | selected {summary['selected']} | "
              f"published {summary['published']} | already {summary['already_published']} | "
              f"dry-run {summary['dry_run']} | blocked {summary['blocked']} | failed {summary['failed']}")
        for r in results:
            detail = r.get("pin_id") or r.get("reason") or r.get("error") or ""
            print(f"  [{r.get('status')}] {r.get('offer_id')} {r.get('title') or ''} {detail}".rstrip())

    if summary["failed"]:
        return 1
    if not dry_run and (summary["blocked"] or summary["published"] == 0 and summary["already_published"] == 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
