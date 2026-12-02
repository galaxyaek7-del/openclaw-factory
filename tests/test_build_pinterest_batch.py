"""The batch builder: future slots only, reachable images only, consecutive days,
and the exact connector payload copied from the queue. Fixtures only; no network."""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_pinterest_batch as bpb  # noqa: E402

TZ = ZoneInfo("Europe/Paris")


def item(oid, when, status="READY"):
    call = {"blogId": "6965613", "date": when + "+01:00", "approvalSystem": "any", "reviewers": "f@example.com",
            "notify": True, "info": json.dumps({
                "text": "t", "providers": [{"network": "pinterest"}], "media": [f"https://img.example/{oid}.jpg"],
                "autoPublish": True, "publicationDate": {"dateTime": when, "timezone": "Europe/Paris"},
                "pinterestData": {"boardId": "1234567890123456789", "pinTitle": "x", "pinLink": "https://aekraft.gumroad.com/l/x?utm_content=x"}})}
    return {"offer_id": oid, "title": oid, "image": f"https://img.example/{oid}.jpg", "when_local": when,
            "status": status, "call": call}


class TestBuildBatch(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)
        self.q = self.td / "q.json"
        self.out = self.td / "b.json"
        p = mock.patch.object(bpb, "QUEUE", self.q)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(bpb, "check_image", lambda u: (200, "image/jpeg"))
        q.start()
        self.addCleanup(q.stop)

    def write_queue(self, items):
        self.q.write_text(json.dumps({"items": items}), encoding="utf-8")

    def test_keeps_future_rows_with_consecutive_slots_and_ledger_id(self):
        self.write_queue([item("B14-002", "2099-01-02T10:00:00"), item("B14-001", "2099-01-01T10:00:00"),
                          item("B14-003", "2099-01-03T10:00:00")])
        doc = bpb.build(limit=2, out=self.out)
        self.assertEqual([i["offer_id"] for i in doc["items"]], ["B14-001", "B14-002"])
        self.assertEqual([i["n"] for i in doc["items"]], [1, 2])
        self.assertEqual(doc["items"][0]["ledger_offer_id"], "b14-001")
        self.assertEqual(doc["count"], 2)
        self.assertIn("record_pinterest_attempt.py", doc["record_after_submit"])

    def test_past_slot_and_unreachable_image_are_dropped(self):
        self.write_queue([item("OLD", "2020-01-01T10:00:00"), item("BAD", "2099-01-01T10:00:00"),
                          item("OK", "2099-01-02T10:00:00")])
        with mock.patch.object(bpb, "check_image", lambda u: (404, "") if "BAD" in u else (200, "image/jpeg")):
            doc = bpb.build(limit=25, out=self.out)
        self.assertEqual([i["offer_id"] for i in doc["items"]], ["OK"])
        self.assertEqual(doc["skipped_past_slot"], 1)
        self.assertEqual(doc["skipped_image_unverified"], 1)

    def test_only_ready_rows_are_used(self):
        self.write_queue([item("R", "2099-01-01T10:00:00"), item("X", "2099-01-02T10:00:00", status="REJECTED")])
        doc = bpb.build(limit=25, out=self.out)
        self.assertEqual([i["offer_id"] for i in doc["items"]], ["R"])

    def test_explicit_offers_override_order_and_dates(self):
        self.write_queue([item("B14-001", "2099-01-01T10:00:00"),
                          item("B14-006", "2099-01-03T10:00:00"),
                          item("B15-007", "2099-01-05T10:00:00")])
        doc = bpb.build(limit=2, out=self.out, offers=["B15-007", "B14-001"], start=date(2099, 2, 1))
        self.assertEqual([i["offer_id"] for i in doc["items"]], ["B15-007", "B14-001"])
        self.assertEqual([i["scheduled_local"] for i in doc["items"]],
                         ["2099-02-01T10:00:00", "2099-02-02T10:00:00"])
        first = doc["items"][0]
        self.assertEqual(first["call"]["date"], "2099-02-01T10:00:00+01:00")
        self.assertEqual(json.loads(first["call"]["info"])["publicationDate"]["dateTime"],
                         "2099-02-01T10:00:00")
        blob = json.dumps(first["call"], sort_keys=True, ensure_ascii=False,
                          separators=(",", ":")).encode()
        self.assertEqual(first["payload_sha256"], hashlib.sha256(blob).hexdigest())

    def test_explicit_offer_that_is_not_ready_is_an_error(self):
        self.write_queue([item("B14-001", "2099-01-01T10:00:00")])
        with self.assertRaises(ValueError):
            bpb.build(limit=1, out=self.out, offers=["B14-999"], start=date(2099, 2, 1))


if __name__ == "__main__":
    unittest.main()
