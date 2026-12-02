"""The next-call printer / pre-session check. Fixtures only; no network, no connector."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from social_distribution import metricool  # noqa: E402
import pinterest_next_call as nc  # noqa: E402

TZ = ZoneInfo("Europe/Paris")


def item(n, oid, when):
    return {"n": n, "offer_id": oid, "ledger_offer_id": oid.lower(), "scheduled_local": when,
            "image_url": f"https://img.example/{oid}.jpg",
            "call": {"blogId": "6965613", "date": when + "+01:00", "approvalSystem": "any",
                     "reviewers": "f@example.com", "notify": True,
                     "info": json.dumps({"text": "t", "providers": [{"network": "pinterest"}],
                                         "media": [f"https://img.example/{oid}.jpg"], "autoPublish": True,
                                         "publicationDate": {"dateTime": when, "timezone": "Europe/Paris"},
                                         "pinterestData": {"boardId": "1234567890123456789", "pinTitle": "x",
                                                           "pinLink": "https://aekraft.gumroad.com/l/x?utm_content=" + oid.lower() + "-pinterest-v1"}})},
            "_when": when}


class TestNextCall(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)
        self.batch = self.td / "b.json"
        self.ledger = self.td / "a.jsonl"

    def write(self, items):
        self.batch.write_text(json.dumps({"items": items}), encoding="utf-8")

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = nc.main(["--batch", str(self.batch), "--attempts-path", str(self.ledger), *args])
        return code, json.loads(out.getvalue())

    def future(self, days=1):
        return (datetime.now(TZ).date().isoformat())

    def test_check_go_then_done_after_recording(self):
        self.write([item(1, "B14-001", "2099-01-01T10:00:00")])
        code, out = self.run_cli("--check")
        self.assertEqual((code, out["verdict"], out["remaining"]), (0, "GO", 1))
        metricool.record_attempt(item(1, "B14-001", "2099-01-01T10:00:00")["call"], created=True,
                                 response="ok", post_id="P1", verified_by="t", attempts_path=self.ledger)
        code, out = self.run_cli("--check")
        self.assertEqual((code, out["verdict"], out["remaining"]), (2, "DONE", 0))

    def test_stale_slot_is_no_go_and_never_returned(self):
        self.write([item(1, "OLD", "2020-01-01T10:00:00"), item(2, "NEW", "2099-01-01T10:00:00")])
        code, out = self.run_cli("--check")
        self.assertEqual((code, out["verdict"], out["stale_slots"]), (1, "NO-GO", 1))
        code, out = self.run_cli("--next")
        self.assertEqual(out["offer_id"], "NEW")

    def test_next_emits_the_exact_call_and_the_record_command(self):
        self.write([item(1, "B14-001", "2099-01-01T10:00:00")])
        code, out = self.run_cli("--next")
        self.assertEqual(code, 0)
        self.assertEqual(out["call"]["blogId"], "6965613")
        self.assertIn("record_pinterest_attempt.py", out["after_success"])
        self.assertIn("--n 1", out["after_success"])

    def test_all_lists_only_unrecorded(self):
        self.write([item(1, "A", "2099-01-01T10:00:00"), item(2, "B", "2099-01-02T10:00:00")])
        metricool.record_attempt(item(1, "A", "2099-01-01T10:00:00")["call"], created=True,
                                 response="ok", post_id="P1", verified_by="t", attempts_path=self.ledger)
        code, out = self.run_cli("--all")
        self.assertEqual([r["offer_id"] for r in out], ["B"])


if __name__ == "__main__":
    unittest.main()
