"""Galaxy Forge — direct Pinterest publishing (Pinterest API v5).

A reliable, self-contained alternative to the Metricool MCP review flow for
turning the ready pin queue into real Pinterest posts. It posts DIRECTLY to
`POST https://api.pinterest.com/v5/pins` with a Pinterest access token, so it
does not depend on any MCP connector being present in the session.

Safety contract (mirrors the channel arms):
  * dry_run is the default: validation and body-shape only, ZERO network I/O.
  * live posting needs BOTH the platform write gate (channels/write_gate.py)
    AND the per-channel flag PINTEREST_LIVE_PUBLISH=true. Enabling the factory
    live-publish flag alone never enables Pinterest.
  * idempotent: a (offer_id, board_id) already recorded SUCCESS in the ledger
    is skipped, so a retried run never double-posts.
  * the access token is read from the environment / `.env` and is NEVER logged
    or written to the ledger.
  * fail-closed: validation errors, a missing token, a denied gate, or a
    non-retryable HTTP status all return a failure and post nothing.

Nothing here makes a network call unless post_pin(dry_run=False) is called with
both gates open.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER = ROOT / "data" / "pinterest_publish_ledger.jsonl"

API_URL = "https://api.pinterest.com/v5/pins"
TOKEN_ENV = "PINTEREST_ACCESS_TOKEN"
LIVE_ENV = "PINTEREST_LIVE_PUBLISH"

TITLE_MAX, DESC_MAX = 100, 500
_BOARD = re.compile(r"^\d{10,20}$")  # Pinterest board ids are long numeric strings
_TRUE = ("1", "true", "yes", "on")

# (http_status, parsed_body_or_text)
HttpFn = Callable[[str, str, dict], Tuple[int, object]]


class ConfigError(Exception):
    """Raised when Pinterest credentials are missing."""


class PinValidationError(ValueError):
    """Raised when a pin payload cannot be published as-is."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_true(name: str) -> bool:
    """True if `name` is set to a truthy value in the process env or `.env`."""
    import os
    if str(os.environ.get(name, "")).strip().lower() in _TRUE:
        return True
    try:
        from channels.env_config import read_env_value, DEFAULT_ENV_PATH
        return str(read_env_value(name, DEFAULT_ENV_PATH)).strip().lower() in _TRUE
    except Exception:
        return False


def _token() -> str:
    from channels.env_config import read_env_value, DEFAULT_ENV_PATH
    tok = str(read_env_value(TOKEN_ENV, DEFAULT_ENV_PATH) or "").strip()
    if not tok:
        raise ConfigError(f"{TOKEN_ENV} is not configured")
    return tok


def validate_pin(pin: dict) -> dict:
    """Return a normalized pin, or raise PinValidationError listing every
    problem at once (never a partial/corrupt post)."""
    board = str(pin.get("board_id") or "").strip()
    title = str(pin.get("title") or "").strip()
    desc = str(pin.get("description") or "").strip()
    link = str(pin.get("link") or "").strip()
    image = str(pin.get("image_url") or "").strip()

    problems = []
    if not _BOARD.match(board):
        problems.append("board_id must be 10-20 digits")
    if not title:
        problems.append("title is required")
    elif len(title) > TITLE_MAX:
        problems.append(f"title exceeds {TITLE_MAX} chars ({len(title)})")
    if not desc:
        problems.append("description is required")
    elif len(desc) > DESC_MAX:
        problems.append(f"description exceeds {DESC_MAX} chars ({len(desc)})")
    if not link.startswith("https://"):
        problems.append("link must be an https:// URL")
    if not image.startswith("https://"):
        problems.append("image_url must be an https:// URL")
    if problems:
        raise PinValidationError("; ".join(problems))
    return {"board_id": board, "title": title, "description": desc,
            "link": link, "image_url": image}


def build_body(norm: dict) -> dict:
    """The exact Pinterest v5 pin body. No guessed fields."""
    return {
        "board_id": norm["board_id"],
        "title": norm["title"],
        "description": norm["description"],
        "link": norm["link"],
        "media_source": {"source_type": "image_url", "url": norm["image_url"]},
    }


def read_ledger(path: Path = DEFAULT_LEDGER) -> list:
    rows = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return rows


def _record(path: Path, **row) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def already_published(offer_id: Optional[str], board_id, path: Path = DEFAULT_LEDGER) -> bool:
    if not offer_id:
        return False
    for row in read_ledger(path):
        if (row.get("event_type") == "pin_attempt"
                and row.get("status") == "SUCCESS"
                and str(row.get("offer_id")) == str(offer_id)
                and str(row.get("board_id")) == str(board_id)):
            return True
    return False


def _default_http(url: str, token: str, body: dict) -> Tuple[int, object]:
    import urllib.request
    import urllib.error
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "GalaxyForge-Pinterest/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "ignore")
            try:
                return r.status, json.loads(raw)
            except ValueError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore") if hasattr(e, "read") else ""
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw
    except Exception as e:  # network/DNS/timeout -> status 0, retryable
        return 0, type(e).__name__


def post_pin(pin: dict, *, offer_id: Optional[str] = None, dry_run: bool = True,
             http: Optional[HttpFn] = None, ledger_path: Path = DEFAULT_LEDGER,
             gate=None, token: Optional[str] = None, max_retries: int = 3,
             sleep=time.sleep) -> dict:
    """Validate and (only when every gate is open) publish one pin.

    Returns a dict with at least: ok, status, dry_run. Statuses:
      DRY_RUN | ALREADY_PUBLISHED | BLOCKED | PUBLISHED | FAILED.
    Never raises for a misconfigured/denied/unreachable platform."""
    try:
        norm = validate_pin(pin)
    except PinValidationError as e:
        return {"ok": False, "status": "FAILED", "reason": f"invalid pin: {e}",
                "dry_run": dry_run}

    if already_published(offer_id, norm["board_id"], ledger_path):
        return {"ok": True, "status": "ALREADY_PUBLISHED", "dry_run": dry_run,
                "offer_id": offer_id, "board_id": norm["board_id"]}

    if dry_run:
        return {"ok": True, "status": "DRY_RUN", "dry_run": True,
                "offer_id": offer_id, "body": build_body(norm)}

    if not _env_true(LIVE_ENV):
        return {"ok": False, "status": "BLOCKED",
                "reason": f"{LIVE_ENV} is not true", "dry_run": False}

    if gate is None:
        from channels.write_gate import check_platform_write
        gate = check_platform_write("pinterest", "post")
    if not getattr(gate, "allowed", False):
        return {"ok": False, "status": "BLOCKED",
                "reason": getattr(gate, "reason", "write gate denied"),
                "dry_run": False}

    try:
        tok = token if token is not None else _token()
    except ConfigError as e:
        return {"ok": False, "status": "BLOCKED", "reason": str(e), "dry_run": False}

    body = build_body(norm)
    send = http or _default_http
    last_status = None
    for attempt in range(max_retries):
        status, payload = send(API_URL, tok, body)
        if status in (200, 201):
            pin_id = payload.get("id") if isinstance(payload, dict) else None
            _record(ledger_path, event_type="pin_attempt", status="SUCCESS",
                    offer_id=offer_id, board_id=norm["board_id"], pin_id=pin_id,
                    http_status=status, at=_now())
            return {"ok": True, "status": "PUBLISHED", "offer_id": offer_id,
                    "board_id": norm["board_id"], "pin_id": pin_id,
                    "url": f"https://www.pinterest.com/pin/{pin_id}/" if pin_id else None,
                    "dry_run": False}
        last_status = status
        retryable = status == 0 or status == 429 or 500 <= status < 600
        if retryable and attempt < max_retries - 1:
            sleep(min(2 ** attempt, 8))
            continue
        err = payload if isinstance(payload, str) else json.dumps(payload, default=str)
        _record(ledger_path, event_type="pin_attempt", status="FAILED",
                offer_id=offer_id, board_id=norm["board_id"], http_status=status,
                error=str(err)[:300], at=_now())
        return {"ok": False, "status": "FAILED", "offer_id": offer_id,
                "http_status": status, "error": str(err)[:300], "dry_run": False}

    return {"ok": False, "status": "FAILED", "offer_id": offer_id,
            "http_status": last_status, "error": "retries exhausted", "dry_run": False}
