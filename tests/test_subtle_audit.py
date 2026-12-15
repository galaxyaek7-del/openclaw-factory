import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import subtle_audit as a  # noqa: E402


def test_empty_drift_is_not_a_finding(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "product_registry.json").write_text(json.dumps(
        {"drift": {"live_missing_from_catalog": [], "duplicate_live_titles": ["X"]}, "products": []}), encoding="utf-8")
    f = a.check_registry(tmp_path)
    assert len(f) == 1 and "duplicate_live_titles" in f[0]["what"]


def test_drafts_and_zero_sales_are_not_registry_drift(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "product_registry.json").write_text(json.dumps({
        "drift": {
            "unpublished_on_platform": ["GR-1", "GR-2"],
            "published_zero_sales_past_threshold": ["B13-001"],
            "qa_passed_not_listed": ["B99-001"],
            "catalog_rows_not_live": ["GR-X"],
        },
        "products": [],
    }), encoding="utf-8")
    f = a.check_registry(tmp_path)
    assert all("unpublished_on_platform" not in x["what"] for x in f)
    assert not any(x["severity"] == "MEDIUM" and "zero sales" in x["what"] for x in f)
    assert any(x["severity"] == "INFO" and "zero sales past threshold" in x["what"] for x in f)
    assert any(x["severity"] == "INFO" and "QA-passed products not listed" in x["what"] for x in f)
    assert any(x["severity"] == "MEDIUM" and "catalog_rows_not_live" in x["what"] for x in f)


def test_double_scheduled_pin_and_over_cap_day_are_high(tmp_path):
    (tmp_path / "data").mkdir()
    rows = [{"offer_id": "A", "scheduled_for": "2026-11-20"}] * 2 + [{"offer_id": f"P{i}", "scheduled_for": "2026-11-21"} for i in range(6)]
    (tmp_path / "data" / "pinterest_manual_posts.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    sev = [x["severity"] for x in a.check_pinterest(tmp_path, today=date(2026, 11, 7))]
    assert sev.count("HIGH") == 2


def test_dead_flag_is_reported(tmp_path):
    (tmp_path / ".env").write_text("GF_DEMAND_GATED=true\nGF_FREEZE_NEW_PRODUCTS=false\n", encoding="utf-8")
    assert any("no effect" in x["what"] for x in a.check_flags(tmp_path))


def test_missing_state_file_is_flagged(tmp_path):
    assert all(x["severity"] == "MEDIUM" for x in a.check_stale_state(tmp_path))


def test_connector_intake_staleness_points_at_a_session_round(tmp_path):
    # The headless loop cannot write this ledger; telling a session to check
    # "the loop step" sent it looking for code that does not exist.
    (tmp_path / "data").mkdir()
    p = tmp_path / "data" / "connector_intake.jsonl"
    p.write_text("", encoding="utf-8")
    old = time.time() - 100 * 3600
    os.utime(p, (old, old))
    row = next(x for x in a.check_stale_state(tmp_path, now=time.time()) if "connector_intake" in x["what"])
    assert "session connector round" in row["next"]
    assert "loop step" not in row["next"]


def test_daily_registry_syncs_the_catalog_before_rebuilding(tmp_path):
    import registry_daily as rd
    order = []
    summary = {"products": 1, "states": {}, "sales_total": 0, "drift_counts": {}}
    r = rd.run_once(today="2026-11-07", state_path=tmp_path / "s.json", catalog_sync=lambda: order.append("sync") or "added=2",
                    runner=lambda: order.append("registry") or (summary, {}))
    assert order == ["sync", "registry"] and "added=2" in r["detail"]
