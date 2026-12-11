import json, sys, types
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import funnel_report as f

CRIT = {"checkpoints": [
    {"id": "C1", "date": "2026-11-27", "min_pin_clicks": 5, "min_sales": 0, "if_missed": "x"},
    {"id": "C2", "date": "2026-12-11", "min_pin_clicks": 25, "min_sales": 1, "either": True, "if_missed": "y"},
]}


def v(today, clicks, sales, measured):
    return {c["id"]: c["verdict"] for c in f.judge(CRIT, date.fromisoformat(today), clicks, sales, measured)}


def test_before_the_date_is_waiting():
    assert v("2026-11-10", 0, 0, False) == {"C1": "WAITING", "C2": "WAITING"}


def test_unmeasured_clicks_are_unknown_never_a_miss():
    assert v("2026-11-28", 0, 0, False)["C1"] == "UNKNOWN"


def test_measured_zero_clicks_after_the_date_is_triggered():
    assert v("2026-11-28", 0, 0, True)["C1"] == "TRIGGERED"


def test_met_thresholds_and_either_rule():
    assert v("2026-11-28", 5, 0, True)["C1"] == "OK"
    assert v("2026-12-12", 3, 1, True)["C2"] == "OK"  # a sale satisfies the either-rule
    assert v("2026-12-12", 30, 0, True)["C2"] == "OK"  # so do clicks
    assert v("2026-12-12", 3, 0, True)["C2"] == "TRIGGERED"


def test_founder_waiver_closes_a_triggered_checkpoint_without_hiding_the_measurement():
    crit = {"checkpoints": [{"id": "C1", "date": "2026-11-27", "min_pin_clicks": 5, "min_sales": 0, "if_missed": "x",
                             "waived": {"by": "founder", "at": "2026-12-07", "decision_ref": "DEC-TEST"}}]}
    r = f.judge(crit, date(2026, 12, 7), 0, 0, True)
    assert r[0]["verdict"] == "WAIVED"
    assert r[0]["measured_pin_clicks"] == 0 and r[0]["waived_ref"] == "DEC-TEST"


def test_pin_counts_counts_due_rows(tmp_path):
    p = tmp_path / "l.jsonl"
    p.write_text("\n".join(json.dumps({"scheduled_for": d + " 12:00"}) for d in ("2026-11-06", "2026-11-07", "2026-11-09")), encoding="utf-8")
    assert f.pin_counts(p, today=date(2026, 11, 7)) == (3, 2)


def _intake(tmp_path, rows):
    p = tmp_path / "intake.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return p


def test_a_later_needs_auth_probe_overrides_an_old_measured_row(tmp_path):
    # The real 2026-12 state: pin_metrics measured on 11-08, then Metricool returned 401 on 12-06.
    p = _intake(tmp_path, [
        {"source": "metricool", "kind": "pin_metrics", "fetched_at": "2026-11-08T11:48+00:00", "payload": {"measured": True}},
        {"source": "metricool", "kind": "connector_status", "fetched_at": "2026-12-06T15:10:17+00:00",
         "payload": {"state": "NEEDS_AUTH", "detail": "401"}},
    ])
    assert f.clicks_measured(p) is False


def test_a_newer_measured_row_overrides_the_old_status(tmp_path):
    p = _intake(tmp_path, [
        {"source": "metricool", "kind": "connector_status", "fetched_at": "2026-12-06T15:10:17+00:00", "payload": {"state": "NEEDS_AUTH"}},
        {"source": "metricool", "kind": "pin_metrics", "fetched_at": "2026-12-10T09:00:00+00:00", "payload": {"measured": True}},
    ])
    assert f.clicks_measured(p) is True


def test_authenticated_status_alone_is_not_measurement(tmp_path):
    p = _intake(tmp_path, [
        {"source": "metricool", "kind": "connector_status", "fetched_at": "2026-12-10T09:00:00+00:00", "payload": {"state": "AUTHENTICATED"}},
    ])
    assert f.clicks_measured(p) is False


def test_no_metricool_rows_is_unknown(tmp_path):
    p = _intake(tmp_path, [{"source": "gmail", "kind": "connector_status", "fetched_at": "2026-12-10T09:00:00+00:00", "payload": {"state": "AUTHENTICATED"}}])
    assert f.clicks_measured(p) is None


def test_c2_due_with_broken_measurement_is_unknown_not_triggered():
    assert v("2026-12-11", 0, 0, False)["C2"] == "UNKNOWN"

def test_catalog_counts_reads_published_flag(tmp_path):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps({"products": [
        {"published": True}, {"published": True}, {"published": False}, {"published": None},
    ]}), encoding="utf-8")
    c = f.catalog_counts(reg)
    assert c["products_total"] == 4 and c["published"] == 2 and c["unpublished"] == 1


def test_catalog_counts_missing_file_is_none_not_zero(tmp_path):
    c = f.catalog_counts(tmp_path / "nope.json")
    assert c["products_total"] is None and c["published"] is None


def test_pinterest_pipeline_counts_queue_and_ledger(tmp_path):
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"items": [
        {"status": "READY"}, {"status": "READY"}, {"status": "HELD_MANUAL_POST"},
        {"status": "REJECTED"}, {"status": "PUBLISHED"}, {"status": "WEIRD"},
    ]}), encoding="utf-8")
    led = tmp_path / "l.jsonl"
    led.write_text("\n".join([
        json.dumps({"event_type": "pin_attempt", "status": "SUCCESS"}),
        json.dumps({"event_type": "pin_attempt", "status": "FAILED"}),
        json.dumps({"event_type": "other", "status": "SUCCESS"}),
    ]), encoding="utf-8")
    p = f.pinterest_pipeline(q, led)
    assert (p["ready"], p["held_manual"], p["rejected"], p["published"], p["other"], p["total"]) == (2, 1, 1, 1, 1, 6)
    assert p["direct_publish_success"] == 1 and p["direct_publish_failed"] == 1


def test_report_includes_all_four_stages(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "demand_gate",
                        types.SimpleNamespace(evaluate=lambda: {"signals": {"PIN_CLICKS": 3, "SALE": 1}}))
    crit = tmp_path / "crit.json"
    crit.write_text(json.dumps({"checkpoints": []}), encoding="utf-8")
    monkeypatch.setattr(f, "CRITERIA", crit)
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps({"products": [{"published": True}, {"published": False}]}), encoding="utf-8")
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"items": [{"status": "READY"}]}), encoding="utf-8")
    led = tmp_path / "l.jsonl"
    led.write_text(json.dumps({"event_type": "pin_attempt", "status": "SUCCESS"}) + "\n", encoding="utf-8")
    monkeypatch.setattr(f, "REGISTRY", reg)
    monkeypatch.setattr(f, "QUEUE", q)
    monkeypatch.setattr(f, "PUBLISH_LEDGER", led)
    offers = tmp_path / "off.json"
    offers.write_text(json.dumps({"offers": []}), encoding="utf-8")
    monkeypatch.setattr(f, "OFFERS", offers)
    r = f.report(today=date(2026, 12, 11))
    st = r["stages"]
    assert st["production"]["published"] == 1 and st["production"]["products_total"] == 2
    assert st["publishing"]["ready"] == 1 and st["publishing"]["direct_publish_success"] == 1
    assert st["selling"]["sales"] == 1
    assert "monitoring" in st and "coverage" in st

def _cov_files(tmp_path, reg, offers, queue):
    r = tmp_path / "reg.json"; r.write_text(json.dumps({"products": reg}), encoding="utf-8")
    o = tmp_path / "off.json"; o.write_text(json.dumps({"offers": offers}), encoding="utf-8")
    q = tmp_path / "q.json"; q.write_text(json.dumps({"items": queue}), encoding="utf-8")
    return r, o, q


def test_catalog_pin_coverage_joins_urls_and_excludes_rejected(tmp_path):
    reg = [{"internal_id": "A", "url": "https://g/l/a/", "published": True},
           {"internal_id": "B", "url": "https://g/l/b", "published": True},
           {"internal_id": "C", "url": "https://g/l/c", "published": True},
           {"internal_id": "D", "url": "https://g/l/d", "published": False}]
    offers = [{"offer_id": "A", "url": "https://g/l/a"},
              {"offer_id": "B", "url": "https://g/l/b?x=1"},
              {"offer_id": "C", "url": "https://g/l/c"}]
    queue = [{"offer_id": "A", "status": "READY"},
             {"offer_id": "B", "status": "HELD_MANUAL_POST"},
             {"offer_id": "C", "status": "REJECTED"}]
    r, o, q = _cov_files(tmp_path, reg, offers, queue)
    c = f.catalog_pin_coverage(r, o, q)
    assert c["published_total"] == 3 and c["covered"] == 2 and c["gap"] == 1 and c["no_offer"] == 0
    assert c["gaps"][0]["offer_id"] == "C"


def test_catalog_pin_coverage_counts_product_without_offer(tmp_path):
    reg = [{"internal_id": "X", "url": "https://g/l/x", "published": True}]
    r, o, q = _cov_files(tmp_path, reg, [], [])
    c = f.catalog_pin_coverage(r, o, q)
    assert c["published_total"] == 1 and c["no_offer"] == 1 and c["covered"] == 0 and c["gap"] == 0


def test_catalog_pin_coverage_missing_source_is_none_not_zero(tmp_path):
    c = f.catalog_pin_coverage(tmp_path / "nope.json", tmp_path / "nope2.json", tmp_path / "nope3.json")
    assert c["published_total"] is None and c["covered"] is None
