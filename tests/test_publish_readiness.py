"""The readiness report is the only thing that will notice a silent blocker.

If it ever reports ready_to_publish=true while the session is stale, the loop
says nothing and the factory looks healthy while refusing every publish -- which
is exactly the failure that lasted eleven days. These tests pin the verdict
logic, not the wording.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import publish_readiness_daily as prd  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    reports = tmp_path / "reports"
    data.mkdir()
    monkeypatch.setattr(prd, "DATA", data)
    monkeypatch.setattr(prd, "REPORTS", reports)

    def write(name, payload):
        (data / name).write_text(json.dumps(payload), encoding="utf-8")

    return write


def _check(verdict, name):
    return next(c for c in verdict["checks"] if c["check"] == name)


def test_stale_session_blocks_and_names_the_command(env, monkeypatch):
    # Real key is `at` (gumroad_auth_watch.py:132-147), not recorded_at.
    env("gumroad_auth_state.json", {"at": "2026-11-08T16:13:11+00:00"})
    env("publication_approvals.json", {"approvals": []})
    env("product_registry.json", {"products": []})
    env("pinterest_queue.json", {"items": []})
    monkeypatch.setattr(sys, "argv", ["x"])
    assert prd.main() == 0

    # The report is dated with today's real date (main(): strftime %Y-%m-%d),
    # so a hardcoded filename went stale after 2026-11-21. Find the one report
    # this run produced instead.
    reports = sorted(prd.REPORTS.glob("publish_readiness_*.json"))
    assert len(reports) == 1
    verdict = json.loads(reports[0].read_text(encoding="utf-8"))
    assert verdict is not None
    assert verdict["ready_to_publish"] is False
    assert "gumroad_session" in verdict["blocking"]
    assert "gumroad_auth_watch" in _check(verdict, "gumroad_session")["clears_with"]


def test_fresh_session_read_from_the_real_at_key_is_reported_fresh(env):
    """Regression: the writer stamps `at`; reading only `recorded_at` made
    every real session look stale. A recent `at` must be FRESH."""
    recent = datetime.now(timezone.utc).isoformat()
    env("gumroad_auth_state.json", {"status": "VERIFIED", "at": recent})
    result = prd.auth_blocker()
    assert result["status"] == "FRESH"
    assert result["recorded_at"] == recent
    assert result["age_seconds"] is not None and result["age_seconds"] < 3600
    assert result["clears_with"] == "none"


def test_old_at_key_is_reported_stale(env):
    old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    env("gumroad_auth_state.json", {"status": "VERIFIED", "at": old})
    result = prd.auth_blocker()
    assert result["status"] == "STALE"
    assert result["age_seconds"] > 3600


def test_missing_stamp_fails_closed_as_stale(env):
    env("gumroad_auth_state.json", {"status": "VERIFIED"})
    result = prd.auth_blocker()
    assert result["status"] == "STALE"
    assert result["age_seconds"] is None


def test_approvals_are_append_only_and_the_latest_record_wins(env):
    env("publication_approvals.json", {"approvals": [
        {"product_id": "B19-001", "status": "APPROVED", "approved_at": "2026-11-01T00:00:00Z",
         "expires_at": "2026-11-02T00:00:00Z"},
        {"product_id": "B19-001", "status": "APPROVED", "approved_at": "2026-11-19T00:00:00Z",
         "expires_at": "2099-01-01T00:00:00Z"},
        {"product_id": "B19-002", "status": "REVOKED", "approved_at": "2026-11-19T00:00:00Z",
         "expires_at": "2099-01-01T00:00:00Z"},
    ]})
    result = prd.approval_blocker()
    assert result["approved"] == ["B19-001"]
    assert result["not_approved"] == ["B19-002"]
    assert result["status"] == "OK"


def test_pins_already_scheduled_in_the_past_are_named(env):
    env("pinterest_queue.json", {"items": [
        {"id": "p1", "status": "READY", "scheduled_at": "2026-10-27T10:00:00Z"},
        {"id": "p2", "status": "READY", "scheduled_at": "2099-01-01T10:00:00Z"},
    ]})
    result = prd.pinterest_blocker()
    assert result["scheduled_in_past"] == 1
    assert result["status"] == "SCHEDULED_IN_PAST"


def test_nothing_ready_is_not_reported_as_ready(env):
    env("publication_approvals.json", {"approvals": []})
    env("product_registry.json", {"products": [{"primary_state": "PUBLIC_LISTING_VERIFIED"}]})
    result = prd.registry_blocker()
    assert result["status"] == "NOTHING_READY"
    assert result["clears_with"] == "python product_registry.py --rebuild"
