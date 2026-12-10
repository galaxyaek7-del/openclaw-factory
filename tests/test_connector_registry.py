"""GF-ROS Milestone 3: connector state transitions + matrix reconciliation.

The capability matrix is hand-written and some entries assert externally
verified states with no evidence. These tests prove the transition log is
append-only, cannot skip a rung, cannot claim an external event without
evidence, and that reconciliation names an unsupported claim.

Transition tests use a synthetic matrix so they do not depend on the
hand-maintained content of the real one.
"""
import json
import os
import tempfile
import unittest

from channels import capability_matrix as cm


def _demo_matrix():
    return {"demo": cm.ChannelCapability(
        channel="demo",
        display_name="Demo",
        api_url=None,
        api_available=cm.ChannelState.API_AVAILABLE,
        auth_status=cm.ChannelState.AUTH_REQUIRED,
        permission_status=cm.ChannelState.PERMISSION_REQUIRED,
        publish_status=cm.ChannelState.PUBLISH_IMPLEMENTED,
        tracking_status=cm.ChannelState.TRACKING_IMPLEMENTED,
        retry_status=cm.ChannelState.PUBLISH_IMPLEMENTED,
        idempotency_status=cm.ChannelState.PUBLISH_IMPLEMENTED,
        human_gate=False,
        cost_per_post=None,
        rate_limit=None,
        approval_timeline=None,
        python_library=None,
    )}


class TestStateTransitions(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        self.matrix = _demo_matrix()

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _record(self, **kwargs):
        return cm.record_state_transition(matrix=self.matrix,
                                          registry_path=self.path, **kwargs)

    def _rows(self):
        with open(self.path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_forward_transition_recorded(self):
        row = self._record(connector="demo", dimension="publish_status",
                           to_state="PUBLISH_TESTED")
        self.assertEqual(row["from_state"], "PUBLISH_IMPLEMENTED")
        self.assertEqual(row["to_state"], "PUBLISH_TESTED")
        self.assertEqual(cm.current_states(self.path)[("demo", "publish_status")],
                         "PUBLISH_TESTED")

    def test_skipping_a_rung_is_illegal(self):
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="publish_status",
                         to_state="EXTERNAL_EXECUTION_VERIFIED", evidence_id="ev-1")

    def test_external_state_requires_evidence(self):
        self._record(connector="demo", dimension="publish_status",
                     to_state="PUBLISH_TESTED")
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="publish_status",
                         to_state="EXTERNAL_EXECUTION_VERIFIED")
        row = self._record(connector="demo", dimension="publish_status",
                           to_state="EXTERNAL_EXECUTION_VERIFIED", evidence_id="ev-42")
        self.assertEqual(row["evidence_id"], "ev-42")

    def test_backward_transition_requires_reason(self):
        self._record(connector="demo", dimension="publish_status",
                     to_state="PUBLISH_TESTED")
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="publish_status",
                         to_state="PUBLISH_IMPLEMENTED")
        row = self._record(connector="demo", dimension="publish_status",
                           to_state="PUBLISH_IMPLEMENTED",
                           reason="regression after failed live test")
        self.assertEqual(row["reason"], "regression after failed live test")

    def test_blocked_then_must_restart_at_base(self):
        self._record(connector="demo", dimension="publish_status", to_state="BLOCKED")
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="publish_status",
                         to_state="PUBLISH_TESTED")
        self._record(connector="demo", dimension="publish_status",
                     to_state="PUBLISH_IMPLEMENTED")

    def test_unknown_connector_and_dimension_rejected(self):
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="nope", dimension="publish_status", to_state="BLOCKED")
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="vibes", to_state="BLOCKED")

    def test_unknown_state_rejected(self):
        with self.assertRaises(cm.IllegalTransition):
            self._record(connector="demo", dimension="publish_status",
                         to_state="PROBABLY_FINE")

    def test_registry_is_append_only(self):
        self._record(connector="demo", dimension="publish_status",
                     to_state="PUBLISH_TESTED")
        first = self._rows()
        self._record(connector="demo", dimension="publish_status",
                     to_state="EXTERNAL_EXECUTION_VERIFIED", evidence_id="ev-1")
        rows = self._rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], first[0])

    def test_conn_prefix_accepted(self):
        row = self._record(connector="conn-demo", dimension="publish_status",
                           to_state="PUBLISH_TESTED")
        self.assertEqual(row["connector_id"], "conn-demo")
        self.assertEqual(cm.current_states(self.path)[("conn-demo", "publish_status")],
                         "PUBLISH_TESTED")


class TestReconciliation(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _findings(self):
        return {(f["connector"], f["dimension"]): f
                for f in cm.reconcile_with_matrix(registry_path=self.path)}

    def test_empty_registry_marks_verified_claims_unsupported(self):
        f = self._findings()[("gumroad", "publish_status")]
        self.assertEqual(f["matrix_state"], "EXTERNAL_EXECUTION_VERIFIED")
        self.assertIsNone(f["registry_state"])
        self.assertEqual(f["verdict"], "UNSUPPORTED_CLAIM")

    def test_unverified_claims_are_neutral_not_unsupported(self):
        f = self._findings()[("etsy", "publish_status")]
        self.assertEqual(f["matrix_state"], "PUBLISH_IMPLEMENTED")
        self.assertEqual(f["verdict"], "NO_EVIDENCE")

    def test_recorded_state_that_differs_is_reported(self):
        cm.record_state_transition("gumroad", "publish_status", "PUBLISH_IMPLEMENTED",
                                   reason="reset to observable baseline",
                                   registry_path=self.path)
        f = self._findings()[("gumroad", "publish_status")]
        self.assertEqual(f["registry_state"], "PUBLISH_IMPLEMENTED")
        self.assertEqual(f["verdict"], "REGISTRY_DISAGREES")

    def test_summary_counts_add_up(self):
        summary = cm.reconcile_summary(registry_path=self.path)
        self.assertEqual(sum(summary.values()),
                         len(cm.reconcile_with_matrix(registry_path=self.path)))
        self.assertGreaterEqual(summary.get("UNSUPPORTED_CLAIM", 0), 1)


if __name__ == "__main__":
    unittest.main()
