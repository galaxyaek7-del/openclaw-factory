"""Galaxy Forge — Channel Capability Matrix.

Machine-readable capability registry. Each channel has explicit states.
Never infer one state from another.

API_AVAILABLE != PUBLISH_TESTED
PUBLISH_TESTED != EXTERNAL_EXECUTION_VERIFIED

States:
  DISCOVERED          — API exists, we know about it
  API_AVAILABLE       — Official API confirmed accessible
  AUTH_REQUIRED       — Needs credentials/OAuth
  AUTH_CONFIGURED     — Credentials present in .env
  PERMISSION_REQUIRED — Needs app approval / scope grant
  PERMISSION_VERIFIED — Approved by platform
  PUBLISH_IMPLEMENTED — Code to create posts exists
  PUBLISH_TESTED      — Code tested against real API (dry_run or sandbox)
  EXTERNAL_EXECUTION_VERIFIED — Real external post confirmed
  TRACKING_IMPLEMENTED — Post-fetch / analytics code exists
  TRACKING_VERIFIED   — Analytics confirmed working
  FULLY_AUTOMATED     — End-to-end, no human needed
  HUMAN_GATE          — Requires manual human action
  BLOCKED             — Cannot proceed (no API, platform restriction)
  UNKNOWN             — Not enough information
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Dict, List
from datetime import datetime, timezone
import json
from pathlib import Path


class ChannelState(Enum):
    DISCOVERED = "DISCOVERED"
    API_AVAILABLE = "API_AVAILABLE"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    AUTH_CONFIGURED = "AUTH_CONFIGURED"
    PERMISSION_REQUIRED = "PERMISSION_REQUIRED"
    PERMISSION_VERIFIED = "PERMISSION_VERIFIED"
    PUBLISH_IMPLEMENTED = "PUBLISH_IMPLEMENTED"
    PUBLISH_TESTED = "PUBLISH_TESTED"
    EXTERNAL_EXECUTION_VERIFIED = "EXTERNAL_EXECUTION_VERIFIED"
    TRACKING_IMPLEMENTED = "TRACKING_IMPLEMENTED"
    TRACKING_VERIFIED = "TRACKING_VERIFIED"
    FULLY_AUTOMATED = "FULLY_AUTOMATED"
    HUMAN_GATE = "HUMAN_GATE"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


@dataclass
class ChannelCapability:
    channel: str
    display_name: str
    api_url: Optional[str]
    api_available: ChannelState
    auth_status: ChannelState
    permission_status: ChannelState
    publish_status: ChannelState
    tracking_status: ChannelState
    retry_status: ChannelState
    idempotency_status: ChannelState
    human_gate: bool
    cost_per_post: Optional[str]
    rate_limit: Optional[str]
    approval_timeline: Optional[str]
    python_library: Optional[str]
    env_vars_required: List[str] = field(default_factory=list)
    env_vars_configured: List[str] = field(default_factory=list)
    notes: str = ""
    last_verified: Optional[str] = None
    blocker: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "channel": self.channel,
            "display_name": self.display_name,
            "api_url": self.api_url,
            "states": {
                "api_available": self.api_available.value,
                "auth_status": self.auth_status.value,
                "permission_status": self.permission_status.value,
                "publish_status": self.publish_status.value,
                "tracking_status": self.tracking_status.value,
                "retry_status": self.retry_status.value,
                "idempotency_status": self.idempotency_status.value,
            },
            "human_gate": self.human_gate,
            "cost_per_post": self.cost_per_post,
            "rate_limit": self.rate_limit,
            "approval_timeline": self.approval_timeline,
            "python_library": self.python_library,
            "env_vars_required": self.env_vars_required,
            "env_vars_configured": self.env_vars_configured,
            "notes": self.notes,
            "last_verified": self.last_verified,
            "blocker": self.blocker,
        }

    def automation_level(self) -> str:
        """Compute automation level from verified states only."""
        if self.publish_status in (ChannelState.BLOCKED, ChannelState.UNKNOWN):
            return "BLOCKED"
        if self.human_gate:
            return "HUMAN_GATE"
        if self.publish_status == ChannelState.EXTERNAL_EXECUTION_VERIFIED:
            if self.tracking_status == ChannelState.TRACKING_VERIFIED:
                return "FULLY_AUTOMATED"
            return "MOSTLY_AUTOMATED"
        if self.publish_status == ChannelState.PUBLISH_TESTED:
            return "PARTIALLY_AUTOMATED"
        if self.publish_status == ChannelState.PUBLISH_IMPLEMENTED:
            return "CODE_EXISTS_NOT_TESTED"
        if self.auth_status == ChannelState.AUTH_CONFIGURED:
            return "AUTH_ONLY"
        if self.api_available == ChannelState.API_AVAILABLE:
            return "API_KNOWN_NOT_CONNECTED"
        return "DISCOVERED"


def _check_env(var_name: str) -> bool:
    """Check if an environment variable is set and non-empty."""
    import os
    val = os.environ.get(var_name, "").strip()
    if val:
        return True
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith(f"{var_name}=") and len(line.split("=", 1)[1].strip()) > 0:
                    return True
    return False


def build_capability_matrix() -> Dict[str, ChannelCapability]:
    """Build the full channel capability matrix from real evidence."""
    now = datetime.now(timezone.utc).isoformat()

    channels = {}

    # ── Gumroad ──
    gumroad_vars = ["GUMROAD_ACCESS_TOKEN"]
    gumroad_configured = [v for v in gumroad_vars if _check_env(v)]
    channels["gumroad"] = ChannelCapability(
        channel="gumroad",
        display_name="Gumroad",
        api_url="https://api.gumroad.com/v2",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(gumroad_configured) == len(gumroad_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_VERIFIED,
        publish_status=ChannelState.EXTERNAL_EXECUTION_VERIFIED,
        tracking_status=ChannelState.TRACKING_IMPLEMENTED,
        retry_status=ChannelState.PUBLISH_TESTED,
        idempotency_status=ChannelState.PUBLISH_TESTED,
        human_gate=False,
        cost_per_post="none",
        rate_limit="unreasonable-use防护",
        approval_timeline="none",
        python_library="requests (native)",
        env_vars_required=gumroad_vars,
        env_vars_configured=gumroad_configured,
        notes="Product live at https://aekraft.gumroad.com/l/iaiyt. Real sales API works.",
        last_verified=now,
    )

    # ── Telegram ──
    telegram_vars = ["TELEGRAM_BOT_TOKEN", "OPENCLAW_TELEGRAM_CHAT_ID"]
    telegram_configured = [v for v in telegram_vars if _check_env(v)]
    channels["telegram"] = ChannelCapability(
        channel="telegram",
        display_name="Telegram",
        api_url="https://api.telegram.org",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(telegram_configured) == len(telegram_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_VERIFIED,
        publish_status=ChannelState.EXTERNAL_EXECUTION_VERIFIED,
        tracking_status=ChannelState.TRACKING_IMPLEMENTED,
        retry_status=ChannelState.UNKNOWN,
        idempotency_status=ChannelState.UNKNOWN,
        human_gate=False,
        cost_per_post="none",
        rate_limit="30 msgs/sec",
        approval_timeline="none",
        python_library="requests (native)",
        env_vars_required=telegram_vars,
        env_vars_configured=telegram_configured,
        notes="Bot messaging only. No inline keyboard / callback support.",
        last_verified=now,
    )

    # ── Paddle ──
    paddle_vars = ["PADDLE_API_KEY"]
    paddle_configured = [v for v in paddle_vars if _check_env(v)]
    channels["paddle"] = ChannelCapability(
        channel="paddle",
        display_name="Paddle",
        api_url="https://api.paddle.com",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(paddle_configured) == len(paddle_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.BLOCKED,
        publish_status=ChannelState.PUBLISH_TESTED,
        tracking_status=ChannelState.TRACKING_IMPLEMENTED,
        retry_status=ChannelState.PUBLISH_TESTED,
        idempotency_status=ChannelState.PUBLISH_TESTED,
        human_gate=True,
        cost_per_post="none",
        rate_limit=" reasonable",
        approval_timeline="account onboarding incomplete",
        python_library="requests (native)",
        env_vars_required=paddle_vars + ["PADDLE_WEBHOOK_SECRET"],
        env_vars_configured=paddle_configured,
        notes="Onboarding incomplete. Checkout returns HTTP 400. Webhook secret absent.",
        last_verified=now,
        blocker="Paddle account onboarding incomplete — founder action required",
    )

    # ── Etsy ──
    etsy_vars = ["ETSY_API_KEY", "ETSY_ACCESS_TOKEN", "ETSY_SHOP_ID"]
    etsy_configured = [v for v in etsy_vars if _check_env(v)]
    channels["etsy"] = ChannelCapability(
        channel="etsy",
        display_name="Etsy",
        api_url="https://openapi.etsy.com/v3/application",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(etsy_configured) == len(etsy_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_REQUIRED,
        publish_status=ChannelState.PUBLISH_IMPLEMENTED,
        tracking_status=ChannelState.UNKNOWN,
        retry_status=ChannelState.UNKNOWN,
        idempotency_status=ChannelState.UNKNOWN,
        human_gate=True,
        cost_per_post="none",
        rate_limit="10 requests/sec",
        approval_timeline="immediate (API key), OAuth requires user consent",
        python_library="requests (native)",
        env_vars_required=etsy_vars,
        env_vars_configured=etsy_configured,
        notes="Skeleton code exists. Price format likely wrong (line 118). Never tested live.",
        last_verified=now,
        blocker="No Etsy Developer account or API key. OAuth flow not implemented.",
    )

    # ── Payhip ──
    channels["payhip"] = ChannelCapability(
        channel="payhip",
        display_name="Payhip",
        api_url=None,
        api_available=ChannelState.BLOCKED,
        auth_status=ChannelState.BLOCKED,
        permission_status=ChannelState.BLOCKED,
        publish_status=ChannelState.BLOCKED,
        tracking_status=ChannelState.BLOCKED,
        retry_status=ChannelState.BLOCKED,
        idempotency_status=ChannelState.BLOCKED,
        human_gate=True,
        cost_per_post="n/a",
        rate_limit="n/a",
        approval_timeline="n/a",
        python_library=None,
        env_vars_required=[],
        env_vars_configured=[],
        notes="Payhip has no product-creation API. Always raises UnsupportedOperationError. Manual upload permanently.",
        last_verified=now,
        blocker="No API exists. Cannot be automated.",
    )

    # ── KDP ──
    channels["kdp"] = ChannelCapability(
        channel="kdp",
        display_name="KDP (Amazon)",
        api_url=None,
        api_available=ChannelState.BLOCKED,
        auth_status=ChannelState.BLOCKED,
        permission_status=ChannelState.BLOCKED,
        publish_status=ChannelState.BLOCKED,
        tracking_status=ChannelState.BLOCKED,
        retry_status=ChannelState.BLOCKED,
        idempotency_status=ChannelState.BLOCKED,
        human_gate=True,
        cost_per_post="n/a",
        rate_limit="n/a",
        approval_timeline="n/a",
        python_library=None,
        env_vars_required=[],
        env_vars_configured=[],
        notes="KDP has no public API. Manual upload only. KDP_HAS_API = False.",
        last_verified=now,
        blocker="No API exists. Manual upload permanently.",
    )

    # ── X (Twitter) ──
    x_vars = ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"]
    x_configured = [v for v in x_vars if _check_env(v)]
    channels["x"] = ChannelCapability(
        channel="x",
        display_name="X (Twitter)",
        api_url="https://api.x.com/2",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(x_configured) == len(x_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_REQUIRED,
        publish_status=ChannelState.UNKNOWN,
        tracking_status=ChannelState.UNKNOWN,
        retry_status=ChannelState.UNKNOWN,
        idempotency_status=ChannelState.UNKNOWN,
        human_gate=True,
        cost_per_post="$0.015/text, $0.20/with-link",
        rate_limit="100 tweets/min per user",
        approval_timeline="immediate (developer account)",
        python_library="tweepy>=4.17",
        env_vars_required=x_vars,
        env_vars_configured=x_configured,
        notes="Adapter code exists (channels/x_arm.py + distribution_engine._XAdapter). No free tier. Pay-per-use. Requires developer account + project approval. OAuth 1.0a for posting.",
        last_verified=now,
        blocker="No X Developer account. No API credentials.",
    )

    # ── LinkedIn ──
    li_vars = ["LINKEDIN_ACCESS_TOKEN"]
    li_configured = [v for v in li_vars if _check_env(v)]
    channels["linkedin"] = ChannelCapability(
        channel="linkedin",
        display_name="LinkedIn",
        api_url="https://api.linkedin.com/rest",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(li_configured) == len(li_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_REQUIRED,
        publish_status=ChannelState.UNKNOWN,
        tracking_status=ChannelState.UNKNOWN,
        retry_status=ChannelState.UNKNOWN,
        idempotency_status=ChannelState.UNKNOWN,
        human_gate=True,
        cost_per_post="free (Development tier)",
        rate_limit="500 calls/day (Development)",
        approval_timeline="2-4 weeks (Community Management API)",
        python_library="linkedin-api-client (official) or requests",
        env_vars_required=li_vars + ["LINKEDIN_PERSON_URN"],
        env_vars_configured=li_configured,
        notes="Free Development tier. Requires app review. 60-day token expiry. Person posting simpler than org.",
        last_verified=now,
        blocker="No LinkedIn Developer app. No credentials. No adapter code.",
    )

    # ── TikTok ──
    tt_vars = ["TIKTOK_ACCESS_TOKEN"]
    tt_configured = [v for v in tt_vars if _check_env(v)]
    channels["tiktok"] = ChannelCapability(
        channel="tiktok",
        display_name="TikTok",
        api_url="https://open.tiktokapis.com/v2",
        api_available=ChannelState.API_AVAILABLE,
        auth_status=ChannelState.AUTH_CONFIGURED if len(tt_configured) == len(tt_vars) else ChannelState.AUTH_REQUIRED,
        permission_status=ChannelState.PERMISSION_REQUIRED,
        publish_status=ChannelState.UNKNOWN,
        tracking_status=ChannelState.UNKNOWN,
        retry_status=ChannelState.UNKNOWN,
        idempotency_status=ChannelState.UNKNOWN,
        human_gate=True,
        cost_per_post="free",
        rate_limit="6 upload inits/min, ~25 posts/day",
        approval_timeline="2-6 weeks (manual audit)",
        python_library="tiktok-python-sdk or requests",
        env_vars_required=tt_vars,
        env_vars_configured=tt_configured,
        notes="Free but approval-gated. Without approval: SELF_ONLY visibility, private account only. 2-6 week audit.",
        last_verified=now,
        blocker="No TikTok Developer account. No approval. No adapter code.",
    )

    # ── Metricool (OPTIONAL, not core infrastructure) ──
    mc_vars = ["METRICOOL_USER_TOKEN"]
    mc_configured = [v for v in mc_vars if _check_env(v)]
    channels["metricool"] = ChannelCapability(
        channel="metricool",
        display_name="Metricool (OPTIONAL)",
        api_url="https://app.metricool.com/api",
        api_available=ChannelState.BLOCKED,
        auth_status=ChannelState.BLOCKED,
        permission_status=ChannelState.BLOCKED,
        publish_status=ChannelState.BLOCKED,
        tracking_status=ChannelState.BLOCKED,
        retry_status=ChannelState.BLOCKED,
        idempotency_status=ChannelState.BLOCKED,
        human_gate=True,
        cost_per_post="n/a",
        rate_limit="n/a",
        approval_timeline="n/a",
        python_library=None,
        env_vars_required=mc_vars,
        env_vars_configured=mc_configured,
        notes="OPTIONAL DISTRIBUTION PROVIDER. Token returns 401 on all endpoints. Not core infrastructure. Do NOT upgrade.",
        last_verified=now,
        blocker="Token invalid (401). Founder directive: do NOT upgrade, do NOT spend.",
    )

    return channels


def print_capability_table(channels: Dict[str, ChannelCapability]):
    """Print a human-readable capability table."""
    header = f"{'CHANNEL':<15} {'API':<12} {'AUTH':<18} {'PERM':<18} {'PUBLISH':<25} {'TRACK':<18} {'HUMAN_GATE':<12} {'LEVEL':<25}"
    print(header)
    print("-" * len(header))
    for ch in channels.values():
        level = ch.automation_level()
        print(
            f"{ch.channel:<15} "
            f"{ch.api_available.value:<12} "
            f"{ch.auth_status.value:<18} "
            f"{ch.permission_status.value:<18} "
            f"{ch.publish_status.value:<25} "
            f"{ch.tracking_status.value:<18} "
            f"{'YES' if ch.human_gate else 'NO':<12} "
            f"{level:<25}"
        )


def export_matrix_json(channels: Dict[str, ChannelCapability], path: str):
    """Export capability matrix to JSON."""
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "channels": {k: v.to_dict() for k, v in channels.items()},
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


# ---------------------------------------------------------------------------
# GF-ROS M3 — append-only state transitions + matrix reconciliation
# ---------------------------------------------------------------------------
#
# The matrix above is hand-maintained prose in Python form. That is fine as a
# starting point, and dangerous as a claim: several entries assert
# EXTERNAL_EXECUTION_VERIFIED with no recorded evidence. This section adds a
# real, append-only transition log (reusing data/connector_registry.jsonl's
# existing action-based schema -- no second registry file) plus a reconcile
# check that NAMES unsupported claims instead of assuming them.
#
# Nothing here publishes, sends, authorizes, or spends.

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "data" / "connector_registry.jsonl"

DIMENSIONS = ("api_available", "auth_status", "permission_status",
              "publish_status", "tracking_status", "retry_status",
              "idempotency_status")

_DIMENSION_LADDERS = {
    "api_available": ("DISCOVERED", "API_AVAILABLE"),
    "auth_status": ("AUTH_REQUIRED", "AUTH_CONFIGURED"),
    "permission_status": ("PERMISSION_REQUIRED", "PERMISSION_VERIFIED"),
    "publish_status": ("PUBLISH_IMPLEMENTED", "PUBLISH_TESTED",
                       "EXTERNAL_EXECUTION_VERIFIED"),
    "tracking_status": ("TRACKING_IMPLEMENTED", "TRACKING_VERIFIED"),
    "retry_status": ("PUBLISH_IMPLEMENTED", "PUBLISH_TESTED"),
    "idempotency_status": ("PUBLISH_IMPLEMENTED", "PUBLISH_TESTED"),
}

SIDE_STATES = ("BLOCKED", "UNKNOWN", "HUMAN_GATE")

# A state that asserts something happened outside this codebase cannot be
# recorded without a real evidence record backing it.
EVIDENCE_REQUIRED_STATES = ("EXTERNAL_EXECUTION_VERIFIED", "PERMISSION_VERIFIED",
                            "TRACKING_VERIFIED", "FULLY_AUTOMATED")

STATE_TRANSITION_ACTION = "STATE_TRANSITION"


class IllegalTransition(ValueError):
    pass


def _read_registry(registry_path=None) -> List[dict]:
    p = Path(registry_path or REGISTRY_PATH)
    if not p.exists():
        return []
    rows = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _canonical_connector(name: str) -> str:
    return name[5:] if name.startswith("conn-") else name


def current_states(registry_path=None) -> Dict[tuple, str]:
    """Latest recorded state per (connector, dimension), from real transitions only."""
    states = {}
    for row in _read_registry(registry_path):
        if row.get("action") != STATE_TRANSITION_ACTION:
            continue
        key = (row.get("connector"), row.get("dimension"))
        states[key] = row.get("to_state")
    return states


def _matrix_state(connector: str, dimension: str, matrix=None) -> Optional[str]:
    channels = matrix if matrix is not None else build_capability_matrix()
    ch = channels.get(_canonical_connector(connector))
    if ch is None:
        return None
    return ch.to_dict()["states"].get(dimension)


def record_state_transition(connector: str, dimension: str, to_state: str,
                            evidence_id: Optional[str] = None,
                            reason: Optional[str] = None,
                            actor: Optional[str] = None,
                            matrix=None, registry_path=None) -> dict:
    """Record one real state transition, append-only.

    Rules (all enforced, not documented hopes):
      * a connector may only move one rung forward on its dimension ladder,
        or to BLOCKED / UNKNOWN / HUMAN_GATE, or back to the ladder base;
      * moving backwards requires an explicit reason;
      * a state that asserts an external event requires an evidence_id;
      * an unknown connector or dimension is rejected."""
    if dimension not in DIMENSIONS:
        raise IllegalTransition(f"unknown dimension: {dimension!r} -- expected one of {DIMENSIONS}")
    if to_state not in {s.value for s in ChannelState}:
        raise IllegalTransition(f"unknown state: {to_state!r}")

    ladder = _DIMENSION_LADDERS[dimension]
    current = current_states(registry_path).get((connector, dimension))
    if current is None:
        current = _matrix_state(connector, dimension, matrix=matrix)
        if current is None:
            raise IllegalTransition(f"unknown connector: {connector!r}")

    if to_state in EVIDENCE_REQUIRED_STATES and not evidence_id:
        raise IllegalTransition(
            f"{to_state} asserts an external event and requires an evidence_id")

    if to_state == current:
        raise IllegalTransition(f"{connector}.{dimension} is already {to_state}")

    allowed = set(SIDE_STATES) | {ladder[0]}
    if current in ladder:
        i = ladder.index(current)
        if i + 1 < len(ladder):
            allowed.add(ladder[i + 1])
        # forward rungs beyond the next one are always illegal (no skipping)
    if to_state == ladder[0] and current not in ladder:
        allowed.add(ladder[0])
    if current not in ladder and to_state in ladder and to_state != ladder[0]:
        raise IllegalTransition(
            f"{connector}.{dimension} must restart at {ladder[0]} after {current}")
    if to_state in ladder and current in ladder and ladder.index(to_state) < ladder.index(current):
        if not reason:
            raise IllegalTransition(
                f"backward transition {current} -> {to_state} requires a reason")
    if to_state not in allowed and current in ladder and to_state in ladder:
        raise IllegalTransition(
            f"illegal skip {connector}.{dimension}: {current} -> {to_state}")
    if to_state not in allowed and to_state not in ladder and to_state not in SIDE_STATES:
        raise IllegalTransition(f"illegal transition {current} -> {to_state}")

    row = {
        "action": STATE_TRANSITION_ACTION,
        "connector": connector,
        "connector_id": connector if connector.startswith("conn-") else f"conn-{connector}",
        "dimension": dimension,
        "from_state": current,
        "to_state": to_state,
        "evidence_id": evidence_id,
        "reason": reason,
        "actor": actor,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    p = Path(registry_path or REGISTRY_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def reconcile_with_matrix(matrix=None, registry_path=None) -> List[dict]:
    """Compare each matrix claim against the recorded transitions.

    Never edits the matrix. A verified-sounding state with no evidence-backed
    transition is reported as UNSUPPORTED_CLAIM, so the gap is visible instead
    of inherited."""
    channels = matrix if matrix is not None else build_capability_matrix()
    recorded = current_states(registry_path)
    findings = []
    for name, ch in channels.items():
        for dimension, matrix_state in ch.to_dict()["states"].items():
            recorded_state = recorded.get((name, dimension))
            if recorded_state is None:
                recorded_state = recorded.get((f"conn-{name}", dimension))
            if recorded_state is None:
                verdict = ("UNSUPPORTED_CLAIM"
                           if matrix_state in EVIDENCE_REQUIRED_STATES
                           else "NO_EVIDENCE")
            elif recorded_state == matrix_state:
                verdict = "AGREE"
            else:
                verdict = "REGISTRY_DISAGREES"
            findings.append({
                "connector": name,
                "dimension": dimension,
                "matrix_state": matrix_state,
                "registry_state": recorded_state,
                "verdict": verdict,
            })
    return findings


def reconcile_summary(matrix=None, registry_path=None) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for f in reconcile_with_matrix(matrix=matrix, registry_path=registry_path):
        counts[f["verdict"]] = counts.get(f["verdict"], 0) + 1
    return counts
