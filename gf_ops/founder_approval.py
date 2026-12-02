"""GF-FOUNDER-APPROVAL-QUEUE — durable, scope-limited human approval queue.

Every externally-visible action this factory might want to take (attach a file,
publish a draft, post to a subreddit, reprice, rotate a key) is recorded here as
ONE item describing exactly one action against exactly one target, with the
change, reason, expected effect, risk, validation plan and rollback.  Nothing in
this module executes an action — it only *records* and *tracks* the request.

Safety properties:
* append-only JSONL (``data/founder_approvals.jsonl``); history is never rewrit;
* a status change must name the exact ``item_id`` — there is no wildcard and no
  "approve all", so a general "automate" instruction can never be read as
  authorization for a specific action;
* items are validated to contain no secret-looking strings before they are
  written.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, "data", "founder_approvals.jsonl")

VALID_STATUS = {"PENDING", "APPROVED", "REJECTED", "DONE"}
REQUIRED_FIELDS = ("action", "target", "change", "reason", "expected_effect",
                   "risk", "validation_plan", "rollback")

_SECRET_RE = re.compile(r"(pdl_live_\w+|bot\d+:[A-Za-z0-9_-]{20,}|access_token=\S+|\b[A-Za-z0-9]{40,}\b)")


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _item_id(action: str, target: str, created_at: str) -> str:
    h = hashlib.sha256(f"{action}|{target}|{created_at}".encode("utf-8")).hexdigest()
    return h[:12]


def validate_item(item: dict) -> None:
    missing = [f for f in REQUIRED_FIELDS if not str(item.get(f) or "").strip()]
    if missing:
        raise ValueError(f"approval item missing required field(s): {', '.join(missing)}")
    blob = json.dumps(item, ensure_ascii=False)
    if _SECRET_RE.search(blob):
        raise ValueError("approval item appears to contain a secret; refusing to store it")


def add_item(*, action: str, target: str, change: str, reason: str, expected_effect: str,
             risk: str, validation_plan: str, rollback: str, store: str = STORE) -> dict:
    created = _now()
    item = {
        "item_id": _item_id(action, target, created),
        "created_at": created,
        "status": "PENDING",
        "status_updated_at": None,
        "action": action,
        "target": target,
        "change": change,
        "reason": reason,
        "expected_effect": expected_effect,
        "risk": risk,
        "validation_plan": validation_plan,
        "rollback": rollback,
    }
    validate_item(item)
    os.makedirs(os.path.dirname(store), exist_ok=True)
    with open(store, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return item


def list_items(store: str = STORE) -> list[dict]:
    if not os.path.exists(store):
        return []
    out = []
    with open(store, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def latest_by_id(store: str = STORE) -> dict:
    """Collapse the append-only log to the current state of each item."""
    state: dict[str, dict] = {}
    for rec in list_items(store):
        iid = rec.get("item_id")
        if not iid:
            continue
        if iid not in state:
            state[iid] = rec
        else:
            state[iid].update({k: v for k, v in rec.items() if k in ("status", "status_updated_at")})
    return state


def pending(store: str = STORE) -> list[dict]:
    return [i for i in latest_by_id(store).values() if i.get("status") == "PENDING"]


def set_status(item_id: str, status: str, store: str = STORE) -> dict:
    """Append a status-transition record for one exact item. No wildcard."""
    status = status.upper()
    if status not in VALID_STATUS - {"PENDING"}:
        raise ValueError(f"invalid status {status!r}")
    state = latest_by_id(store)
    if item_id not in state:
        raise KeyError(f"unknown item_id {item_id!r}")
    rec = {"item_id": item_id, "status": status, "status_updated_at": _now()}
    with open(store, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] == "pending":
        print(json.dumps(pending(), indent=2, ensure_ascii=False))
    else:
        print(json.dumps(list(latest_by_id().values()), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
