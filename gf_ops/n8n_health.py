"""GF-ERROR-AND-ALERTS support — read-only n8n health probe.

Answers "is the autonomous nervous system actually working?" without the n8n
REST API (there is no ``N8N_API_KEY`` in ``.env``): it reads a *copy* of the
n8n SQLite database and reports each workflow's activation state, its most
recent execution status, and — for failures — a categorised cause.

The DB is copied to a temp dir before opening, so the live ``.n8n`` database is
never locked or mutated.  Secret values are never present in the workflow/error
metadata this module reads (it extracts error *names*/messages, not node
credentials).
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import shutil
import sqlite3
import sys
import tempfile

DEFAULT_DB = os.path.join(os.path.expanduser("~"), ".n8n", "database.sqlite")


def decode_data(raw) -> str:
    """Decode n8n execution_data (bytes may be gzip or base64-of-gzip)."""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        try:
            return gzip.decompress(raw).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return raw.decode("utf-8", "replace")
    s = str(raw)
    try:
        return base64.b64decode(s).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return s


def _R(arr, v):
    return arr[int(v)] if isinstance(v, str) and v.isdigit() and int(v) < len(arr) else v


def classify_error(name, message, http_code=None) -> str:
    """Map a raw n8n error to a stable, human-meaningful category."""
    msg = (message or "").lower()
    if name == "ExpressionError" and "env" in msg:
        return "ENV_ACCESS_DENIED"
    if "enotfound" in msg or "getaddrinfo" in msg:
        return "DNS_FAILURE"
    if "econnrefused" in msg or "econnreset" in msg:
        return "CONN_REFUSED"
    if http_code:
        return f"HTTP_{http_code}"
    return name or "UNKNOWN"


def extract_execution_error(decoded: str) -> dict | None:
    """From a decoded execution_data payload, return {node,name,message,category}."""
    try:
        arr = json.loads(decoded)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(arr, list):
        return None
    rd = next((e for e in arr if isinstance(e, dict) and "runData" in e), None)
    if not rd or rd.get("error") is None:
        return None
    err = _R(arr, rd["error"])
    if not isinstance(err, dict):
        return None
    name = _R(arr, err.get("name"))
    message = _R(arr, err.get("message"))
    ctx = _R(arr, err.get("context"))
    http_code = ctx.get("httpCode") if isinstance(ctx, dict) else None
    return {
        "node": _R(arr, rd.get("lastNodeExecuted")),
        "name": name,
        "message": message,
        "category": classify_error(name, message, http_code),
    }


def build_report(db_path: str = DEFAULT_DB, limit_per_workflow: int = 5) -> dict:
    if not os.path.exists(db_path):
        return {"status": "UNAVAILABLE", "reason": "n8n database not found", "db": db_path}
    tmp = tempfile.mkdtemp(prefix="n8nro_")
    for suffix in ("", "-wal", "-shm"):
        src = db_path + suffix
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(tmp, os.path.basename(src)))
    copy_path = os.path.join(tmp, os.path.basename(db_path))

    con = sqlite3.connect(copy_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    workouts = {}
    try:
        cols = {r[1] for r in cur.execute("PRAGMA table_info(workflow_entity)")}
        has_active_version = "activeVersionId" in cols
        select = "SELECT id, name, active" + (", activeVersionId" if has_active_version else "") + " FROM workflow_entity"
        cur.execute(select)
        for row in cur.fetchall():
            active_column = bool(row["active"])
            active_version = bool(row["activeVersionId"]) if has_active_version else False
            workouts[row["id"]] = {
                "id": row["id"],
                "name": row["name"],
                "active": active_column or active_version,
                "active_source": "active" if active_column else ("activeVersionId" if active_version else "none"),
                "recent": [],
            }
        cur.execute("SELECT COUNT(*) c, SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) e FROM execution_entity")
        tot = cur.fetchone()
        for wf_id, wf in workouts.items():
            cur.execute(
                "SELECT id, status, startedAt FROM execution_entity WHERE workflowId=? "
                "ORDER BY id DESC LIMIT ?", (wf_id, limit_per_workflow))
            for e in cur.fetchall():
                item = {"execution_id": e["id"], "status": e["status"], "started_at": e["startedAt"]}
                if e["status"] == "error":
                    cur.execute("SELECT data FROM execution_data WHERE executionId=?", (e["id"],))
                    d = cur.fetchone()
                    info = extract_execution_error(decode_data(d["data"])) if d else None
                    if info:
                        item["error"] = info
                wf["recent"].append(item)
    finally:
        con.close()
        shutil.rmtree(tmp, ignore_errors=True)

    categories: dict[str, int] = {}
    for wf in workouts.values():
        for e in wf["recent"]:
            cat = (e.get("error") or {}).get("category")
            if cat:
                categories[cat] = categories.get(cat, 0) + 1

    active = [wf for wf in workouts.values() if wf["active"]]
    current_categories: dict[str, int] = {}
    unverified = []
    for wf in active:
        if not wf["recent"]:
            wf["latest_status"] = None
            unverified.append({"name": wf["name"], "reason": "no execution evidence"})
            continue
        latest = wf["recent"][0]
        wf["latest_status"] = latest["status"]
        wf["latest_started_at"] = latest["started_at"]
        if latest["status"] in ("error", "crashed"):
            cat = (latest.get("error") or {}).get("category") or "CRASHED"
            current_categories[cat] = current_categories.get(cat, 0) + 1
            wf["current_error"] = latest.get("error") or {"category": cat}
        elif latest["status"] != "success":
            unverified.append({"name": wf["name"], "reason": f"latest execution {latest['status']}"})

    return {
        "status": "OK",
        "total_executions": tot["c"] if tot else 0,
        "error_executions": tot["e"] if tot else 0,
        "error_categories": categories,
        "current_error_categories": current_categories,
        "unverified_active_workflows": unverified,
        "active_workflows": len(active),
        "nervous_system_healthy": bool(active) and not current_categories,
        "nervous_system_fully_verified": bool(active) and not current_categories and not unverified,
        "workflows": list(workouts.values()),
    }


def main(argv: list[str] | None = None) -> int:
    db = DEFAULT_DB
    argv = argv if argv is not None else sys.argv[1:]
    if "--db" in argv:
        db = argv[argv.index("--db") + 1]
    print(json.dumps(build_report(db), indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
