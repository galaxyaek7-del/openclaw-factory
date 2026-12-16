"""Tier-1 tests: queue tiers, durable states, retries, artifact proof, restart."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import factory_change_queue as cq

HEALTH_OK = {f"dim_{i}": {"status": "HEALTHY"} for i in range(8)}


class TestChangeQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gf-queue-")
        self.path = os.path.join(self.tmp, "queue.jsonl")
        self._orig = cq.QUEUE_PATH
        cq.QUEUE_PATH = self.path

    def tearDown(self):
        cq.QUEUE_PATH = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tier_classification(self):
        self.assertEqual(cq.classify_change("drift_snapshot"), "TIER_1_AUTO")
        self.assertEqual(cq.classify_change("health_check"), "TIER_1_AUTO")
        self.assertEqual(cq.classify_change("refactor", "server.js"), "TIER_2_PREPARE")
        self.assertEqual(cq.classify_change("publish", "gumroad"), "TIER_3_FOUNDER_GATE")
        self.assertEqual(cq.classify_change("spend", "$10 ads"), "TIER_3_FOUNDER_GATE")

    def test_enqueue_and_list(self):
        entry = cq.enqueue("drift_snapshot", detail="t")
        self.assertEqual(entry["tier"], "TIER_1_AUTO")
        self.assertEqual(entry["state"], "QUEUED")
        self.assertEqual(len(cq.list_queue()), 1)

    def test_run_tier1_skips_non_whitelist(self):
        cq.enqueue("publish", "gumroad", detail="must not run")
        called = []
        result = cq.run_tier1(limit=5, executor=lambda a, t: called.append(a))
        self.assertEqual(result, [])  # TIER_3 entry untouched
        self.assertEqual(called, [])
        self.assertEqual(cq.list_queue()[0]["state"], "QUEUED")

    def test_run_tier1_executes_whitelist(self):
        cq.enqueue("consistency_check", detail="t")
        result = cq.run_tier1(limit=5, executor=lambda a, t: [])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["state"], "EXECUTED")
        self.assertEqual(cq.list_queue()[0]["state"], "DONE")

    def test_prepare_proposals_are_not_counted_as_active_work(self):
        cq.enqueue("refactor", "server.js", idempotency_key="prep")
        summary = cq.queue_summary()
        self.assertEqual(summary["counts"].get("QUEUED"), 1)
        self.assertEqual(summary["active"], 0)
        self.assertEqual(summary["prepared_pending"], 1)

    def test_duplicate_key_is_not_queued_twice(self):
        first = cq.enqueue("health_check", idempotency_key="daily-1")
        second = cq.enqueue("health_check", idempotency_key="daily-1")
        self.assertFalse(first.get("deduplicated"))
        self.assertTrue(second.get("deduplicated"))
        self.assertEqual(len(cq.list_queue(limit=None)), 1)

    def test_done_task_never_runs_again(self):
        cq.enqueue("health_check", idempotency_key="once")
        calls = []

        def run(a, t):
            calls.append(a)
            return HEALTH_OK

        first = cq.run_tier1(limit=5, executor=run)
        second = cq.run_tier1(limit=5, executor=run)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(calls, ["health_check"])
        self.assertEqual(cq.list_queue()[0]["state"], "DONE")

    def test_artifact_is_verified_and_hashed(self):
        artifact = os.path.join(self.tmp, "report.md")
        with open(artifact, "w", encoding="utf-8") as f:
            f.write("# FACTORY GAP REPORT 2026-12-15\n\nreal evidence\n")
        cq.enqueue("report_render", idempotency_key="report")
        result = cq.run_tier1(limit=1, executor=lambda a, t: {"report_path": artifact})
        self.assertEqual(result[0]["state"], "EXECUTED")
        self.assertEqual(result[0]["artifact"]["bytes"], os.path.getsize(artifact))
        self.assertEqual(len(result[0]["artifact"]["sha256"]), 64)

    def test_missing_artifact_is_a_real_failure(self):
        cq.enqueue("report_render", idempotency_key="missing", max_attempts=1)
        result = cq.run_tier1(
            limit=1, executor=lambda a, t: {"report_path": os.path.join(self.tmp, "absent.md")})
        self.assertEqual(result[0]["state"], "FAILED")
        self.assertEqual(cq.list_queue()[0]["state"], "FAILED")

    def test_failure_retries_then_fails_without_duplicate(self):
        cq.enqueue("health_check", idempotency_key="retry", max_attempts=2)

        def boom(a, t):
            raise RuntimeError("simulated executor failure")

        first = cq.run_tier1(limit=1, executor=boom)
        second = cq.run_tier1(limit=1, executor=boom)
        self.assertEqual(first[0]["state"], "RETRY")
        self.assertEqual(second[0]["state"], "FAILED")
        items = cq.list_queue(limit=None)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["attempts"], 2)
        self.assertTrue(items[0]["last_error"].startswith("RuntimeError"))

    def test_priority_selects_health_before_report(self):
        cq.enqueue("report_render", idempotency_key="r", priority=40)
        cq.enqueue("health_check", idempotency_key="h", priority=10)
        cq.enqueue("consistency_check", idempotency_key="c", priority=20)
        order = []

        def run(action, target):
            order.append(action)
            if action == "health_check":
                return HEALTH_OK
            if action == "consistency_check":
                return []
            return {"report_path": os.path.join(self.tmp, "x")}

        cq.run_tier1(limit=2, executor=run)
        self.assertEqual(order, ["health_check", "consistency_check"])

    def test_daily_tasks_are_idempotent(self):
        with patch("factory_gap_engine.run_cycle",
                   return_value={"gaps": [{"gap_id": "G-STAGED-SOURCE"}]}):
            first = cq.enqueue_daily_safe_tasks(
                now=datetime(2026, 12, 15, tzinfo=timezone.utc))
            second = cq.enqueue_daily_safe_tasks(
                now=datetime(2026, 12, 15, 12, tzinfo=timezone.utc))
        self.assertEqual(len(first), 3)
        self.assertEqual(second, [])
        keys = {i.get("idempotency_key") for i in cq.list_queue(limit=None)}
        self.assertIn("daily:report_render:2026-12-15", keys)

    def test_stale_running_task_is_recovered_after_a_hard_kill(self):
        entry = cq.enqueue("health_check", idempotency_key="hard-kill")
        now = datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)
        cq._append({
            "id": entry["id"], "state": "RUNNING", "attempt": 1, "attempts": 1,
            "started_at": (now - timedelta(seconds=cq.RUNNING_STALE_SECONDS + 1)).isoformat(),
        })
        self.assertEqual(cq.list_queue()[0]["state"], "RUNNING")
        result = cq.run_tier1(limit=1, now=now, executor=lambda a, t: HEALTH_OK)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["state"], "EXECUTED")
        self.assertEqual(cq.list_queue()[0]["state"], "DONE")

    def test_fresh_running_task_is_not_retried(self):
        entry = cq.enqueue("health_check", idempotency_key="still-running")
        now = datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)
        cq._append({
            "id": entry["id"], "state": "RUNNING", "attempt": 1, "attempts": 1,
            "started_at": (now - timedelta(seconds=30)).isoformat(),
        })
        result = cq.run_tier1(limit=1, now=now, executor=lambda a, t: HEALTH_OK)
        self.assertEqual(result, [])
        self.assertEqual(cq.list_queue()[0]["state"], "RUNNING")

    def test_queue_state_survives_a_new_process(self):
        cq.enqueue("health_check", idempotency_key="restart")
        code = (
            "import json, factory_change_queue as q;"
            "print(json.dumps({'counts': q.queue_summary()['counts'],"
            "'ids': [i['id'] for i in q.list_queue(limit=None)]}))"
        )
        env = os.environ.copy()
        env["GF_FACTORY_CHANGE_QUEUE_PATH"] = self.path
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=repo_root, env=env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout.strip())
        self.assertEqual(data["counts"].get("QUEUED"), 1)
        self.assertEqual(len(data["ids"]), 1)


if __name__ == "__main__":
    unittest.main()
