#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One bounded factory-loop step for the persistent Tier-1 task queue.

    python scripts/tier1_queue_tick.py --once [--limit 2]

Reads and writes only data/factory_change_queue.jsonl. The queue itself
enforces the read-only/report whitelist; no platform, payment or publish
action can enter this path. Prints exactly one JSON line for
factory_loop.js's runOnceScript().
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import factory_change_queue as queue  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--limit", type=int, default=2)
    args = parser.parse_args(argv)
    try:
        enqueued = queue.enqueue_daily_safe_tasks()
        results = queue.run_tier1(limit=args.limit)
        summary = queue.queue_summary()
        if results:
            action = "ran"
        elif enqueued:
            action = "enqueued"
        else:
            action = "none"
        print(json.dumps({
            "action": action,
            "detail": "%d task(s) executed; %d enqueued; queue %s" % (
                len(results), len([e for e in enqueued if not e.get("deduplicated")]),
                summary.get("counts")),
            "executed": results,
            "queue": summary,
        }, ensure_ascii=False))
        return 0
    except Exception as exc:  # a queue error must not take the tick down
        print(json.dumps({
            "action": "failed",
            "detail": "%s: %s" % (type(exc).__name__, str(exc)[:300]),
        }, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
