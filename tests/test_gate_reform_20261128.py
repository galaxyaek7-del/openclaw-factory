#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for Founder Gate Reform (2026-11-28):
1. Advisory profit_score does not block.
2. Publish without per-item approval is rejected.
3. Launch checklist requires all three conditions.
4. Gates lock state & signature validation.
"""

import unittest
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch, mock_open

import inspectors
from channels.write_gate import check_write_authorization

class TestGateReform20261128(unittest.TestCase):

    def test_01_advisory_profit_score_does_not_block(self):
        with patch("profit_oracle.score_opportunity", return_value={"profit_score": 25, "verdict": "POOR"}):
            with patch("economics.evaluate", return_value={"approved": True, "reason": "OK"}):
                with patch("inspectors._is_duplicate", return_value=(False, None)):
                    with patch("inspectors._read_quarantined_niches", return_value=set()):
                        res = inspectors.audit_commercial("low profit niche", 19)
                        self.assertIn("profit_score", res)
                        self.assertEqual(res["profit_score"], 25)
                        self.assertNotIn("profit_score", " ".join(res["failures"]))

    def test_02_quarantine_is_advisory_not_blocker(self):
        with patch("profit_oracle.score_opportunity", return_value={"profit_score": 75, "verdict": "GOOD"}):
            with patch("economics.evaluate", return_value={"approved": True, "reason": "OK"}):
                with patch("inspectors._is_duplicate", return_value=(False, None)):
                    with patch("inspectors._read_quarantined_niches", return_value={"quarantined niche"}):
                        res = inspectors.audit_commercial("quarantined niche", 19)
                        self.assertFalse(any("not_previously_rejected" in f for f in res["failures"]))

    def test_03_publish_without_per_item_approval_rejected(self):
        with patch.dict(os.environ, {"FACTORY_LIVE_PUBLISH": "false"}):
            with patch("pathlib.Path.exists", return_value=False):
                decision = check_write_authorization("create_product", product_id="OFFER-999")
                self.assertFalse(decision.allowed)
                self.assertIn("no per-item dashboard approval", decision.reason)

    def test_04_publish_with_per_item_approval_allowed_by_gate(self):
        mock_data = json.dumps([{"offer_id": "OFFER-001", "status": "approved", "checklist": {"explicit_founder_approval": True}}])
        state_data = {"status": "VERIFIED", "at": "2026-11-28T12:00:00+00:00", "fingerprint_prefix": "fp123"}
        orig_exists = Path.exists
        orig_open = open

        def fake_exists(p):
            if "offer_registry.json" in str(p) or "gumroad_auth_state.json" in str(p):
                return True
            return orig_exists(p)

        def fake_open(file, *args, **kwargs):
            if "offer_registry.json" in str(file):
                return mock_open(read_data=mock_data)(file, *args, **kwargs)
            if "gumroad_auth_state.json" in str(file):
                return mock_open(read_data=json.dumps(state_data))(file, *args, **kwargs)
            return orig_open(file, *args, **kwargs)

        t_now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc).timestamp()

        with patch.dict(os.environ, {"FACTORY_LIVE_PUBLISH": "false"}):
            with patch("pathlib.Path.exists", new=fake_exists):
                with patch("builtins.open", side_effect=fake_open):
                    with patch("gumroad_auth_watch.credential_fingerprint", return_value="fp123"):
                        decision = check_write_authorization("create_product", product_id="OFFER-001", now=t_now)
                        self.assertTrue(decision.allowed)

    def test_05_launch_checklist_conditions(self):
        lock_path = Path(__file__).resolve().parent.parent / "data" / "gates.lock.json"
        self.assertTrue(lock_path.exists())
        with open(lock_path, "r", encoding="utf-8") as f:
            lock_data = json.load(f)
        checklist = lock_data.get("gates", {}).get("launch_checklist", {})
        self.assertTrue(checklist.get("technical_tests_pass"))
        self.assertTrue(checklist.get("orchestrator_review"))
        self.assertTrue(checklist.get("explicit_founder_approval"))

if __name__ == "__main__":
    unittest.main()
