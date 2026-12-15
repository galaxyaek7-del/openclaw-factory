#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily research-only run of the Scout -> QA chain while new products are frozen (2026-11-06).

The product chain is frozen with the rest of production, so Scout and QA produced no new evidence for days and their
KPIs (data/agent_tasks.jsonl, scripts/agent_kpis.py) could not show whether the v2 Scout prompt keeps working. This runs
the research chain (scripts/run_research_chain.js): today's sensed trends -> brief -> QA review. It never builds or publishes
anything (its last step is a protected stub), costs cents, and runs at most once a day (a failed attempt may be retried
up to 3 times a day, never a success twice; a tick with no trends yet does not count as an attempt). Loop step contract:
prints one JSON line {action, detail}.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "research_chain_state.json"
OPPORTUNITIES = ROOT / "OPPORTUNITIES.md"
MAX_ATTEMPTS = 3
# Same shape lib/research_chain.js todaysTrends() reads: "- [YYYY-MM-DDTHH:MM..] topic — gate"
TREND_LINE = re.compile(r"^- \[(\d{4}-\d{2}-\d{2})T[^\]]*\] (.+?) — ", re.M)


def has_trends(today, path=OPPORTUNITIES):
    """True when today's Sensing run already wrote at least one trend.

    2026-11-29: the loop ticks every ~10 min and starts long before the Sensing
    engine appends the day's trends. Without this precondition a tick at 00:10
    spent all 3 daily attempts on an empty input ("trends 0"), and the chain was
    locked out for the rest of the day even after real trends arrived.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return False
    return any(m.group(1) == today for m in TREND_LINE.finditer(text))


def decide(state, today):
    """-> 'run' or a reason to skip."""
    if state.get("day") != today:
        return "run"
    if state.get("ok"):
        return "already succeeded today"
    return "run" if state.get("attempts", 0) < MAX_ATTEMPTS else f"{MAX_ATTEMPTS} attempts used today"


def summarize(stdout):
    """Reads the runner's JSON (it prints one pretty JSON document). -> (ok, detail)."""
    try:
        d = json.loads(stdout[stdout.index("{"):])
    except (ValueError, TypeError):
        return False, "runner printed no JSON"
    brief, qa = d.get("brief"), d.get("qa")
    if d.get("status") == "completed" or (brief and qa):
        return True, f"brief '{str((brief or {}).get('title'))[:60]}' ${(brief or {}).get('price')}; QA {(qa or {}).get('verdict')}"
    return bool(d.get("status") in ("stopped", "done")), f"chain {d.get('status')}; trends {d.get('trends_used')}; brief {'yes' if brief else 'none'}; QA {(qa or {}).get('verdict')}"


def run_once(now=None, state_path=STATE, runner=None, trends_fn=None):
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    why = decide(state, today)
    if why != "run":
        return {"action": "none", "detail": why}
    # A run with no input is not an attempt: waiting for the day's trends must
    # not burn the retry budget (see has_trends docstring).
    if not (trends_fn or has_trends)(today):
        return {"action": "none", "detail": "no trends sensed for today yet; waiting, attempt not used"}
    if runner is None:
        def runner():
            return subprocess.run(["node", str(ROOT / "scripts" / "run_research_chain.js"), today], cwd=str(ROOT), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
    try:
        ok, detail = summarize(runner())
    except Exception as e:  # noqa: BLE001 reported to the loop, never thrown
        ok, detail = False, f"{type(e).__name__}"
    attempts = (state.get("attempts", 0) if state.get("day") == today else 0) + 1
    Path(state_path).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(state_path) + ".tmp")
    tmp.write_text(json.dumps({"day": today, "ok": ok, "attempts": attempts, "detail": detail}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, state_path)
    return {"action": "ran" if ok else "failed", "detail": detail}


def main():
    try:
        result = run_once()
    except Exception as e:  # noqa: BLE001  the loop parses stdout as JSON: a crash must still answer
        result = {"action": "failed", "detail": f"research chain crashed: {type(e).__name__}: {e}"[:300]}
    # The loop parses stdout; on Windows the console encoding is not UTF-8, and a
    # non-breaking hyphen in a brief title (U+2011) crashed this write with
    # UnicodeEncodeError, leaving the loop with truncated JSON. ASCII-escaped JSON
    # is valid JSON and decodes back to the same text.
    sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
