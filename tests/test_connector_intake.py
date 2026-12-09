import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import connector_intake as ci  # noqa: E402

REG = ci.registry()
NOW = "2026-11-06T13:00:00+00:00"


def pins(*rows, measured=True):
    return {"kind": "pin_metrics", "source": "metricool", "fetched_at": NOW, "period": {"from": "2026-11-01", "to": "2026-11-06"},
            "payload": {"measured": measured, "pins": [dict(pin_id=i, title="T", impressions=10, saves=1, pin_clicks=2, outbound_clicks=o) for i, o in rows]}}


def test_a_real_pin_record_is_accepted_and_a_duplicate_is_not_written_twice(tmp_path):
    led = tmp_path / "l.jsonl"
    assert ci.add(pins(("p1", 3)), led)["accepted"] is True
    assert ci.add(pins(("p1", 3)), led).get("duplicate") is True
    assert len(ci.read(led)) == 1


def test_unregistered_source_wrong_kind_and_bad_numbers_are_refused(tmp_path):
    led = tmp_path / "l.jsonl"
    bad_source = pins(("p1", 1)); bad_source["source"] = "madeup"
    wrong_kind = pins(("p1", 1)); wrong_kind["source"] = "gmail"
    neg = pins(("p1", -1))
    nint = pins(("p1", 1)); nint["payload"]["pins"][0]["pin_clicks"] = "2"
    for r in (bad_source, wrong_kind, neg, nint):
        assert ci.add(r, led)["accepted"] is False
    assert ci.read(led) == []


def test_not_measured_cannot_carry_numbers_and_counts_as_no_clicks_not_zero_clicks(tmp_path):
    led = tmp_path / "l.jsonl"
    assert ci.add(pins(("p1", 5), measured=False), led)["accepted"] is False
    assert ci.add(pins(measured=False), led)["accepted"] is True
    assert ci.pin_outbound_clicks(led) == (0, 0)


def test_personal_data_and_secrets_are_refused(tmp_path):
    led = tmp_path / "l.jsonl"
    r = {"kind": "connector_status", "source": "gmail", "fetched_at": NOW, "payload": {"state": "AUTHENTICATED", "detail": "user a.b@example.com"}}
    assert ci.add(r, led)["accepted"] is False
    r["payload"]["detail"] = "bot123456789:" + "A" * 35
    assert ci.add(r, led)["accepted"] is False
    r["payload"]["detail"] = "x" * 400
    assert ci.add(r, led)["accepted"] is False


def test_outbound_clicks_use_the_highest_figure_per_pin(tmp_path):
    led = tmp_path / "l.jsonl"
    ci.add(pins(("p1", 2), ("p2", 1)), led)
    r2 = pins(("p1", 5)); r2["fetched_at"] = "2026-11-07T13:00:00+00:00"
    ci.add(r2, led)
    assert ci.pin_outbound_clicks(led) == (6, 2)


def test_summary_reports_age(tmp_path):
    led = tmp_path / "l.jsonl"
    ci.add(pins(("p1", 1)), led)
    s = ci.summary(led, now=datetime(2026, 11, 6, 19, 0, tzinfo=timezone.utc))
    assert s["last_intake"][0]["age_hours"] == 6.0 and s["pin_outbound_clicks"] == 1


def test_registry_has_no_connector_without_a_permission_class():
    assert REG and all(v.get("permission_class") in ("READ_INTAKE", "PERSONAL_WRITE", "OUTBOUND", "FINANCIAL") for v in REG.values())


def test_registry_state_never_over_claims_auth_against_a_newer_real_probe():
    """`state` in config/connectors.json is what a probe showed on `probed_on`.

    A NEWER connector_status in the intake ledger outranks an older registry
    entry: the ledger is written from live reads, the registry from a snapshot.
    Otherwise the registry advertises a working connector the factory cannot
    use. This is not hypothetical — on 2026-12-09 the registry still said
    metricool AUTHENTICATED @ 2026-11-06 while the ledger had carried
    NEEDS_AUTH (HTTP 401 on GET /api/v2/brands) since 2026-12-06, and a reader
    checking only the registry would have concluded the only measured exposure
    signal was available. It was not.
    """
    reg_file = json.loads(ci.REGISTRY.read_text(encoding="utf-8"))
    top_date = str(reg_file.get("probed_on") or "")

    newest = {}
    for r in ci.read(ci.LEDGER):
        if r.get("kind") != "connector_status":
            continue
        state = (r.get("payload") or {}).get("state")
        if state not in ci.STATES:
            continue
        src, ts = r.get("source"), str(r.get("fetched_at") or "")
        if src and (src not in newest or ts > newest[src][0]):
            newest[src] = (ts, state)

    over_claimed = []
    for name, entry in (reg_file.get("connectors") or {}).items():
        if name not in newest:
            continue
        probe_at, ledger_state = newest[name]
        reg_state = entry.get("state")
        reg_at = str(entry.get("probed_on") or top_date)
        if probe_at[:10] <= reg_at[:10]:
            continue  # the registry is at least as fresh as the ledger
        if reg_state == "AUTHENTICATED" and ledger_state in ("NEEDS_AUTH", "ERROR"):
            over_claimed.append(f"{name}: registry {reg_state}@{reg_at} vs newer probe {ledger_state}@{probe_at[:10]}")

    assert not over_claimed, "registry claims auth a newer probe disproved: " + "; ".join(over_claimed)


def test_inquiry_email_check_is_an_intake_kind_with_count_validation():
    import connector_intake as ci
    ok = {"kind": "inquiry_email_check", "source": "gmail", "fetched_at": "2026-11-07T12:00+00:00",
          "period": {"from": "2026-10-08", "to": "2026-11-07"}, "payload": {"matching_threads": 0, "window_days": 30}}
    assert ci.validate(ok) == []
    bad = dict(ok, payload={"matching_threads": -1, "window_days": 30})
    assert any("inquiry_email_check" in e for e in ci.validate(bad))
