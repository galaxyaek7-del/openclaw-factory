"""gf_ops — Galaxy Forge n8n operations layer (Cycle 96).

A small, modular, READ-ONLY package that n8n workflows call to gather real
evidence about the live factory. Design rules, enforced across every module:

* Read-only.  No module here publishes, unpublishes, reprices, edits a live
  listing, uploads a file, sends a promotional post, or moves money.
* Fail-safe.  A missing credential or an unreachable dependency yields an
  explicit ``UNAVAILABLE``/``MISSING`` state, never a fabricated zero or a
  silent success.
* No secrets.  Nothing logs token values; ``alerts.redact`` scrubs anything
  that looks like a secret before it can reach a log or a message.
* Testable.  Network and subprocess I/O is isolated behind small functions so
  the decision logic is unit-tested without live calls.
"""

__all__ = [
    "listing_assertions",
    "website_integrity",
    "gumroad_audit",
    "n8n_health",
    "ops_daily_control",
    "founder_approval",
    "alerts",
]
