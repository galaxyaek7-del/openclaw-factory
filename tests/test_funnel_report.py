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


# ── offer identity integrity (Phase 2/3) ─────────────────────────────────────

def _ident_files(tmp_path, reg, offers, queue=None, pins=None):
    r = tmp_path / "reg.json"; r.write_text(json.dumps({"products": reg}), encoding="utf-8")
    o = tmp_path / "off.json"; o.write_text(json.dumps({"offers": offers}), encoding="utf-8")
    q = tmp_path / "q.json"; q.write_text(json.dumps({"items": queue or []}), encoding="utf-8")
    p = tmp_path / "pins.json"; p.write_text(json.dumps({"pins": pins or {}}), encoding="utf-8")
    return r, o, q, p


def _live(oid="P1", url="https://g/l/p1", price=1500, cover="https://img/c.png", title="T"):
    return {"offer_id": oid, "type": "digital_product", "availability": "LIVE", "url": url,
            "price_cents": price, "currency": "USD", "title": title, "cover_url": cover}


def test_identity_clean_candidate_passes(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    r, o, q, p = _ident_files(tmp_path, reg, [_live()])
    a = f.offer_identity_audit(r, o, q, p)
    assert a["status"] == "OK" and a["summary"]["pass"] == 1 and a["summary"]["blocked"] == 0
    assert a["candidates"][0]["status"] == "PASS"


def test_identity_id_mismatch_blocks(tmp_path):
    reg = [{"internal_id": "OTHER", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    r, o, q, p = _ident_files(tmp_path, reg, [_live()])
    a = f.offer_identity_audit(r, o, q, p)
    assert a["candidates"][0]["status"] == "BLOCKED"
    assert a["candidates"][0]["reasons"][0]["code"] == "ID_MISMATCH"


def test_identity_url_and_price_mismatch_block(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/other", "price_cents": 1900, "published": True}]
    r, o, q, p = _ident_files(tmp_path, reg, [_live()])
    codes = {x["code"] for x in f.offer_identity_audit(r, o, q, p)["candidates"][0]["reasons"]}
    assert {"URL_MISMATCH", "PRICE_MISMATCH"} <= codes


def test_identity_live_offer_against_unpublished_registry_blocks(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": False}]
    r, o, q, p = _ident_files(tmp_path, reg, [_live()])
    codes = {x["code"] for x in f.offer_identity_audit(r, o, q, p)["candidates"][0]["reasons"]}
    assert "PUBLICATION_MISMATCH" in codes


def test_identity_duplicate_destination_blocks_both(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True},
           {"internal_id": "P2", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    offers = [_live("P1", title="Alpha"), _live("P2", title="Beta")]
    r, o, q, p = _ident_files(tmp_path, reg, offers)
    a = f.offer_identity_audit(r, o, q, p)
    assert a["summary"]["blocked"] == 2
    assert all("DUPLICATE_DESTINATION" in {x["code"] for x in c["reasons"]} for c in a["candidates"])


def test_identity_duplicate_live_title_blocks_both(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True},
           {"internal_id": "P2", "url": "https://g/l/p2", "price_cents": 1500, "published": True}]
    offers = [_live("P1", url="https://g/l/p1", title="Same"), _live("P2", url="https://g/l/p2", title="Same")]
    r, o, q, p = _ident_files(tmp_path, reg, offers)
    codes = [{x["code"] for x in c["reasons"]} for c in f.offer_identity_audit(r, o, q, p)["candidates"]]
    assert all("DUPLICATE_LIVE_TITLE" in c for c in codes)


def test_identity_no_image_is_a_hold(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    r, o, q, p = _ident_files(tmp_path, reg, [_live(cover=None)])
    a = f.offer_identity_audit(r, o, q, p)
    assert a["candidates"][0]["status"] == "HOLD"
    assert "NO_IMAGE" in {x["code"] for x in a["candidates"][0]["reasons"]}


def test_identity_pin_image_satisfies_image_but_warns_no_storefront_cover(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    pins = {"P1": {"public_url": "https://img/pin.jpg"}}
    r, o, q, p = _ident_files(tmp_path, reg, [_live(cover=None)], pins=pins)
    c = f.offer_identity_audit(r, o, q, p)["candidates"][0]
    assert c["status"] == "PASS"
    assert {w["code"] for w in c["warnings"]} == {"NO_STOREFRONT_COVER"}


def _ready(oid, link):
    return {"offer_id": oid, "status": "READY", "call": {"info": json.dumps({"pinterestData": {"pinLink": link}})}}


def test_identity_tracking_invalid_is_a_hold(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    q_item = _ready("P1", "https://g/l/p1?utm_source=pinterest")  # no utm_content
    r, o, q, p = _ident_files(tmp_path, reg, [_live()], queue=[q_item])
    a = f.offer_identity_audit(r, o, q, p)
    assert a["candidates"][0]["status"] == "HOLD"
    assert "TRACKING_INVALID" in {x["code"] for x in a["candidates"][0]["reasons"]}


def test_identity_valid_tracking_passes(tmp_path):
    reg = [{"internal_id": "P1", "url": "https://g/l/p1", "price_cents": 1500, "published": True}]
    link = "https://g/l/p1?utm_source=pinterest&utm_medium=social_organic&utm_content=p1-pinterest-v1"
    q_item = _ready("P1", link)
    r, o, q, p = _ident_files(tmp_path, reg, [_live()], queue=[q_item])
    c = f.offer_identity_audit(r, o, q, p)["candidates"][0]
    assert c["status"] == "PASS" and c["checks"].get("TRACKING") is True


def test_identity_missing_source_is_unknown(tmp_path):
    a = f.offer_identity_audit(tmp_path / "nope.json", tmp_path / "nope2.json")
    assert a["status"] == "UNKNOWN" and a["candidates"] == []


# ── attribution / feedback (Phase 5) ─────────────────────────────────────────

def _attr_files(tmp_path, queue, ledger_rows, manual_rows, reg_products, x_rows):
    q = tmp_path / "q.json"; q.write_text(json.dumps({"items": queue}), encoding="utf-8")
    led = tmp_path / "led.jsonl"; led.write_text("\n".join(json.dumps(r) for r in ledger_rows), encoding="utf-8")
    man = tmp_path / "man.jsonl"; man.write_text("\n".join(json.dumps(r) for r in manual_rows), encoding="utf-8")
    reg = tmp_path / "reg.json"; reg.write_text(json.dumps({"products": reg_products}), encoding="utf-8")
    x = tmp_path / "x.json"; x.write_text(json.dumps(x_rows), encoding="utf-8")
    return q, led, man, reg, x


def test_attribution_keeps_prepared_apart_from_verified_published(tmp_path):
    q, led, man, reg, x = _attr_files(
        tmp_path,
        [{"status": "READY"}, {"status": "READY"}, {"status": "PUBLISHED"}, {"status": "HELD_MANUAL_POST"}],
        [{"event_type": "pin_attempt", "status": "SUCCESS"}, {"event_type": "pin_attempt", "status": "FAILED"}],
        [{"offer_id": "P1"}],
        [{"published": True, "sales_count": 0}],
        [{"status": "blocked-payment"}],
    )
    a = f.attribution_readout(sales=0, clicks=None, measured=None, queue_path=q, ledger_path=led,
                              manual_path=man, registry_path=reg, x_queue_path=x)
    p = a["channels"]["pinterest"]
    assert p["prepared"]["value"] == 2 and p["verified_published"]["value"] == 1   # never conflated
    assert p["submitted_direct"]["value"] == 1 and p["failed_direct"]["value"] == 1
    assert p["submitted_manual"]["value"] == 1
    assert p["link_clicks"]["value"] is None and p["link_clicks"]["evidence_class"] == "UNKNOWN"
    assert a["channels"]["gumroad"]["verified_sales"] == {"value": 0, "evidence_class": "OBSERVED",
                                                          "source": "demand_gate SALE signal"}
    assert a["channels"]["x"]["prepared"]["value"] == 1 and a["channels"]["x"]["note"]


def test_attribution_measured_zero_clicks_is_observed_zero_not_unknown(tmp_path):
    q, led, man, reg, x = _attr_files(tmp_path, [], [], [], [], [])
    a = f.attribution_readout(sales=0, clicks=0, measured=True, queue_path=q, ledger_path=led,
                              manual_path=man, registry_path=reg, x_queue_path=x)
    lc = a["channels"]["pinterest"]["link_clicks"]
    assert lc["value"] == 0 and lc["evidence_class"] == "OBSERVED"


def test_attribution_missing_ledger_is_unknown_not_zero(tmp_path):
    q, man, reg, x = (tmp_path / "q.json", tmp_path / "man.jsonl", tmp_path / "reg.json", tmp_path / "x.json")
    q.write_text("{}", encoding="utf-8"); man.write_text("", encoding="utf-8")
    reg.write_text("{}", encoding="utf-8"); x.write_text("null", encoding="utf-8")
    a = f.attribution_readout(queue_path=q, ledger_path=tmp_path / "absent.jsonl",
                              manual_path=man, registry_path=reg, x_queue_path=x)
    assert a["channels"]["pinterest"]["submitted_direct"]["evidence_class"] == "UNKNOWN"
