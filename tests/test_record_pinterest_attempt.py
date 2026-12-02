"""The submission read-back CLI: it records the connector's reply and refuses to
record the same offer as created twice. Fixtures only; no network, no connector."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from social_distribution import metricool  # noqa: E402
import record_pinterest_attempt as rpa  # noqa: E402

BRAND = {"brand_id": 6965613, "connected_networks": {"pinterest": "galaxyaek7"}}
NOW = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)
OFFER = {"offer_id": "B14-001", "title": "13-Week Cash Flow Forecast",
         "pin_text": "See every week's cash position for the next quarter. $19, one-time purchase.",
         "url": "https://aekraft.gumroad.com/l/dliccs", "price_cents": 1900,
         "cover_url": "https://img.example/c.png", "eligibility": {"status": "ELIGIBLE", "reasons": []}}


def build():
    return metricool.build_pinterest_review_post(offer=OFFER, board_id="1234567890123456789",
                                                 when_local="2026-10-27T10:00:00", tz="Europe/Paris",
                                                 reviewers="founder@example.com", brand_record=BRAND, now=NOW)


class TestRecordAttempt(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)
        self.ledger = self.td / "a.jsonl"
        self.batch = self.td / "batch.json"
        self.batch.write_text(json.dumps({"items": [{"n": 1, "offer_id": "B14-001",
                                                     "ledger_offer_id": "b14-001", "call": build()}]}),
                              encoding="utf-8")

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rpa.main(["--batch", str(self.batch), "--attempts-path", str(self.ledger), *args])
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_records_by_n_and_keeps_the_offer_id(self):
        code, row = self.run_cli("--n", "1", "--post-id", "P1", "--response", "ok", "--verified-by", "read-back")
        self.assertEqual(code, 0)
        self.assertEqual(row["action"], "recorded")
        self.assertEqual(row["offer_id"], "b14-001")
        self.assertTrue(metricool.read_attempts(self.ledger)[0]["created"])

    def test_refuses_a_second_created_record_for_the_same_offer(self):
        self.run_cli("--n", "1", "--post-id", "P1", "--response", "ok", "--verified-by", "read-back")
        code, row = self.run_cli("--offer-id", "b14-001", "--post-id", "P2", "--response", "ok", "--verified-by", "read-back")
        self.assertEqual(code, 1)
        self.assertEqual(row["action"], "refused")
        self.assertEqual(len(metricool.read_attempts(self.ledger)), 1)

    def test_not_created_is_recorded_and_stays_eligible(self):
        code, row = self.run_cli("--n", "1", "--response", "rejected: not in the future",
                                 "--verified-by", "connector", "--not-created")
        self.assertEqual(code, 0)
        self.assertFalse(row["created"])
        code, _ = self.run_cli("--n", "1", "--post-id", "P9", "--response", "ok", "--verified-by", "read-back")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
