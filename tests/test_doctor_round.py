import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import doctor_round as dr  # noqa: E402

NOW = datetime(2026, 11, 6, 15, 0, tzinfo=timezone.utc)


def log(tmp_path, rows):
    p = tmp_path / "l.log"
    p.write_text("\n".join(json.dumps({"timestamp": ts, "actions": [{"step": s, "action": a, "detail": "d"}]}) for ts, s, a in rows) + "\n")
    return p


def test_a_step_that_failed_then_recovered_is_not_failing_now(tmp_path):
    p = log(tmp_path, [("2026-11-06T03:00:00Z", "a", "failed"), ("2026-11-06T04:00:00Z", "a", "none"), ("2026-11-06T05:00:00Z", "b", "failed")])
    r = {f["step"]: f for f in dr.failed_steps(p, NOW)}
    assert r["a"]["failing_now"] is False and r["b"]["failing_now"] is True


def test_old_failures_outside_the_window_are_ignored(tmp_path):
    p = log(tmp_path, [("2026-11-01T03:00:00Z", "a", "failed")])
    assert dr.failed_steps(p, NOW) == []


def test_approval_expiry_window(tmp_path):
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"approvals": {"P1": {"expires_at": "2026-11-07T01:00:00+00:00"}, "P2": {"expires_at": "2026-11-06T20:00:00+00:00"}, "P3": {"expires_at": "2026-12-01T00:00:00+00:00"}}}))
    got = {a["product"]: a["hours_left"] for a in dr.expiring_approvals(f, NOW)}
    assert set(got) == {"P1", "P2"} and got["P2"] == 5.0


def test_diagnose_recovers_when_a_later_tick_carries_diagnosis_checks(tmp_path):
    rows = [
        {"timestamp": "2026-11-06T10:00:00Z", "actions": [{"step": "diagnose", "action": "failed", "detail": "health timed out"}]},
        {"timestamp": "2026-11-06T11:00:00Z", "diagnosis": {"status": "warning", "checks": {"x": {"ok": True}}}, "actions": [{"step": "other", "action": "none"}]},
    ]
    p = tmp_path / "l.log"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert {f["step"]: f for f in dr.failed_steps(p, NOW)}["diagnose"]["failing_now"] is False
    # but with no later healthy diagnosis it still counts as failing
    p.write_text(json.dumps(rows[0]) + "\n")
    assert {f["step"]: f for f in dr.failed_steps(p, NOW)}["diagnose"]["failing_now"] is True


def test_an_approval_for_a_product_already_live_is_not_a_problem(tmp_path):
    from datetime import timedelta
    ap = tmp_path / "a.json"
    exp = (NOW + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ap.write_text(json.dumps([{"product_id": "B1-001", "expires_at": exp}, {"product_id": "B1-002", "expires_at": exp}]), encoding="utf-8")
    assert {a["product"] for a in dr.expiring_approvals(ap, NOW)} == {"B1-001", "B1-002"}
    assert {a["product"] for a in dr.expiring_approvals(ap, NOW, spent={"B1-001"})} == {"B1-002"}


def test_published_product_ids_reads_live_results_that_created_a_listing(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "batch1_publish_results.json").write_text(json.dumps([
        {"mode": "LIVE", "results": [{"id": "B1-001", "status": "PASS", "product_id": "p"}, {"id": "B1-002", "status": "BLOCKED"},
                                     {"id": "B1-003", "status": "BLOCKED", "product_id": "q"}]},
        {"mode": "DRY", "results": [{"id": "B1-004", "status": "PASS", "product_id": "z"}]}]), encoding="utf-8")
    assert dr.published_product_ids(tmp_path) == {"B1-001", "B1-003"}


def test_connector_auth_surfaces_the_last_real_state_not_a_stateless_refresh():
    recs = [
        {"kind": "connector_status", "source": "metricool", "payload": {"state": "NEEDS_AUTH", "detail": "401"}},
        {"kind": "connector_status", "source": "manual_session", "payload": {}},
    ]
    a = dr.latest_connector_auth(recs)
    assert a["source"] == "metricool" and a["state"] == "NEEDS_AUTH" and a["detail"] == "401"


def test_connector_auth_is_none_when_only_stateless_records_exist():
    assert dr.latest_connector_auth([{"kind": "connector_status", "source": "manual_session", "payload": {}}]) is None


def test_direct_publisher_status_counts_ready_and_successes(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "pinterest_queue.json").write_text(json.dumps({"items": [
        {"status": "READY"}, {"status": "READY"}, {"status": "HELD_MANUAL_POST"}, {"status": "PUBLISHED"}]}), encoding="utf-8")
    (tmp_path / "data" / "pinterest_publish_ledger.jsonl").write_text("\n".join([
        json.dumps({"event_type": "pin_attempt", "status": "SUCCESS"}),
        json.dumps({"event_type": "pin_attempt", "status": "FAILED"}),
        json.dumps({"event_type": "other", "status": "SUCCESS"})]), encoding="utf-8")
    assert dr.direct_publisher_status(tmp_path) == {"ready": 2, "published_via_direct": 1}


def test_direct_publisher_status_missing_queue_is_none_not_zero(tmp_path):
    s = dr.direct_publisher_status(tmp_path)
    assert s["ready"] is None and s["published_via_direct"] is None


def test_direct_publisher_status_no_ledger_counts_zero_posted(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "pinterest_queue.json").write_text(json.dumps({"items": [{"status": "READY"}]}), encoding="utf-8")
    assert dr.direct_publisher_status(tmp_path) == {"ready": 1, "published_via_direct": 0}

def test_live_delivery_flags_only_rows_still_live_in_registry(tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "reports" / "GUMROAD_DELIVERY_AUDIT_2026-12-14.json").write_text(json.dumps({
        "generated_at": "2026-12-14T07:04:44+00:00",
        "rows": [
            {"slug": "livebad", "issues": ["THIN_DELIVERABLE"]},
            {"slug": "unpub", "issues": ["PAYABLE_ZERO"]},
            {"slug": "liveok", "issues": []},
        ]}), encoding="utf-8")
    (tmp_path / "reports" / "GUMROAD_DELIVERY_AUDIT_2026-12-07.json").write_text(json.dumps({
        "generated_at": "2026-12-07T00:00:00+00:00", "rows": [{"slug": "liveok", "issues": ["PAYABLE_ZERO"]}]}),
        encoding="utf-8")
    (tmp_path / "data" / "product_registry.json").write_text(json.dumps({"products": [
        {"published": True, "primary_state": "PUBLIC_LISTING_VERIFIED", "url": "https://aekraft.gumroad.com/l/livebad"},
        {"published": True, "primary_state": "PUBLIC_LISTING_VERIFIED", "url": "https://aekraft.gumroad.com/l/liveok"},
        {"published": False, "primary_state": "UPLOAD_COMPLETED", "url": "https://aekraft.gumroad.com/l/unpub"},
    ]}), encoding="utf-8")
    flags = dr.live_delivery_flags(tmp_path)
    assert [(f["slug"], f["issues"]) for f in flags] == [("livebad", ["THIN_DELIVERABLE"])]
    assert flags[0]["audit"] == "GUMROAD_DELIVERY_AUDIT_2026-12-14.json"


def test_live_delivery_flags_missing_or_corrupt_is_empty(tmp_path):
    assert dr.live_delivery_flags(tmp_path) == []
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "GUMROAD_DELIVERY_AUDIT_2026-12-14.json").write_text("{broken", encoding="utf-8")
    assert dr.live_delivery_flags(tmp_path) == []


def test_json_output_stays_ascii_when_the_report_contains_arabic(monkeypatch, capsys):
    # 2026-12-15: the cp1252 console codec crashed --json before it could print
    # the Arabic needs_founder entries, so the doctor reported nothing.
    rep = {
        "at": "2026-12-15T00:00:00+00:00",
        "needs_founder": [{"stage": "connector", "need": "تجديد رمز Metricool"}],
        "waiting_on_reality": [],
        "agent_problems": [],
        "failed_steps_24h": [],
        "connector_intake": {"newest_age_hours": 1, "pin_outbound_clicks": 0},
        "git": {},
        "company_automation": 0,
        "agents": {},
    }
    monkeypatch.setattr(dr, "run", lambda: rep)
    assert dr.main(["--json"]) == 0
    out = capsys.readouterr().out
    out.encode("ascii")
    assert json.loads(out)["needs_founder"][0]["need"] == "تجديد رمز Metricool"


def _failed_step(tmp_path, elapsed_ms, detail):
    p = tmp_path / "l.log"
    p.write_text(json.dumps({"timestamp": "2026-11-06T14:00:00Z", "actions": [
        {"step": "pinterest_queue", "action": "failed", "detail": detail, "elapsed_ms": elapsed_ms}]}) + "\n", encoding="utf-8")
    return {f["step"]: f for f in dr.failed_steps(p, NOW)}["pinterest_queue"]


def test_a_timeout_that_only_fired_on_wake_is_suspended_not_failing(tmp_path):
    # 2026-12-15: the PC slept mid-tick; Node's timer paused for hours and then
    # stamped 28,370,398 ms, which the doctor reported as a current step failure.
    r = _failed_step(tmp_path, 28_370_398, "pinterest_queue.py timed out (480s)")
    assert r["suspended"] is True and r["failing_now"] is False


def test_a_normal_timeout_stays_a_current_failure(tmp_path):
    r = _failed_step(tmp_path, 500_000, "pinterest_queue.py timed out (480s)")
    assert r["suspended"] is False and r["failing_now"] is True


def test_latest_pinterest_batch_names_the_reviewed_offers(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "pinterest_submission_batch_2026-12-16.json").write_text(
        json.dumps({"items": [{"offer_id": "B13-001"}, {"offer_id": "B13-002"}]}), encoding="utf-8")
    b = dr.latest_pinterest_batch(tmp_path)
    assert b["count"] == 2 and b["offers"] == ["B13-001", "B13-002"]


def test_no_batch_returns_none_not_a_guess(tmp_path):
    assert dr.latest_pinterest_batch(tmp_path) is None
