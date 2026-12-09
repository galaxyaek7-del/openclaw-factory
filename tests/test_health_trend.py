"""Tests for health_trend.py (Global Trust & Resilience Layer, Round 1,
2026-07-29): the Python-side mirror of lib/health_trend.js's real
detection logic.

Runs with stdlib unittest. Never touches the real
data/health_snapshots.jsonl -- every test passes an explicit temp path.

    python -m unittest tests.test_health_trend -v
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_FACTORY_ROOT = Path(__file__).resolve().parent.parent
if str(_FACTORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_FACTORY_ROOT))

import health_trend as ht


def _temp_path():
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    os.remove(path)
    return path


def _write_snapshots(path, statuses, at=None):
    # Fresh by default: lib/health_trend.js appends `now` every tick, and the
    # freshness gate (DEFAULT_MAX_WINDOW_AGE_MS) would otherwise reject a
    # fixture dated 2026-07-29 as a stale window.
    stamp = at or datetime.now(timezone.utc).isoformat()
    with open(path, 'w', encoding='utf-8') as f:
        for s in statuses:
            f.write(json.dumps({"at": stamp, "status": s}) + "\n")


class BaseHealthTrendTest(unittest.TestCase):
    def setUp(self):
        self.path = _temp_path()

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)


class TestReadHealthSnapshots(BaseHealthTrendTest):
    def test_missing_file_is_honestly_empty(self):
        # _temp_path() in setUp already ensures the file does not exist.
        self.assertEqual(ht.read_health_snapshots(self.path), [])

    def test_corrupt_line_is_skipped_never_crashes(self):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write('{"at":"x","status":"healthy"}\n')
            f.write('not valid json\n')
            f.write('{"at":"y","status":"degraded"}\n')
        entries = ht.read_health_snapshots(self.path)
        self.assertEqual(len(entries), 2)


class TestDetectHealthDegradation(BaseHealthTrendTest):
    def test_fewer_than_window_size_is_honestly_not_degrading(self):
        _write_snapshots(self.path, ["critical"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertFalse(result["degrading"])
        self.assertIn("أقل من", result["reason"])

    def test_strictly_worsening_trend_is_flagged(self):
        _write_snapshots(self.path, ["healthy", "degraded", "critical"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])
        self.assertIn("تزداد سوءاً", result["reason"])

    def test_sustained_unhealthy_is_flagged_even_without_worsening(self):
        _write_snapshots(self.path, ["degraded", "critical", "degraded"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])
        self.assertIn("غير سليمة", result["reason"])

    def test_stable_healthy_history_is_honestly_not_degrading(self):
        _write_snapshots(self.path, ["healthy", "healthy", "healthy"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertFalse(result["degrading"])

    def test_invalid_status_in_window_is_honestly_not_degrading(self):
        _write_snapshots(self.path, ["healthy", "not_a_real_status", "critical"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertFalse(result["degrading"])


class TestWarningStatusIsKnown(BaseHealthTrendTest):
    """Regression: `warning` is a real GET /health status (Reality Scorecard
    override, server.js:6392-6394). It was missing from SEVERITY_RANK, so
    lib/health_trend.js rejected it on every tick and the history froze at
    2026-08-08 -- 123 days with zero recordings."""

    def test_warning_is_ranked(self):
        self.assertIn("warning", ht.SEVERITY_RANK)

    def test_rank_order_is_healthy_lt_warning_lt_degraded_lt_critical(self):
        r = ht.SEVERITY_RANK
        self.assertLess(r["healthy"], r["warning"])
        self.assertLess(r["warning"], r["degraded"])
        self.assertLess(r["degraded"], r["critical"])

    def test_window_of_warning_readings_is_computed_not_rejected(self):
        _write_snapshots(self.path, ["warning", "warning", "warning"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])
        self.assertIn("غير سليمة", result["reason"])

    def test_healthy_to_warning_to_degraded_is_a_real_worsening_trend(self):
        _write_snapshots(self.path, ["healthy", "warning", "degraded"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])
        self.assertIn("تزداد سوءاً", result["reason"])

    def test_repeated_warning_is_sustained_unhealthy_not_worsening(self):
        # Ranks 1,1,2 are not strictly increasing, so this must be reported
        # as sustained-unhealthy -- never dressed up as a worsening trend.
        _write_snapshots(self.path, ["warning", "warning", "degraded"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])
        self.assertIn("غير سليمة", result["reason"])
        self.assertNotIn("تزداد سوءاً", result["reason"])


class TestFreshnessGate(BaseHealthTrendTest):
    """A complete window can still be months old. Presenting it as the
    current trend is a lie, so the gate fails closed with the real age."""

    def test_stale_window_is_honestly_not_degrading(self):
        old = (datetime.now(timezone.utc) - timedelta(days=123)).isoformat()
        _write_snapshots(self.path, ["degraded", "degraded", "degraded"], at=old)
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertFalse(result["degrading"])
        self.assertIn("نافذة قديمة", result["reason"])

    def test_fresh_window_is_still_evaluated(self):
        _write_snapshots(self.path, ["degraded", "degraded", "degraded"])
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertTrue(result["degrading"])

    def test_unparseable_timestamp_is_honestly_not_degrading(self):
        _write_snapshots(self.path, ["degraded", "degraded", "degraded"], at="not-a-time")
        result = ht.detect_health_degradation(self.path, window_size=3)
        self.assertFalse(result["degrading"])
        self.assertIn("بلا زمن", result["reason"])

    def test_default_max_age_is_24h(self):
        self.assertEqual(ht.DEFAULT_MAX_WINDOW_AGE_MS, 24 * 60 * 60 * 1000)


if __name__ == "__main__":
    unittest.main()
