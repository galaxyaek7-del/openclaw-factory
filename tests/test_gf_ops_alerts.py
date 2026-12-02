"""Cycle 96 — alerts: redaction, dedupe window, local fallback, retry and replay."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import alerts  # noqa: E402


class TestRedact(unittest.TestCase):
    def test_pattern_redaction(self):
        out = alerts.redact("token pdl_live_ABCDEF123456 leaked")
        self.assertNotIn("pdl_live_ABCDEF", out)
        self.assertIn("REDACTED", out)

    def test_env_value_redaction(self):
        os.environ["GUMROAD_ACCESS_TOKEN"] = "supersecretvalue123"
        try:
            out = alerts.redact("value supersecretvalue123 here")
            self.assertNotIn("supersecretvalue123", out)
        finally:
            del os.environ["GUMROAD_ACCESS_TOKEN"]

    def test_telegram_token_pattern(self):
        out = alerts.redact("bot123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890")
        self.assertNotIn("ABCDEFGHIJKLMNOP", out)


class TestDedupe(unittest.TestCase):
    def test_window_suppresses_second(self):
        path = str(Path(tempfile.mkdtemp()) / "dedupe.json")
        alerts._record_sent("fp1", path)
        self.assertFalse(alerts.should_send("fp1", 6, path))
        self.assertTrue(alerts.should_send("fp2", 6, path))


class TestSendAlert(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.dedupe = str(d / "d.json")
        self.fallback = str(d / "f.jsonl")

    def _send(self, sender):
        return alerts.send_alert(subject="n8n failing", body="env access denied",
                                 category="INFRA", evidence="exec 155", next_step="set env flag",
                                 sender=sender, dedupe_path=self.dedupe, fallback_path=self.fallback)

    def test_delivered_via_telegram(self):
        rec = self._send(lambda text: {"sent": True, "message_id": 1, "error": None})
        self.assertTrue(rec["delivered"])
        self.assertEqual(rec["channel"], "telegram")
        self.assertFalse(Path(self.fallback).exists())

    def test_fallback_written_when_undeliverable(self):
        rec = self._send(lambda text: {"sent": False, "error": "no token"})
        self.assertFalse(rec["delivered"])
        self.assertEqual(rec["channel"], "local_fallback")
        self.assertTrue(Path(self.fallback).exists())

    def test_second_identical_alert_is_deduped(self):
        self._send(lambda text: {"sent": True, "message_id": 1, "error": None})
        rec = self._send(lambda text: {"sent": True, "message_id": 2, "error": None})
        self.assertTrue(rec["deduped"])

    def test_format_has_next_step_and_evidence(self):
        text = alerts.format_alert("s", "b", "INFRA", evidence="ev", next_step="do x")
        self.assertIn("Evidence: ev", text)
        self.assertIn("Next step: do x", text)


class TestRetry(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.dedupe = str(d / "d.json")
        self.fallback = str(d / "f.jsonl")

    def _send(self, sender):
        return alerts.send_alert(subject="net", body="b", category="OPS",
                                 sender=sender, dedupe_path=self.dedupe,
                                 fallback_path=self.fallback, sleep=lambda s: None,
                                 retry_delay=0, replay=False)

    def test_transient_failure_retries_then_succeeds(self):
        calls = []

        def sender(text):
            calls.append(text)
            if len(calls) < 3:
                return {"sent": False, "error": "getaddrinfo failed"}
            return {"sent": True}

        rec = self._send(sender)
        self.assertTrue(rec["delivered"])
        self.assertEqual(len(calls), 3)

    def test_non_transient_failure_is_not_retried(self):
        calls = []

        def sender(text):
            calls.append(text)
            return {"sent": False, "error": "no token configured"}

        rec = self._send(sender)
        self.assertFalse(rec["delivered"])
        self.assertEqual(len(calls), 1)
        self.assertTrue(Path(self.fallback).exists())

    def test_transient_exhausted_writes_fallback(self):
        calls = []

        def sender(text):
            calls.append(text)
            return {"sent": False, "error": "timed out"}

        rec = self._send(sender)
        self.assertEqual(len(calls), 3)
        self.assertTrue(rec["fallback_written"])


class TestReplay(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.dedupe = str(d / "d.json")
        self.fallback = str(d / "f.jsonl")
        self.redelivered = str(d / "r.json")

    def _entry(self, category, hours_ago, fp):
        ts = (dt.datetime.now(dt.timezone.utc)
              - dt.timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        return {"fingerprint": fp, "category": category, "subject": "s",
                "text": f"[{category}] body {fp}", "ts": ts}

    def _write(self, rows):
        Path(self.fallback).write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def _send(self, sender, subject="new alert", replay=True):
        return alerts.send_alert(subject=subject, body="b", category="OPS",
                                 sender=sender, dedupe_path=self.dedupe,
                                 fallback_path=self.fallback,
                                 redelivered_path=self.redelivered,
                                 sleep=lambda s: None, retry_delay=0, replay=replay)

    def test_replays_recent_ops_only_once(self):
        self._write([self._entry("OPS", 1, "old"),
                     self._entry("DIGEST", 1, "dig"),
                     self._entry("OPS", 25, "stale")])
        texts = []

        def sender(text):
            texts.append(text)
            return {"sent": True}

        rec = self._send(sender)
        self.assertTrue(rec["delivered"])
        self.assertEqual(len(texts), 2)
        self.assertIn("Re-delivered", texts[1])
        self.assertIn("old", texts[1])
        ledger = json.loads(Path(self.redelivered).read_text(encoding="utf-8"))
        self.assertEqual(len(ledger), 1)
        self._send(sender, subject="another alert")
        self.assertEqual(len(texts), 3)

    def test_replay_disabled(self):
        self._write([self._entry("OPS", 1, "old")])
        texts = []

        def sender(text):
            texts.append(text)
            return {"sent": True}

        self._send(sender, replay=False)
        self.assertEqual(len(texts), 1)

    def test_replay_does_not_consume_dedupe_window(self):
        self._write([self._entry("OPS", 1, "old")])
        self._send(lambda text: {"sent": True})
        self.assertTrue(alerts.should_send("old", 6, self.dedupe))


class TestCli(unittest.TestCase):
    def test_cli_sends_when_subject_given(self):
        from unittest.mock import patch
        with patch.object(alerts, "send_alert", return_value={"delivered": True}) as m:
            rc = alerts.main(["--subject", "x", "--category", "INFRA"])
        self.assertEqual(rc, 0)
        m.assert_called_once()

    def test_cli_noop_without_subject(self):
        self.assertEqual(alerts.main([]), 0)


if __name__ == "__main__":
    unittest.main()
