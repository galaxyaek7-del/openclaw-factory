"""GF-ERROR-AND-ALERTS — alerting with dedupe, redaction and a real fallback.

Sends a founder alert through the existing direct Telegram channel
(``channels.telegram_direct.send_telegram_message``) and, when Telegram is
unreachable or unconfigured, writes the full alert to a local fallback ledger
instead of losing it.  Every alert carries: what happened, evidence, retry
status, and the next step — never a bare "error".

Secrets are scrubbed from subject/body before they can reach a log, a file or a
message.  Duplicate alerts (same subject+category) inside a window are
suppressed so a persistent fault cannot spam the founder.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEDUPE_PATH = os.path.join(ROOT, "data", "ops_alerts_dedupe.json")
FALLBACK_PATH = os.path.join(ROOT, "data", "ops_alerts_fallback.jsonl")
REDELIVERED_PATH = os.path.join(ROOT, "data", "ops_alerts_redelivered.json")

SECRET_ENV_NAMES = [
    "TELEGRAM_BOT_TOKEN", "GUMROAD_ACCESS_TOKEN", "PADDLE_API_KEY", "GROQ_KEY",
    "INTERNAL_SERVICE_TOKEN", "APOLLO_API_KEY", "MISSION_CONTROL_PASSWORD",
    "SYSTEME_AFFILIATE_ID", "X_API_KEY", "X_API_SECRET", "METRICOOL_API_KEY",
]
_PATTERNS = [
    re.compile(r"pdl_live_\w+"),
    re.compile(r"bot\d+:[A-Za-z0-9_-]{20,}"),
    re.compile(r"access_token=[^&\s'\"]+"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+"),
]


def redact(text: str, extra_secrets: list[str] | None = None) -> str:
    """Scrub known secret values and secret-looking patterns from ``text``."""
    out = text or ""
    values = list(extra_secrets or [])
    for name in SECRET_ENV_NAMES:
        v = os.environ.get(name)
        if v and len(v) >= 6:
            values.append(v)
    for v in values:
        if v:
            out = out.replace(v, "***REDACTED***")
    for pat in _PATTERNS:
        out = pat.sub("***REDACTED***", out)
    return out


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _fingerprint(subject: str, category: str) -> str:
    return hashlib.sha256(f"{subject}|{category}".encode("utf-8")).hexdigest()[:12]


def _load_dedupe(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def should_send(fingerprint: str, window_hours: float, path: str = DEDUPE_PATH, now=None) -> bool:
    """True if this fingerprint has not been alerted inside the window."""
    state = _load_dedupe(path)
    last = state.get(fingerprint)
    now = now or _dt.datetime.now(_dt.timezone.utc)
    if last:
        try:
            last_dt = _dt.datetime.fromisoformat(last)
            if (now - last_dt).total_seconds() < window_hours * 3600:
                return False
        except ValueError:
            pass
    return True


def _record_sent(fingerprint: str, path: str, now=None) -> None:
    state = _load_dedupe(path)
    state[fingerprint] = (now or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh)


def format_alert(subject: str, body: str, category: str, evidence: str = "",
                 retry_status: str = "n/a", next_step: str = "") -> str:
    return "\n".join([
        f"[{category}] {subject}",
        f"Time: {_now()}",
        "",
        body.strip(),
        "",
        f"Evidence: {evidence or 'n/a'}",
        f"Retry status: {retry_status}",
        f"Next step: {next_step or 'Founder review required'}",
    ]).strip()


_TRANSIENT_MARKERS = (
    "getaddrinfo", "nameresolution", "temporary failure", "max retries", "timed out",
    "timeout", "connection", "network is unreachable", "urlerror", "econnreset",
    "econnrefused", "remote end closed",
)


def _is_transient(error) -> bool:
    """True for network-style failures worth a bounded retry (config errors are not)."""
    text = str(error or "").lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def _write_json(path: str, obj: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def _default_redelivered_path(fallback_path: str) -> str:
    if os.path.abspath(fallback_path) == os.path.abspath(FALLBACK_PATH):
        return REDELIVERED_PATH
    return str(Path(fallback_path).with_suffix(".redelivered.json"))


def _replay_pending(sender, *, fallback_path: str = FALLBACK_PATH,
                    redelivered_path: str | None = None, max_age_hours: float = 24,
                    cap: int = 5, now=None) -> list[str]:
    """Re-send undelivered OPS alerts (age <= max_age_hours) after a successful send."""
    if not os.path.exists(fallback_path):
        return []
    redelivered_path = redelivered_path or _default_redelivered_path(fallback_path)
    now_dt = now or _dt.datetime.now(_dt.timezone.utc)
    ledger = _load_dedupe(redelivered_path)
    pending = []
    with open(fallback_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("category") != "OPS":
                continue
            ts = str(rec.get("ts") or "")
            try:
                ts_dt = _dt.datetime.fromisoformat(ts)
            except ValueError:
                continue
            if ts_dt.tzinfo is None:
                ts_dt = ts_dt.replace(tzinfo=_dt.timezone.utc)
            age = (now_dt - ts_dt).total_seconds()
            if age < -300 or age > max_age_hours * 3600:
                continue
            key = f"{rec.get('fingerprint')}@{ts}"
            if key in ledger:
                continue
            pending.append((ts_dt, key, rec))
    pending.sort(key=lambda item: item[0])
    delivered = []
    for _ts, key, rec in pending[:cap]:
        text = f"Re-delivered (original {rec.get('ts')}):\n{rec.get('text') or ''}"
        try:
            result = sender(text) or {}
        except Exception:  # noqa: BLE001
            break
        if not result.get("sent"):
            break
        ledger[key] = now_dt.isoformat(timespec="seconds")
        delivered.append(key)
    if delivered:
        _write_json(redelivered_path, ledger)
    return delivered


def send_alert(*, subject: str, body: str, category: str, evidence: str = "",
               retry_status: str = "n/a", next_step: str = "", window_hours: float = 6,
               sender=None, dedupe_path: str = DEDUPE_PATH,
               fallback_path: str = FALLBACK_PATH, redelivered_path: str | None = None,
               attempts: int = 3, retry_delay: float = 1.0, sleep=None,
               replay: bool = True) -> dict:
    """Send (or dedupe) an alert. Returns a real delivery record."""
    subject = redact(subject)
    body = redact(body)
    text = format_alert(subject, body, category, redact(evidence), retry_status, redact(next_step))
    fp = _fingerprint(subject, category)

    if not should_send(fp, window_hours, dedupe_path):
        return {"delivered": False, "deduped": True, "channel": None, "fingerprint": fp}

    if sender is None:
        from channels.telegram_direct import send_telegram_message as sender  # type: ignore

    result = {}
    for attempt in range(max(1, attempts)):
        try:
            result = sender(text) or {}
        except Exception as exc:  # noqa: BLE001
            result = {"sent": False, "error": type(exc).__name__}
        if result.get("sent"):
            break
        if attempt + 1 < attempts and _is_transient(result.get("error")):
            (sleep or time.sleep)(retry_delay * (attempt + 1))
        else:
            break

    if result.get("sent"):
        _record_sent(fp, dedupe_path)
        replayed = []
        if replay:
            try:
                replayed = _replay_pending(sender, fallback_path=fallback_path,
                                           redelivered_path=redelivered_path)
            except Exception:  # noqa: BLE001
                replayed = []
        return {"delivered": True, "deduped": False, "channel": "telegram",
                "fingerprint": fp, "redelivered": replayed}

    rec = {"fingerprint": fp, "category": category, "subject": subject, "text": text,
           "delivery_error": result.get("error"), "ts": _now()}
    os.makedirs(os.path.dirname(fallback_path), exist_ok=True)
    with open(fallback_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"delivered": False, "deduped": False, "channel": "local_fallback",
            "fallback_written": True, "fingerprint": fp, "error": result.get("error")}


def main(argv: list[str] | None = None) -> int:
    import argparse
    argv = argv if argv is not None else sys.argv[1:]
    parser = argparse.ArgumentParser(description="gf_ops.alerts CLI")
    parser.add_argument("--subject")
    parser.add_argument("--body", default="")
    parser.add_argument("--category", default="OPS")
    parser.add_argument("--evidence", default="")
    parser.add_argument("--next-step", dest="next_step", default="")
    parser.add_argument("--retry-status", dest="retry_status", default="n/a")
    parser.add_argument("--window-hours", dest="window_hours", type=float, default=6)
    args = parser.parse_args(argv)

    if args.subject:
        result = send_alert(subject=args.subject, body=args.body, category=args.category,
                            evidence=args.evidence, next_step=args.next_step,
                            retry_status=args.retry_status, window_hours=args.window_hours)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("delivered") or result.get("deduped") or result.get("fallback_written") else 1

    print(json.dumps({"dedupe": _load_dedupe(DEDUPE_PATH)}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
