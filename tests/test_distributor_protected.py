"""Tests for distributor.py's operational product lock (Commercial Closure).

The live EU AI Act Compliance Toolkit must never be touched by automation
except through an explicit per-call founder opt-in (allow_protected=True).
Temp ledger/protection paths only — never production files, never network
(all arms under test are in-process stubs).

    python -m unittest discover -s tests -p "test_distributor_protected.py" -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

_FACTORY_ROOT = Path(__file__).resolve().parent.parent
if str(_FACTORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_FACTORY_ROOT))

import distributor
from distributor import _is_protected_product
from channels import registry
from channels.base_arm import ArmStatus, PublishResult
from schemas.product import Product


def _temp_path(suffix=".jsonl"):
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    os.remove(path)
    return path


class _StubArm:
    """Minimal registered arm: supports everything, records publish calls.

    Registered under a proven-arm name ("gumroad") so the pre-existing
    publish-protection gate (temp state) lets real-mode attempts through
    and the lock itself is the only variable under test.
    """

    name = "gumroad"

    def __init__(self):
        self.publish_calls = 0

    def status(self):
        return ArmStatus.READY

    def supports(self, product):
        return True

    def publish(self, product, dry_run=True):
        self.publish_calls += 1
        return PublishResult(ok=True, platform=self.name, product_id="stub-1",
                             url=None, error=None, dry_run=dry_run)


def _toolkit_product():
    return Product(
        title="EU AI Act Compliance Toolkit",
        subtitle="",
        description="toolkit",
        price_usd=155.0,
        file_path="/fake/path.pdf",
        cover_path=None,
        tags=[],
        language="en",
        source_id="2026-08-06T23:06:44.375628",
        raw_price_hint=155.0,
        needs_pricing=False,
        price_source="profit_raw",
    )


def _other_product():
    return Product(
        title="Some Other Product",
        subtitle="",
        description="other",
        price_usd=10.0,
        file_path="/fake/path.pdf",
        cover_path=None,
        tags=[],
        language="en",
        source_id="PROD-other-1",
        raw_price_hint=10.0,
        needs_pricing=False,
        price_source="profit_raw",
    )


import os as _gf_os  # noqa: E402  (2026-10-22 live-path opt-in)
from unittest import mock as _gf_mock  # noqa: E402
_gf_patch = _gf_mock.patch


# 2026-10-22: exercises the mocked live distribution path; distributor.py
# and channels/write_gate.py fail closed by default, so it opts in explicitly.
@_gf_patch.dict(_gf_os.environ, {"FACTORY_LIVE_PUBLISH": "true"})
class TestProtectedLock(unittest.TestCase):
    def setUp(self):
        self._saved = registry.all_arms()
        registry.clear()
        self.stub = _StubArm()
        registry.register(self.stub)
        self.ledger = _temp_path(".jsonl")
        self.protection = _temp_path(".json")

    def tearDown(self):
        registry.clear()
        for a in self._saved:
            registry.register(a)
        for p in (self.ledger, self.protection):
            if os.path.exists(p):
                os.remove(p)

    def test_is_protected_matches_source_id_and_title(self):
        self.assertTrue(_is_protected_product(_toolkit_product()))
        self.assertFalse(_is_protected_product(_other_product()))

    def test_real_mode_blocked_by_default(self):
        out = distributor.distribute(
            _toolkit_product(), arm_names=["gumroad"], dry_run=False,
            ledger_path=self.ledger, protection_state_path=self.protection)
        self.assertFalse(out[0]["attempted"])
        self.assertIn("protected product", out[0]["skip_reason"])
        self.assertEqual(self.stub.publish_calls, 0)

    def test_real_mode_allowed_with_explicit_flag(self):
        out = distributor.distribute(
            _toolkit_product(), arm_names=["gumroad"], dry_run=False,
            ledger_path=self.ledger, protection_state_path=self.protection,
            allow_protected=True,
            quality_gate=lambda *a, **k: {"allowed": True, "blocked_by": None,
                                          "reason": "test allow"})
        self.assertTrue(out[0]["attempted"])
        self.assertTrue(out[0]["ok"])
        self.assertEqual(self.stub.publish_calls, 1)

    def test_dry_run_unaffected(self):
        out = distributor.distribute(
            _toolkit_product(), arm_names=["gumroad"], dry_run=True,
            ledger_path=self.ledger, protection_state_path=self.protection)
        self.assertTrue(out[0]["attempted"])
        self.assertTrue(out[0]["ok"])
        self.assertEqual(self.stub.publish_calls, 1)

    def test_non_protected_product_unaffected_in_real_mode(self):
        out = distributor.distribute(
            _other_product(), arm_names=["gumroad"], dry_run=False,
            ledger_path=self.ledger, protection_state_path=self.protection,
            quality_gate=lambda *a, **k: {"allowed": True, "blocked_by": None,
                                          "reason": "test allow"})
        self.assertTrue(out[0]["attempted"])
        self.assertEqual(self.stub.publish_calls, 1)


if __name__ == "__main__":
    unittest.main()
