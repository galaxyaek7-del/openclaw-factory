#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Factory Change Queue (V70, Tier-1 safe) -- now a real, durable task queue.

Three tiers (V70 s23):

- TIER_1_AUTO: whitelisted read-only/record/report actions the factory may
  run itself: drift_snapshot, health_check, consistency_check,
  test_run (local pytest, bounded), report_render.
- TIER_2_PREPARE: changes needing extra verification first -- prepared
  (proposal + impact note) but NEVER applied by this module.
- TIER_3_FOUNDER_GATE: money, permissions, sensitive external publish,
  legal/financial commitments, strategy -- merged into founder packets,
  never executed.

The queue is append-only JSONL. Every state change is a new event line with
the same ``id``; ``list_queue()`` folds the events into the current task view.
That gives the factory durable memory, restart recovery and duplicate
prevention without rewriting or deleting a previous line.

2026-12-15: the module existed and was tested, but nothing drained it and it
never persisted EXECUTED/FAILED. ``run_tier1()`` now:

  * selects runnable TIER_1 tasks by explicit priority, then age;
  * executes only the fixed whitelist below (never a caller-supplied command);
  * verifies the executor's real output (shape, file existence, sha256);
  * records RUNNING -> DONE, or RUNNING -> RETRY/FAILED with bounded backoff;
  * never runs a DONE task twice and deduplicates by idempotency key.

It still makes no external calls, changes no platform, and deletes nothing.
"""
import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

_FACTORY_ROOT = os.path.dirname(os.path.abspath(__file__))
QUEUE_PATH = os.environ.get(
    "GF_FACTORY_CHANGE_QUEUE_PATH",
    os.path.join(_FACTORY_ROOT, "data", "factory_change_queue.jsonl"),
)

TIER_1_WHITELIST = {
    "drift_snapshot", "health_check", "consistency_check",
    "test_run", "report_render",
}

# Lower number runs first. These are deliberately fixed policy values, not
# an AI judgement: a broken health signal is more urgent than a report.
ACTION_PRIORITY = {
    "health_check": 10,
    "consistency_check": 20,
    "drift_snapshot": 30,
    "report_render": 40,
    "test_run": 50,
}

DEFAULT_MAX_ATTEMPTS = int(os.environ.get("GF_FACTORY_QUEUE_MAX_ATTEMPTS", "3"))
MAX_ACTIVE_QUEUE = int(os.environ.get("GF_FACTORY_QUEUE_MAX_ACTIVE", "100"))
# A process killed between its RUNNING event and its DONE/RETRY event leaves a
# task stuck forever unless a later tick recovers it. Only a RUNNING row older
# than this is retried; a fresh one may still be executing.
RUNNING_STALE_SECONDS = int(os.environ.get("GF_FACTORY_QUEUE_RUNNING_STALE_SECONDS", "900"))
MAX_RESULT_CHARS = 500


class VerificationError(Exception):
    """The executor returned, but its output did not prove the task happened."""


def classify_change(action, target=""):
    """Classify by explicit policy, never by a model guess."""
    a = str(action).lower()
    t = str(target).lower()
    if a in TIER_1_WHITELIST:
        return "TIER_1_AUTO"
    if any(key in a or key in t for key in (
            "spend", "payment", "publish", "credential", "secret", "contract",
            "legal", "price", "external_post", "account", "strategy")):
        return "TIER_3_FOUNDER_GATE"
    return "TIER_2_PREPARE"


def _now(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _now_iso(now=None):
    return _now(now).isoformat()


def _effective_tier(item):
    """Older records carry tier explicitly; fall back to policy for the rest."""
    tier = item.get("tier")
    if tier:
        return tier
    return classify_change(item.get("action") or "", item.get("target") or "")


def _is_runnable_tier1(item):
    return (
        _effective_tier(item) == "TIER_1_AUTO"
        and item.get("state") in ("QUEUED", "RUNNING", "RETRY")
    )


def _backoff_seconds(attempt):
    """0s after the first failure, then 60s, 120s, ... capped at 1h."""
    if attempt <= 1:
        return 0
    return int(min(60 * (2 ** (attempt - 2)), 3600))


def _legacy_id(entry):
    raw = json.dumps(entry, ensure_ascii=False, sort_keys=True, default=str)
    return "legacy-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _read_events():
    if not os.path.exists(QUEUE_PATH):
        return []
    events = []
    try:
        with open(QUEUE_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if not event.get("id"):
                    event["id"] = _legacy_id(event)
                events.append(event)
    except OSError:
        return []
    return events


def _current_items():
    """Fold the append-only events into one current record per task id."""
    items = {}
    order = []
    for event in _read_events():
        task_id = event["id"]
        if task_id not in items:
            items[task_id] = {}
            order.append(task_id)
        items[task_id].update(event)
    return [items[task_id] for task_id in order]


def list_queue(limit=50):
    """Current view of every task, oldest first. ``limit=None`` returns all."""
    items = _current_items()
    items.sort(key=lambda item: (item.get("created_at") or item.get("at") or "", item["id"]))
    if limit is None:
        return items
    return items[-limit:]


def _find_by_idempotency(idempotency_key):
    if not idempotency_key:
        return None
    matches = [
        item for item in _current_items()
        if item.get("idempotency_key") == idempotency_key
    ]
    if not matches:
        return None
    # Prefer a still-live or already-successful task over an older permanent
    # failure with the same key, so a re-enqueue cannot append a new duplicate
    # on every tick.
    return next(
        (m for m in reversed(matches) if m.get("state") in ("QUEUED", "RUNNING", "RETRY", "DONE")),
        matches[-1],
    )


def _active_count():
    return sum(
        1 for item in _current_items()
        if item.get("state") in ("QUEUED", "RUNNING", "RETRY")
    )


def _append(event):
    os.makedirs(os.path.dirname(QUEUE_PATH) or ".", exist_ok=True)
    line = json.dumps({"at": _now_iso(), **event}, ensure_ascii=False) + "\n"
    with open(QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def enqueue(action, target="", detail="", proposer="factory_gap_engine",
            idempotency_key=None, priority=None, max_attempts=None, owner=None):
    """Append a QUEUED task, or return the existing task for this key.

    A duplicate idempotency key is never queued twice while it is active, and
    a DONE key is returned as-is rather than re-executed. TIER_2/TIER_3 tasks
    are recorded but can never be selected by ``run_tier1()``.
    """
    action = str(action)
    target = str(target or "")
    tier = classify_change(action, target)

    existing = _find_by_idempotency(idempotency_key)
    if existing is not None and existing.get("state") in ("QUEUED", "RUNNING", "RETRY", "DONE"):
        result = dict(existing)
        result["deduplicated"] = True
        return result

    if _active_count() >= MAX_ACTIVE_QUEUE:
        raise RuntimeError("task queue is full (%d active)" % MAX_ACTIVE_QUEUE)

    now = _now_iso()
    entry = {
        "id": uuid.uuid4().hex[:12],
        "created_at": now,
        "action": action,
        "target": target,
        "detail": detail,
        "proposer": proposer,
        "tier": tier,
        "state": "QUEUED",
        "priority": priority if priority is not None else ACTION_PRIORITY.get(action, 100),
        "attempts": 0,
        "max_attempts": int(max_attempts if max_attempts is not None else DEFAULT_MAX_ATTEMPTS),
        "owner": owner or ("factory_loop" if tier == "TIER_1_AUTO" else "founder"),
        "idempotency_key": idempotency_key,
    }
    _append(entry)
    return entry


def _sanitize(value, depth=0):
    """Keep the evidence useful without letting a large structure bloat the log."""
    if depth >= 3:
        return {"truncated": True}
    if isinstance(value, dict):
        out = {}
        for key, child in list(value.items())[:30]:
            out[str(key)] = _sanitize(child, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return {"count": len(value), "sample": [_sanitize(v, depth + 1) for v in list(value)[:3]]}
    if isinstance(value, str):
        return value[:MAX_RESULT_CHARS]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:MAX_RESULT_CHARS]


def _resolve_artifact(result):
    if not isinstance(result, dict):
        return None
    path = result.get("report_path") or result.get("artifact_path")
    if not path:
        return None
    path = os.path.abspath(str(path))
    if not os.path.isfile(path):
        raise VerificationError("artifact does not exist: %s" % path)
    size = os.path.getsize(path)
    if size <= 0:
        raise VerificationError("artifact is empty: %s" % path)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return {"path": path, "bytes": size, "sha256": digest}


def _verify(action, result):
    """Prove the task really produced the output its action promises."""
    if action == "health_check":
        if not isinstance(result, dict) or len(result) < 8:
            raise VerificationError("health_check did not return 8 dimensions")
        bad = [k for k, v in result.items() if not isinstance(v, dict) or "status" not in v]
        if bad:
            raise VerificationError("health_check dimensions missing status: %s" % bad[:3])
        return None
    if action == "consistency_check":
        if not isinstance(result, list):
            raise VerificationError("consistency_check did not return a list")
        return None
    if action == "drift_snapshot":
        if not isinstance(result, dict):
            raise VerificationError("drift_snapshot did not return a mapping")
        return None
    if action == "test_run":
        if not isinstance(result, dict) or result.get("returncode") != 0:
            raise VerificationError("test_run failed: %r" % (result,))
        return None
    if action == "report_render":
        artifact = _resolve_artifact(result)
        if not artifact:
            raise VerificationError("report_render returned no report_path")
        with open(artifact["path"], encoding="utf-8", errors="replace") as f:
            head = f.read(400)
        if "# FACTORY GAP REPORT" not in head:
            raise VerificationError("report artifact is missing the expected heading")
        return artifact
    raise VerificationError("no verifier for %r" % action)


def _exec_whitelist(action, target):
    if action == "drift_snapshot":
        scripts_dir = os.path.join(_FACTORY_ROOT, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import drift_detector
        return drift_detector.snapshot()
    if action == "health_check":
        import factory_health_vector
        return factory_health_vector.health_vector()
    if action == "consistency_check":
        import canonical_inventory
        return canonical_inventory.detect_view_divergence()
    if action == "test_run":
        # Bounded local pytest over the V70 Tier-1 test files only.
        returncode = subprocess.run(
            [sys.executable, "-m", "pytest",
             "tests/test_experiment_governor.py",
             "tests/test_canonical_inventory.py",
             "tests/test_factory_health_vector.py",
             "tests/test_factory_change_queue.py",
             "tests/test_factory_gap_engine.py", "-q"],
            capture_output=True, text=True, cwd=_FACTORY_ROOT, timeout=300)
        return {"returncode": returncode.returncode, "tail": returncode.stdout[-500:]}
    if action == "report_render":
        import factory_gap_engine
        return factory_gap_engine.run_cycle(write_report=True)
    raise ValueError("not whitelisted: %r" % action)


def _runnable(now):
    now = _now(now)
    runnable = []
    for item in _current_items():
        if _effective_tier(item) != "TIER_1_AUTO":
            continue
        state = item.get("state")
        if state == "QUEUED":
            runnable.append(item)
        elif state == "RUNNING":
            # A hard kill between the RUNNING event and the matching DONE/RETRY
            # event leaves the task stuck forever unless a later tick recovers
            # it. A fresh RUNNING row is left alone: it may still be executing.
            stamp = item.get("started_at") or item.get("at")
            try:
                started = _now(stamp) if stamp else None
            except (TypeError, ValueError):
                started = None
            if started is None or (now - started).total_seconds() >= RUNNING_STALE_SECONDS:
                runnable.append(item)
        elif state == "RETRY":
            next_at = item.get("next_attempt_at")
            try:
                due = _now(next_at) if next_at else now
            except (TypeError, ValueError):
                due = now
            if due <= now:
                runnable.append(item)
    runnable.sort(key=lambda item: (
        int(item.get("priority", 100)),
        item.get("created_at") or item.get("at") or "",
        item["id"],
    ))
    return runnable


def run_tier1(limit=10, executor=None, now=None):
    """Execute at most ``limit`` due TIER_1 tasks and persist every transition.

    ``executor`` is injectable only so tests can simulate a failure without
    touching the real whitelist. Production never passes one.
    """
    now = _now(now)
    results = []
    for entry in _runnable(now)[:max(0, int(limit))]:
        task_id = entry["id"]
        action = entry.get("action")
        attempt = int(entry.get("attempts") or 0) + 1
        max_attempts = int(entry.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
        _append({
            "id": task_id, "state": "RUNNING", "attempt": attempt,
            "attempts": attempt, "started_at": _now_iso(now),
        })
        try:
            if action not in TIER_1_WHITELIST:
                raise ValueError("not whitelisted: %r" % action)
            output = (executor or _exec_whitelist)(action, entry.get("target", ""))
            artifact = _verify(action, output)
            _append({
                "id": task_id,
                "state": "DONE",
                "attempt": attempt,
                "attempts": attempt,
                "finished_at": _now_iso(now),
                "result": _sanitize(output),
                "artifact": artifact,
                "verified": True,
            })
            results.append({
                "id": task_id, "action": action, "state": "EXECUTED",
                "attempt": attempt, "artifact": artifact,
            })
        except Exception as exc:  # a failed task must never take the loop down
            error = "%s: %s" % (type(exc).__name__, str(exc)[:300])
            if attempt < max_attempts:
                next_at = now + timedelta(seconds=_backoff_seconds(attempt))
                _append({
                    "id": task_id,
                    "state": "RETRY",
                    "attempt": attempt,
                    "attempts": attempt,
                    "last_error": error,
                    "finished_at": _now_iso(now),
                    "next_attempt_at": _now_iso(next_at),
                })
                state = "RETRY"
            else:
                _append({
                    "id": task_id,
                    "state": "FAILED",
                    "attempt": attempt,
                    "attempts": attempt,
                    "last_error": error,
                    "finished_at": _now_iso(now),
                })
                state = "FAILED"
            results.append({
                "id": task_id, "action": action, "state": state,
                "attempt": attempt, "error": error,
            })
    return results


def queue_summary():
    items = _current_items()
    counts = {}
    for item in items:
        state = item.get("state", "UNKNOWN")
        counts[state] = counts.get(state, 0) + 1
    active = [i for i in items if _is_runnable_tier1(i)]
    prepared_pending = sum(
        1 for i in items
        if _effective_tier(i) == "TIER_2_PREPARE" and i.get("state") == "QUEUED"
    )
    oldest = None
    if active:
        stamps = [i.get("created_at") or i.get("at") for i in active]
        stamps = [s for s in stamps if s]
        if stamps:
            oldest = min(stamps)
    return {
        "total": len(items),
        "counts": counts,
        "active": len(active),
        "prepared_pending": prepared_pending,
        "oldest_active": oldest,
        "queue_path": QUEUE_PATH,
    }


def enqueue_daily_safe_tasks(now=None):
    """Queue the day's safe evidence tasks exactly once.

    The real gap engine decides whether the consistency check is needed; the
    report and health check are always worth one bounded daily run. Idempotency
    keys make repeated ticks no-ops.
    """
    now = _now(now)
    day = now.astimezone(timezone.utc).date().isoformat()
    report_key = "daily:report_render:%s" % day
    health_key = "daily:health_check:%s" % day
    existing = {item.get("idempotency_key") for item in _current_items()}
    if report_key in existing:
        return []

    gaps = []
    try:
        import factory_gap_engine
        gaps = factory_gap_engine.run_cycle(write_report=False).get("gaps", [])
    except Exception:
        pass

    queued = [
        enqueue("health_check", detail="daily health vector", proposer="factory_loop",
                idempotency_key=health_key, priority=ACTION_PRIORITY["health_check"]),
    ]
    if any(g.get("gap_id") == "G-STAGED-SOURCE" for g in gaps):
        queued.append(enqueue(
            "consistency_check", detail="daily staged-source consistency check",
            proposer="factory_loop",
            idempotency_key="daily:consistency_check:%s" % day,
            priority=ACTION_PRIORITY["consistency_check"],
        ))
    queued.append(enqueue(
        "report_render", detail="daily factory gap report (evidence artifact)",
        proposer="factory_loop", idempotency_key=report_key,
        priority=ACTION_PRIORITY["report_render"],
    ))
    return queued


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="Factory Tier-1 task queue")
    parser.add_argument("--once", action="store_true", help="enqueue daily safe tasks and drain")
    parser.add_argument("--status", action="store_true", help="print the queue view")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--queue", default=None, help="override queue path (tests)")
    args = parser.parse_args(argv)

    global QUEUE_PATH
    if args.queue:
        QUEUE_PATH = os.path.abspath(args.queue)

    if args.status:
        print(json.dumps(queue_summary(), ensure_ascii=False))
        return 0

    enqueued = enqueue_daily_safe_tasks()
    results = run_tier1(limit=args.limit)
    summary = queue_summary()
    if results:
        action = "ran"
    elif enqueued:
        action = "enqueued"
    else:
        action = "none"
    detail = "%d task(s) executed; %d enqueued; queue %s" % (
        len(results), len(enqueued), summary.get("counts"))
    print(json.dumps({
        "action": action,
        "detail": detail,
        "executed": results,
        "enqueued": [e.get("id") for e in enqueued if not e.get("deduplicated")],
        "queue": summary,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
