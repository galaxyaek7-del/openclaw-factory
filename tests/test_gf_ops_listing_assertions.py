"""Cycle 96 — pure listing-integrity assertions (GPSR format mismatch, B12 stale price)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import listing_assertions as la  # noqa: E402


class TestGpsrFormatMismatch(unittest.TestCase):
    def test_pdf_planner_claim_with_only_pdf_guide_is_critical(self):
        findings = la.detect_deliverable_format_mismatch(
            "Includes the guide plus a PDF cost planner to track your costs.",
            [{"name": "gpsr_guide.pdf"}],
        )
        codes = {f["code"] for f in findings}
        self.assertIn("D2_FORMAT_MISMATCH", codes)
        self.assertIn("D1_MISSING_DELIVERABLE", codes)

    def test_correct_xlsx_companion_reports_nothing(self):
        findings = la.detect_deliverable_format_mismatch(
            "Includes the guide plus an XLSX cost planner.",
            [{"name": "guide.pdf"}, {"name": "cost_planner.xlsx"}],
        )
        self.assertEqual(findings, [])

    def test_guide_only_without_claim_is_clean(self):
        findings = la.detect_deliverable_format_mismatch(
            "A 6-page action kit.", [{"name": "guide.pdf"}],
        )
        self.assertEqual(findings, [])


class TestStalePrice(unittest.TestCase):
    def test_stale_29_flaggged_for_1499_product(self):
        findings = la.detect_stale_price("Only $29 today, normally more.", 14.99)
        self.assertTrue(any(f["code"] == "STALE_PRICE" for f in findings))

    def test_matching_price_is_clean(self):
        findings = la.detect_stale_price("Only $14.99 today.", 14.99)
        self.assertEqual(findings, [])

    def test_zero_anchor_ignored(self):
        findings = la.detect_stale_price("Free to start ($0), then $14.99.", 14.99)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
