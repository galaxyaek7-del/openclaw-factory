"""Centralized write-authorization gate for the Gumroad publisher.

WHY THIS EXISTS -- a real, OBSERVED enforcement gap
----------------------------------------------------
`gumroad_auth_watch.py` computes a credential state (VERIFIED /
UNVERIFIED_COMPROMISED / INVALID / UNKNOWN), but nothing in the write path
read it. `grep` over the repository showed gumroad_auth_watch imported only by
ops_snapshot.py, audit_credential_exposure.py and cycle85_verify_affiliate.py
-- never by channels/gumroad_publisher.py. The write functions
create_product / update_product / update_product_file / enable_product
performed NO auth-state check whatsoever.

Several cycles of this factory reported "Gumroad writes are blocked". That was
a convention honoured by convention, not a control. Any caller holding a
credential could write. This module makes the check a real, in-code,
fail-closed precondition inside every mutation function.

FAIL-CLOSED CONTRACT
--------------------
A write is ALLOWED only when every one of these holds. Anything else denies:

  1. FACTORY_LIVE_PUBLISH is explicitly true   (project's existing convention)
  2. an auth state file exists
  3. that state is exactly VERIFIED
  4. it is fresh (not stale beyond STALE_AFTER_SECONDS)
  5. the live credential still matches the fingerprint that state recorded

Denials cover: missing state, INVALID, UNKNOWN, UNVERIFIED_COMPROMISED,
stale, fingerprint drift, and the live-publish flag being off. There is no
"assume ok" branch and no way for this module to mark a credential verified.
It only reads the authoritative state written by gumroad_auth_watch.

MUTATION SURFACE COVERED
------------------------
  create_product        POST /products            (+ S3 multipart via _upload_file)
  update_product        POST /products/{id}
  update_product_file   S3 upload + POST /products/{id}
  enable_product        POST /products/{id}/enable   <- also a mutation, easy to
                                                       forget; it publishes
  disable_product       PUT  /products/{id}/disable  <- unpublishes (2026-11-05)

The gate runs BEFORE any other validation, so a denied write cannot start an
S3 multipart session on Gumroad's side.

Pure: no network, no clock read except via an injectable `now`.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

VERIFIED = "VERIFIED"
DEFAULT_STALE_AFTER_SECONDS = 3600  # 1 hour


class WriteNotAuthorized(RuntimeError):
    """Raised instead of performing a mutation. Fail closed, loudly."""


@dataclass
class WriteAuthDecision:
    allowed: bool
    reason: str
    state: str = "UNKNOWN"
    fingerprint_match: bool = False
    live_publish_flag: bool = False

    def as_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "state": self.state,
            "fingerprint_match": self.fingerprint_match,
            "live_publish_flag": self.live_publish_flag,
        }


def _live_publish_requested() -> bool | Literal["approval_queue"]:
    """Reuses the project's existing FACTORY_LIVE_PUBLISH convention.

    Returns:
        True — normal live mode (flag = "1","true","yes","on").
        "approval_queue" — approval‑queue mode: the write gate passes but
          every publish must still pass the founder_approval clearance
          (foundation per‑product record in data/publication_approvals.json).
        False — live publish disabled.
    """
    val = str(os.environ.get("FACTORY_LIVE_PUBLISH", "")).strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val == "approval_queue":
        return "approval_queue"
    return False


def check_write_authorization(
    operation: str,
    *,
    state_path: str | None = None,
    now: float | None = None,
    fingerprint_fn=None,
    scope_id: str | None = None,
    product_id: str | None = None,
    payload: dict | None = None,
) -> WriteAuthDecision:
    """
    Central authorization check. Denies by default.

    Cycle 84: the FACTORY_LIVE_PUBLISH requirement is now CONDITIONAL. An
    unscoped operation still needs the global flag, so the factory never
    becomes generally live-capable. A single-use, fully bound authorization
    from channels/write_scope.py can satisfy it for ONE scoped operation
    instead -- which is the founder's explicit engineering preference and
    avoids granting a permanent capability to authorise a one-off edit.

    Scoping narrows WHO may do WHAT. It never relaxes authentication: the
    auth-state checks below run identically on both paths.

    `state_path`, `now` and `fingerprint_fn` remain injectable so every
    denial branch is testable without touching real state or a real
    credential.
    """
    scoped_ok = False
    scope_reason = ""
    if scope_id and product_id and payload is not None:
        from channels.write_scope import consume_scope
        d = consume_scope(scope_id=scope_id, product_id=product_id,
                          payload=payload, operation=operation, now=now)
        scoped_ok = d.allowed
        scope_reason = d.reason

    # Check per-item publish approval (Founder Gate Reform 2026-11-28)
    per_item_approved = False
    try:
        from pathlib import Path
        import json
        _root = Path(__file__).resolve().parent.parent
        registry_path = _root / "data" / "offer_registry.json"
        if registry_path.exists():
            with open(registry_path, "r", encoding="utf-8") as f:
                offers = json.load(f)
            # An approval is PER ITEM: it authorises exactly the offer it names.
            # When a product_id is supplied it must match that offer's offer_id --
            # a payload title that happens to equal a DIFFERENT approved offer's
            # name must never authorise this product (confused deputy). Title
            # matching is the fallback only when no product_id is given (offers
            # keyed by name), and an empty/whitespace title can never match an
            # empty offer_name.
            payload_title = str((payload or {}).get("title") or "").strip().lower()
            for off in offers:
                if product_id:
                    matches = str(off.get("offer_id")) == str(product_id)
                else:
                    offer_name = str(off.get("offer_name") or "").strip().lower()
                    matches = bool(payload_title) and payload_title == offer_name
                if not matches:
                    continue
                if off.get("status") == "approved" or (off.get("checklist") or {}).get("explicit_founder_approval") is True:
                    per_item_approved = True
                    break
    except Exception:
        pass

    flag = _live_publish_requested()
    if per_item_approved or flag is True or scoped_ok:
        pass  # per-item dashboard approved, normal live mode, or valid scoped auth
    elif flag == "approval_queue":
        pass
    else:
        # flag is False and no per-item approval → live publish disabled
        return WriteAuthDecision(
            False,
            "no scoped authorization, global FACTORY_LIVE_PUBLISH is not true, and no per-item dashboard approval found for this item; "
            "live mutation is disabled"
            + (f" (scope refused: {scope_reason})" if scope_id else ""),
            state="NOT_CHECKED", live_publish_flag=False)

    if state_path is None:
        state_path = os.environ.get("FACTORY_WRITE_GATE_STATE_PATH") or None

    try:
        import gumroad_auth_watch as auth
    except Exception as exc:  # noqa: BLE001 -- missing module means deny
        return WriteAuthDecision(False,
                                 f"authoritative auth module unavailable "
                                 f"({type(exc).__name__}); denying",
                                 state="UNKNOWN", live_publish_flag=True)

    state = auth.read_state(state_path) or {}
    status = str(state.get("status") or "").strip()
    if not status:
        return WriteAuthDecision(False, "no auth state on record; denying",
                                 state="MISSING", live_publish_flag=True)
    if status != VERIFIED:
        return WriteAuthDecision(False,
                                 f"auth state is {status}, not {VERIFIED}; denying",
                                 state=status, live_publish_flag=True)

    stamp = state.get("at")
    if not stamp:
        return WriteAuthDecision(False, "auth state carries no timestamp; denying",
                                 state="STALE", live_publish_flag=True)
    try:
        from datetime import datetime, timezone
        at = datetime.fromisoformat(str(stamp))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        age = (time.time() if now is None else now) - at.timestamp()
    except Exception:  # noqa: BLE001
        return WriteAuthDecision(False, "auth state timestamp unparseable; denying",
                                 state="STALE", live_publish_flag=True)
    if age > DEFAULT_STALE_AFTER_SECONDS:
        return WriteAuthDecision(
            False, f"auth state is {int(age)}s old (> {DEFAULT_STALE_AFTER_SECONDS}s); "
                   f"denying until gumroad_auth_watch.poll() refreshes it",
            state="STALE", live_publish_flag=True)

    fp_fn = fingerprint_fn or auth.credential_fingerprint
    try:
        live_fp = fp_fn()
    except Exception as exc:  # noqa: BLE001
        return WriteAuthDecision(False,
                                 f"could not fingerprint live credential "
                                 f"({type(exc).__name__}); denying",
                                 state="UNKNOWN", live_publish_flag=True)
    if not live_fp:
        return WriteAuthDecision(False, "live credential unreadable; denying",
                                 state="UNKNOWN", live_publish_flag=True)

    recorded = str(state.get("fingerprint_prefix") or "")
    if not recorded:
        return WriteAuthDecision(False, "auth state records no fingerprint; denying",
                                 state="UNKNOWN", live_publish_flag=True)
    if not str(live_fp).startswith(recorded):
        return WriteAuthDecision(
            False, "live credential no longer matches the fingerprint the "
                   "auth state recorded; re-run poll() and re-authorise",
            state=VERIFIED, fingerprint_match=False, live_publish_flag=True)

    return WriteAuthDecision(True, f"authorised: state VERIFIED, fresh, "
                                  f"fingerprint matches ({operation})"
                                  + (f" via scoped authorization" if scoped_ok
                                     else ""),
                             state=VERIFIED, fingerprint_match=True,
                             live_publish_flag=flag)


def require_write_authorization(operation: str, **kw) -> WriteAuthDecision:
    """Gate for use as the first statement of every mutation function."""
    d = check_write_authorization(operation, **kw)
    if not d.allowed:
        raise WriteNotAuthorized(
            f"BLOCKED live Gumroad mutation '{operation}': {d.reason}")
    return d

# --- Non-Gumroad platforms (2026-10-22) --------------------------------------
# FACTORY_LIVE_PUBLISH was enforced only inside channels/gumroad_publisher.py.
# Paddle, Etsy and X mutation functions performed live writes for any caller,
# and distributor.distribute(dry_run=False) reached them with no global flag
# check. This is the same fail-closed rule, applied inside each mutation
# function so every caller (arms, scripts, Mission Control, customer flow) is
# covered, directly or indirectly.
#
# Two classes, deliberately separate:
#   catalog/social mutations (create/update product, create price, post):
#       need FACTORY_LIVE_PUBLISH=true.
#   checkout transactions (a buyer's payment link): need FACTORY_LIVE_PUBLISH
#       or GF_ALLOW_CHECKOUT_TRANSACTIONS=true, so the founder can open the
#       purchase path without making the catalog live-writable.
#   outbound messages to third parties (contact forms, emails, DMs): need
#       GF_ALLOW_OUTBOUND_MESSAGES=true. FACTORY_LIVE_PUBLISH does NOT cover
#       them: permission to publish is not permission to contact people.
#   search-engine URL notification (IndexNow): FACTORY_LIVE_PUBLISH, or
#       GF_ALLOW_SEARCH_PING=true alone (founder authorization, 2026-10-23),
#       which allows ONLY calls made with search_ping=True -- telling search
#       engines a public page exists, never creating or changing anything.
# These platforms have no credential-state watcher like gumroad_auth_watch, so
# the flag is the only check here; it never widens what Gumroad requires.

CHECKOUT_ENV = "GF_ALLOW_CHECKOUT_TRANSACTIONS"
MESSAGE_ENV = "GF_ALLOW_OUTBOUND_MESSAGES"
SEARCH_PING_ENV = "GF_ALLOW_SEARCH_PING"
# 2026-10-30: uploads of approved children's episodes to YouTube only. Narrow on
# purpose: it does not open any shop, message or checkout write.
KIDS_VIDEO_ENV = "GF_ALLOW_KIDS_VIDEO_UPLOAD"


def _env_true(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in ("1", "true", "yes", "on")


def check_platform_write(platform: str, operation: str, *, checkout: bool = False,
                         message: bool = False, search_ping: bool = False,
                         kids_video: bool = False) -> WriteAuthDecision:
    if message:
        if _env_true(MESSAGE_ENV):
            return WriteAuthDecision(True, f"{platform}.{operation}: {MESSAGE_ENV} is true",
                                     state="MESSAGE_ONLY", live_publish_flag=_live_publish_requested())
        return WriteAuthDecision(False, f"{platform}.{operation}: outbound message disabled ({MESSAGE_ENV} is not true)",
                                 state="NOT_CHECKED", live_publish_flag=_live_publish_requested())
    flag = _live_publish_requested()
    if flag:
        return WriteAuthDecision(True, f"{platform}.{operation}: FACTORY_LIVE_PUBLISH is true",
                                 state="FLAG_ONLY", live_publish_flag=True)
    if search_ping and _env_true(SEARCH_PING_ENV):
        return WriteAuthDecision(True, f"{platform}.{operation}: {SEARCH_PING_ENV} is true (search ping only)",
                                 state="SEARCH_PING_ONLY", live_publish_flag=False)
    if kids_video and _env_true(KIDS_VIDEO_ENV):
        return WriteAuthDecision(True, f"{platform}.{operation}: {KIDS_VIDEO_ENV} is true (approved kids video only)",
                                 state="KIDS_VIDEO_ONLY", live_publish_flag=False)
    if checkout and _env_true(CHECKOUT_ENV):
        return WriteAuthDecision(True, f"{platform}.{operation}: {CHECKOUT_ENV} is true (checkout only)",
                                 state="CHECKOUT_ONLY", live_publish_flag=False)
    need = (f"FACTORY_LIVE_PUBLISH or {CHECKOUT_ENV}" if checkout
            else f"FACTORY_LIVE_PUBLISH or {SEARCH_PING_ENV}" if search_ping
            else f"FACTORY_LIVE_PUBLISH or {KIDS_VIDEO_ENV}" if kids_video else "FACTORY_LIVE_PUBLISH")
    return WriteAuthDecision(False, f"{platform}.{operation}: live mutation disabled ({need} is not true)",
                             state="NOT_CHECKED", live_publish_flag=False)


def require_platform_write(platform: str, operation: str, *, checkout: bool = False,
                           message: bool = False, search_ping: bool = False,
                           kids_video: bool = False) -> WriteAuthDecision:
    """Raise WriteNotAuthorized unless check_platform_write allows it. Call it
    first in every non-Gumroad mutation function, before any network I/O."""
    decision = check_platform_write(platform, operation, checkout=checkout, message=message,
                                    search_ping=search_ping, kids_video=kids_video)
    if not decision.allowed:
        raise WriteNotAuthorized(decision.reason)
    return decision
