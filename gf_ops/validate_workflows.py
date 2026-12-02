"""Validate the GF-OPS n8n workflow definitions against the installed n8n.

This is the "validation passed" gate from the Cycle 97 activation plan. It does
NOT import or activate anything — it statically checks that a definition is
compatible with the running n8n (2.25.7 / n8n-nodes-base 2.25.2) and obeys the
read-only contract.

Checks per workflow:
  * parses as JSON with the required top-level keys;
  * every node type is known and its typeVersion is supported by the installed
    node package (versions read from n8n-nodes-base, 2026-10-17);
  * no ``$env`` expression anywhere (the whole point of the GF-OPS design is to
    avoid n8n env access entirely);
  * no write-capable node type (this set is read-only by design);
  * Execute Command nodes use the fixed ``python -m gf_ops.*`` command and no
    shell chaining beyond ``&&``;
  * connections only reference nodes that exist;
  * no secret-looking strings are embedded.
"""

from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF_DIR = os.path.join(ROOT, "n8n_workflows")

# Versions supported by the installed n8n-nodes-base 2.25.2 (inspected 2026-10-17).
SUPPORTED_VERSIONS = {
    "n8n-nodes-base.scheduleTrigger": {1, 1.1, 1.2, 1.3},
    "n8n-nodes-base.webhook": {1, 1.1, 2, 2.1},
    "n8n-nodes-base.executeCommand": {1},
    "n8n-nodes-base.errorTrigger": {1},
}
# Node types that can mutate external state; GF-OPS must never use them.
WRITE_NODE_TYPES = {
    "n8n-nodes-base.httpRequest", "n8n-nodes-base.telegram", "n8n-nodes-base.gumroad",
    "n8n-nodes-base.emailSend", "n8n-nodes-base.slack", "n8n-nodes-base.googleDrive",
    "n8n-nodes-base.postgres", "n8n-nodes-base.mySql",
}
REQUIRED_TOP_LEVEL = {"name", "nodes", "connections", "meta"}
# A definition with one of these statuses is kept for reference only and is not
# part of the "ready to activate" set (Cycle 97: the GF-* set was superseded by
# the factory_loop.js ops tick, see meta.gf_note).
RETIRED_STATUSES = {"SUPERSEDED_BY_FACTORY_LOOP_TICK", "SUPERSEDED", "RETIRED"}
_CMD_OK = re.compile(r"^cd /d C:\\openclaw-dasgboard && python -m gf_ops\.[a-z_]+( .*)?$")
_SECRET_RE = re.compile(r"(pdl_live_\w+|bot\d+:[A-Za-z0-9_-]{20,}|access_token=[^&\s\"']+|\b[A-Za-z0-9]{40,}\b)")


def validate_definition(path: str) -> dict:
    errors: list[str] = []
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
            wf = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        return {"file": os.path.basename(path), "definition": False, "valid": False,
                "errors": [f"unparseable: {exc}"]}

    missing = REQUIRED_TOP_LEVEL - set(wf)
    if missing:
        errors.append(f"missing top-level keys: {sorted(missing)}")

    nodes = wf.get("nodes", [])
    if "$env" in json.dumps(nodes):
        errors.append("uses $env in a node (must not, by design)")
    if _SECRET_RE.search(raw):
        errors.append("embeds a secret-looking string")
    names = {n.get("name") for n in nodes}
    for n in nodes:
        t = n.get("type")
        v = n.get("typeVersion")
        if t in WRITE_NODE_TYPES:
            errors.append(f"node {n.get('name')!r}: write-capable type {t} not allowed")
        if t not in SUPPORTED_VERSIONS:
            errors.append(f"node {n.get('name')!r}: unsupported type {t}")
            continue
        if v not in SUPPORTED_VERSIONS[t]:
            errors.append(f"node {n.get('name')!r}: unsupported typeVersion {v} for {t}")
        if t == "n8n-nodes-base.executeCommand":
            cmd = (n.get("parameters") or {}).get("command", "")
            if not _CMD_OK.match(cmd):
                errors.append(f"node {n.get('name')!r}: unexpected command {cmd!r}")
            if any(x in cmd for x in (";", "|", ">", "<", "`", "$(")):
                errors.append(f"node {n.get('name')!r}: command uses shell metacharacters")

    for src, spec in (wf.get("connections") or {}).items():
        if src not in names:
            errors.append(f"connection from unknown node {src!r}")
        for group in spec.get("main", []):
            for link in group:
                if link.get("node") not in names:
                    errors.append(f"connection to unknown node {link.get('node')!r}")

    status = (wf.get("meta") or {}).get("gf_status", "UNKNOWN")
    return {"file": os.path.basename(path), "name": wf.get("name"),
            "status": status, "retired": status in RETIRED_STATUSES,
            "definition": not (missing or not nodes), "valid": not errors,
            "node_count": len(nodes), "errors": errors}


def validate_all(wf_dir: str = WF_DIR) -> dict:
    results = []
    for fn in sorted(os.listdir(wf_dir)):
        if fn.startswith("GF-") and fn.endswith(".json"):
            results.append(validate_definition(os.path.join(wf_dir, fn)))
    ready = [r for r in results if not r["retired"]]
    retired = [r for r in results if r["retired"]]
    return {"workflows": results,
            "all_valid": all(r["valid"] for r in results) and bool(results),
            "count": len(results), "ready_count": len(ready), "retired_count": len(retired)}


def main(argv: list[str] | None = None) -> int:
    report = validate_all()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["all_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
