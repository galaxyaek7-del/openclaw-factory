"""Cycle 96 — GF-OPS-DAILY-CONTROL aggregation, labelling, and missing!=zero."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import ops_daily_control as odc  # noqa: E402


def _website(unreachable=None, og=None, missing=None):
    return {"pages": [{"path": "index.html", "ok": True}],
            "pages_unreachable": unreachable or [],
            "pages_redirected": [], "og_issues": og or {},
            "missing_from_sitemap": missing or [], "broken_internal_links": []}


def _gumroad(status="OK", reason=None, zero=None, sales="OK"):
    return {"products": {"status": status, "count": 79, "reason": reason,
                         "published_without_file": zero or []},
            "sales": {"status": sales, "count": 0, "reason": None if sales == "OK" else "boom"}}


def _n8n(status="OK", cats=None, reason=None, **kw):
    out = {"status": status, "error_categories": cats or {}, "reason": reason}
    out.update(kw)
    return out


class TestLabels(unittest.TestCase):
    def test_all_pass(self):
        probes = {"website": _website(), "gumroad": _gumroad(), "n8n": _n8n()}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"], {"website": "PASS", "gumroad": "PASS", "n8n": "PASS"})
        self.assertEqual(rec["overall"], "PASS")

    def test_website_fail_on_unreachable(self):
        probes = {"website": _website(unreachable=["products.html"]),
                  "gumroad": _gumroad(), "n8n": _n8n()}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["website"], "FAIL")

    def test_gumroad_blocked_when_unavailable(self):
        probes = {"website": _website(), "gumroad": _gumroad(status="UNAVAILABLE", reason="no token"),
                  "n8n": _n8n()}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["gumroad"], "BLOCKED")

    def test_gumroad_hold_when_published_without_file(self):
        probes = {"website": _website(), "gumroad": _gumroad(zero=["IW58tt"]),
                  "n8n": _n8n()}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["gumroad"], "HOLD")

    def test_n8n_fail_on_error_categories(self):
        probes = {"website": _website(), "gumroad": _gumroad(),
                  "n8n": _n8n(cats={"ENV_ACCESS_DENIED": 3})}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["n8n"], "FAIL")
        self.assertEqual(rec["overall"], "FAIL")

    def test_n8n_missing_not_zero(self):
        probes = {"website": _website(), "gumroad": _gumroad(),
                  "n8n": _n8n(status="UNAVAILABLE", reason="db not found")}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["n8n"], "MISSING")

    def test_n8n_historical_errors_do_not_fail_current_health(self):
        probes = {"website": _website(), "gumroad": _gumroad(),
                  "n8n": _n8n(cats={"NodeApiError": 3}, current_error_categories={},
                              active_workflows=3, unverified_active_workflows=[])}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["n8n"], "PASS")

    def test_n8n_current_error_still_fails(self):
        probes = {"website": _website(), "gumroad": _gumroad(),
                  "n8n": _n8n(cats={"NodeApiError": 3}, current_error_categories={"NodeApiError": 1},
                              active_workflows=3)}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["n8n"], "FAIL")

    def test_n8n_hold_when_active_workflow_has_no_evidence(self):
        probes = {"website": _website(), "gumroad": _gumroad(),
                  "n8n": _n8n(current_error_categories={}, active_workflows=2,
                              unverified_active_workflows=[{"name": "01_Market_Scout",
                                                            "reason": "no execution evidence"}])}
        rec = odc.build_record(probes=probes, store_dir=tempfile.mkdtemp())
        self.assertEqual(rec["labels"]["n8n"], "HOLD")
        self.assertEqual(rec["overall"], "HOLD")

    def test_record_written_to_dated_file(self):
        d = tempfile.mkdtemp()
        probes = {"website": _website(), "gumroad": _gumroad(), "n8n": _n8n()}
        rec = odc.build_record(probes=probes, store_dir=d)
        path = Path(rec["record_path"])
        self.assertTrue(path.exists())
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["labels"]["website"], "PASS")


if __name__ == "__main__":
    unittest.main()
