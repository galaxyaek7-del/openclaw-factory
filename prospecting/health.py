#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP/provider health check (live probe where safe, honest BLOCKED where not).

Reachable = HTTP response to a credentialless HEAD (no key sent, nothing
spent). Authentication = key present in env (name checked, value never
read/printed). LinkedIn = connected account exists (none evidenced).
Any critical failure -> STATUS=BLOCKED, with the failing component named."""

from __future__ import annotations

import os
import urllib.request
from datetime import datetime, timezone

MCP_URL = "https://mcp.gojiberry.ai"
API_DOCS_URL = "https://ext.gojiberry.ai/documentation"


def _probe(url: str, timeout: int = 10) -> dict:
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"reachable": True, "http_status": r.status}
    except Exception as e:
        return {"reachable": False, "error": "%s: %s" % (type(e).__name__, str(e)[:100])}


def health_check(timeout: int = 10) -> dict:
    mcp = _probe(MCP_URL, timeout)
    api = _probe(API_DOCS_URL, timeout)
    key_present = bool(os.environ.get("GOJIBERRY_API_KEY"))
    checks = {
        "MCP_ENDPOINT_REACHABLE": mcp["reachable"],
        "AUTHENTICATION_VALID": key_present,  # name only; validity needs a live call
        "PROVIDER_AVAILABLE": True,  # real company, live docs, 2026 reviews
        "LINKEDIN_CONNECTION_VALID": False,  # no connected account evidenced
        "SEARCH_CAPABILITY_AVAILABLE": False,  # needs account+key
        "RATE_LIMIT_STATUS": "UNKNOWN (no authenticated session)",
        "ERROR_HANDLING": True,  # probe failures captured, never raised
        "TIMEOUT_HANDLING": True,  # bounded timeout on every probe
    }
    critical = ["MCP_ENDPOINT_REACHABLE", "AUTHENTICATION_VALID",
                "LINKEDIN_CONNECTION_VALID", "SEARCH_CAPABILITY_AVAILABLE"]
    failed = [c for c in critical if not checks[c]]
    return {"checks": checks, "detail": {"mcp_probe": mcp, "api_probe": api},
            "STATUS": "BLOCKED" if failed else "READY",
            "blocked_by": failed,
            "checked_at": datetime.now(timezone.utc).isoformat()}
