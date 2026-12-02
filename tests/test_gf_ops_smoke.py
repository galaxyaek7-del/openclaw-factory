"""Cycle 97 — smoke-test harness: missing credentials / unreachable deps must
produce an explicit, understandable failure, never a fabricated success."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import alerts, gumroad_audit, n8n_health, website_integrity  # noqa: E402


class TestExplicitFailureNotFabrication(unittest.TestCase):
    def test_gumroad_without_token_is_unavailable(self):
        rep = gumroad_audit.build_report(token=None, list_products_fn=lambda t: [],
                                         get_sales_fn=lambda t: [])
        self.assertEqual(rep["products"]["status"], "UNAVAILABLE")
        self.assertIn("reason", rep["products"])

    def test_n8n_missing_db_is_unavailable(self):
        rep = n8n_health.build_report(db_path=str(Path(tempfile.gettempdir()) / "no_such.sqlite"))
        self.assertEqual(rep["status"], "UNAVAILABLE")
        self.assertEqual(rep["reason"], "n8n database not found")

    def test_alerts_sender_exception_falls_back_not_success(self):
        d = Path(tempfile.mkdtemp())

        def boom(_text):
            raise RuntimeError("telegram down")
        rec = alerts.send_alert(subject="s", body="b", category="T", sender=boom,
                                dedupe_path=str(d / "d.json"), fallback_path=str(d / "f.jsonl"))
        self.assertFalse(rec["delivered"])
        self.assertTrue(rec["fallback_written"])

    def test_website_unreachable_reported_not_raised(self):
        r = website_integrity.fetch("http://127.0.0.1:1/definitely-not-listening")
        self.assertFalse(r["ok"])
        self.assertIsNotNone(r["error"])


if __name__ == "__main__":
    unittest.main()
