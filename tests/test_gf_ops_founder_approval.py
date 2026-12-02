"""Cycle 96 — GF-FOUNDER-APPROVAL-QUEUE durability, scoping, and secret refusal."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import founder_approval as fa  # noqa: E402

ITEM = dict(
    action="attach_file", target="gumroad:fetmu",
    change="attach books/gpsr_eu_seller_cost_planner.xlsx",
    reason="listing promises a planner that is not delivered",
    expected_effect="deliverable matches the listing claim",
    risk="low; founder-only, reversible by removing the attachment",
    validation_plan="GET /products/:id shows 2 files; re-run gpsr assertion",
    rollback="remove the attached file in the Gumroad UI",
)


class TestFounderApproval(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp()) / "approvals.jsonl"

    def test_add_and_list(self):
        item = fa.add_item(store=str(self.store), **ITEM)
        self.assertEqual(len(item["item_id"]), 12)
        self.assertEqual(item["status"], "PENDING")
        self.assertEqual(len(fa.list_items(str(self.store))), 1)
        self.assertEqual(len(fa.pending(str(self.store))), 1)

    def test_missing_field_rejected(self):
        bad = dict(ITEM)
        bad["rollback"] = "   "
        with self.assertRaises(ValueError):
            fa.add_item(store=str(self.store), **bad)

    def test_secret_refused(self):
        bad = dict(ITEM)
        bad["change"] = "use token pdl_live_ABCDEFGHIJKLMNOP"
        with self.assertRaises(ValueError):
            fa.add_item(store=str(self.store), **bad)

    def test_set_status_requires_exact_id(self):
        item = fa.add_item(store=str(self.store), **ITEM)
        with self.assertRaises(KeyError):
            fa.set_status("deadbeef1234", "APPROVED", store=str(self.store))
        fa.set_status(item["item_id"], "APPROVED", store=str(self.store))
        self.assertEqual(fa.pending(str(self.store)), [])
        state = fa.latest_by_id(str(self.store))[item["item_id"]]
        self.assertEqual(state["status"], "APPROVED")

    def test_invalid_status_rejected(self):
        item = fa.add_item(store=str(self.store), **ITEM)
        with self.assertRaises(ValueError):
            fa.set_status(item["item_id"], "EXECUTE_NOW", store=str(self.store))

    def test_log_is_append_only(self):
        item = fa.add_item(store=str(self.store), **ITEM)
        fa.set_status(item["item_id"], "REJECTED", store=str(self.store))
        self.assertEqual(len(fa.list_items(str(self.store))), 2)


if __name__ == "__main__":
    unittest.main()
