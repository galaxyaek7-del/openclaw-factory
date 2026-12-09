"""Tests for scripts/n8n_workflow_health.py against a synthetic n8n database.

No live n8n, no network: each test builds a throwaway SQLite file with the
three tables the tool reads and execution data in n8n's flatted encoding.

    python -m pytest tests/test_n8n_workflow_health.py -q
"""
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import n8n_workflow_health as h  # noqa: E402

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=timezone.utc)
NODE = "Poll Sales (server.js Brain)"
TARGETS = {"02_Sales_Poll": (timedelta(hours=4), NODE),
           "01_Market_Scout": (None, "HTTP Request")}


def flatted(obj):
    arr = []

    def add(v):
        if isinstance(v, (dict, list, str)):
            idx = len(arr)
            arr.append(None)
            if isinstance(v, dict):
                arr[idx] = {k: add(x) for k, x in v.items()}
            elif isinstance(v, list):
                arr[idx] = [add(x) for x in v]
            else:
                arr[idx] = v
            return str(idx)
        return v

    add(obj)
    return json.dumps(arr)


def success_data(payload):
    return flatted({"resultData": {"runData": {NODE: [{"data": {"main": [[{"json": payload}]]}}]}}})


def error_data(message):
    return flatted({"resultData": {"error": {"message": message}, "runData": {}}})


class _DB(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.db = Path(self._dir.name) / "database.sqlite"
        con = sqlite3.connect(self.db)
        con.executescript("""
            create table workflow_entity (id text, name text, active integer);
            create table execution_entity (id integer, workflowId text, status text, startedAt text);
            create table execution_data (executionId integer, data text);
        """)
        con.execute("insert into workflow_entity values ('w1','02_Sales_Poll',1)")
        con.execute("insert into workflow_entity values ('w3','01_Market_Scout',1)")
        con.commit()
        con.close()
        self._next = 1

    def run_(self, status, hours_ago, data):
        con = sqlite3.connect(self.db)
        ts = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S.000")
        con.execute("insert into execution_entity values (?,?,?,?)", (self._next, "w1", status, ts))
        con.execute("insert into execution_data values (?,?)", (self._next, data))
        con.commit()
        con.close()
        self._next += 1

    def sales(self, healthz=True):
        return h.assess(self.db, now=NOW, healthz=healthz, targets=TARGETS)["workflows"]["02_Sales_Poll"]


class TestVerdicts(_DB):
    def test_ok_requires_recent_success_and_business_success(self):
        self.run_("error", 9, error_data("access to env vars denied"))
        self.run_("success", 1, success_data({"success": True, "new_sales": 0}))
        r = self.sales()
        self.assertEqual(r["verdict"], "OK")
        self.assertEqual(r["business_op"], "OK")
        self.assertEqual(r["freshness"], "FRESH")

    def test_active_version_marker_overrides_legacy_active_zero(self):
        # Live n8n v2: active=0 but activeVersionId set and schedule triggers run.
        con = sqlite3.connect(self.db)
        con.execute("alter table workflow_entity add column activeVersionId text")
        con.execute("update workflow_entity set active=0, activeVersionId='v-live' where id='w1'")
        con.commit()
        con.close()
        self.run_("success", 1, success_data({"success": True}))
        r = self.sales()
        self.assertTrue(r["active"])
        self.assertEqual(r["active_source"], "activeVersionId")
        self.assertEqual(r["verdict"], "OK")

    def test_no_active_version_and_active_zero_is_inactive(self):
        con = sqlite3.connect(self.db)
        con.execute("update workflow_entity set active=0 where id='w1'")
        con.commit()
        con.close()
        self.run_("success", 1, success_data({"success": True}))
        r = self.sales()
        self.assertFalse(r["active"])
        self.assertEqual(r["active_source"], "none")
        self.assertNotEqual(r["verdict"], "OK")

    def test_latest_error_is_failing_even_with_older_success(self):
        self.run_("success", 8, success_data({"success": True}))
        self.run_("error", 1, error_data("access to env vars denied"))
        r = self.sales()
        self.assertEqual(r["verdict"], "FAILING")
        self.assertEqual(r["last_error"], "access to env vars denied")

    def test_all_errors_is_failing_not_unknown(self):
        for i in range(3):
            self.run_("error", i + 1, error_data("access to env vars denied"))
        r = self.sales()
        self.assertEqual(r["verdict"], "FAILING")
        self.assertEqual((r["runs_total"], r["errors_total"]), (3, 3))

    def test_old_success_is_stale(self):
        self.run_("success", 30, success_data({"success": True}))
        self.assertEqual(self.sales()["verdict"], "STALE")

    def test_http_success_but_business_failure_is_not_ok(self):
        self.run_("success", 1, success_data({"success": False, "error": "gumroad 401"}))
        r = self.sales()
        self.assertNotEqual(r["verdict"], "OK")
        self.assertEqual(r["business_op"], "FAILED")

    def test_service_down_blocks_ok(self):
        self.run_("success", 1, success_data({"success": True}))
        self.assertNotEqual(self.sales(healthz=False)["verdict"], "OK")

    def test_no_runs_is_unknown_never_ok(self):
        r = h.assess(self.db, now=NOW, healthz=True, targets=TARGETS)["workflows"]
        self.assertEqual(r["02_Sales_Poll"]["verdict"], "UNKNOWN")
        self.assertEqual(r["01_Market_Scout"]["verdict"], "UNKNOWN")
        self.assertEqual(r["01_Market_Scout"]["freshness"], "MANUAL_ONLY")

    def test_db_is_opened_read_only(self):
        con = sqlite3.connect(f"file:{self.db.as_posix()}?mode=ro", uri=True)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("insert into workflow_entity values ('x','y',0)")
        con.close()


class TestRedaction(unittest.TestCase):
    def test_token_like_strings_are_masked(self):
        out = h.redact("401 for token ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 at /x")
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ123456", out)
        self.assertIn("<redacted>", out)

    def test_plain_error_text_is_kept(self):
        self.assertEqual(h.redact("access to env vars denied"), "access to env vars denied")


class TestManualTrigger(unittest.TestCase):
    """UNKNOWN means "the thing that should have run it did not".

    A workflow whose only trigger is n8n's manual execute button and that has
    never been pressed is a tool nobody ran — a different, knowable fact
    (2026-12-09: 01_Market_Scout was labelled UNKNOWN for months while its real
    trigger is manual; 03_Production_Notify, a webhook nobody calls, must keep
    UNKNOWN because that one is a real gap).
    """

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.db = Path(self._dir.name) / "database.sqlite"
        self.con = sqlite3.connect(self.db)
        # Registered after the directory cleanup so it runs first: SQLite holds the
        # file open, and Windows refuses to delete a file another process holds.
        self.addCleanup(self.con.close)
        self.con.executescript("""
            create table workflow_entity (id text, name text, active integer, nodes text);
            create table execution_entity (id integer, workflowId text, status text, startedAt text);
            create table execution_data (executionId integer, data text);
        """)
        self.con.commit()

    def add(self, name, nodes, active=1):
        self.con.execute("insert into workflow_entity values (?,?,?,?)", ("w-" + name, name, active, nodes))
        self.con.commit()

    def verdict(self, name):
        targets = {name: (None, None)}
        return h.assess(self.db, now=NOW, healthz=True, targets=targets)["workflows"][name]

    def test_manual_trigger_with_no_runs_is_manual_only(self):
        self.add("01_Market_Scout", '[{"type":"n8n-nodes-base.manualTrigger","name":"Execute"}]')
        r = self.verdict("01_Market_Scout")
        self.assertEqual(r["verdict"], "MANUAL_ONLY")
        self.assertEqual(r["reasons"], ["manual trigger, never executed"])
        self.assertIs(r["manual_trigger"], True)

    def test_webhook_with_no_runs_stays_unknown(self):
        self.add("03_Production_Notify", '[{"type":"n8n-nodes-base.webhook","name":"Webhook"}]')
        r = self.verdict("03_Production_Notify")
        self.assertEqual(r["verdict"], "UNKNOWN")
        self.assertIn("no execution evidence", r["reasons"])
        self.assertIs(r["manual_trigger"], False)

    def test_schedule_trigger_with_no_runs_stays_unknown(self):
        self.add("02_Sales_Poll", '[{"type":"n8n-nodes-base.scheduleTrigger","name":"Schedule"}]')
        self.assertEqual(self.verdict("02_Sales_Poll")["verdict"], "UNKNOWN")

    def test_unreadable_nodes_json_never_claims_manual(self):
        # An unreadable column degrades to the older answer, not to a guess.
        self.add("mystery", "not json at all")
        r = self.verdict("mystery")
        self.assertEqual(r["verdict"], "UNKNOWN")
        self.assertIs(r["manual_trigger"], False)

    def test_empty_or_missing_nodes_is_not_manual(self):
        self.add("empty", None)
        self.add("blank", "")
        self.assertIs(self.verdict("empty")["manual_trigger"], False)
        self.assertIs(self.verdict("blank")["manual_trigger"], False)

    def test_manual_workflow_that_did_run_is_judged_on_the_run_not_the_trigger(self):
        self.add("01_Market_Scout", '[{"type":"n8n-nodes-base.manualTrigger","name":"Execute"}]')
        self.con.execute("insert into execution_entity values (1,'w-01_Market_Scout','error','2026-10-22 11:00:00.000')")
        self.con.execute("insert into execution_data values (1,'[]')")
        self.con.commit()
        r = self.verdict("01_Market_Scout")
        self.assertEqual(r["verdict"], "FAILING", "a pressed button that failed is failing, not manual-only")

    def test_missing_nodes_column_keeps_unknown(self):
        # Databases without the column (older n8n, synthetic fixtures) cannot tell
        # us the trigger type, so they keep the previous answer.
        self.con.executescript("drop table workflow_entity;"
                               "create table workflow_entity (id text, name text, active integer);"
                               "insert into workflow_entity values ('w9','01_Market_Scout',1);")
        self.con.commit()
        r = h.assess(self.db, now=NOW, healthz=True, targets={"01_Market_Scout": (None, None)})["workflows"]["01_Market_Scout"]
        self.assertEqual(r["verdict"], "UNKNOWN")
        self.assertIs(r["manual_trigger"], None)

    def test_helper_parses_the_real_shape(self):
        self.assertTrue(h.is_manual_trigger('[{"type":"n8n-nodes-base.manualTrigger"}]'))
        self.assertFalse(h.is_manual_trigger('[{"type":"n8n-nodes-base.webhook"}]'))
        self.assertFalse(h.is_manual_trigger('[{"type":"n8n-nodes-base.scheduleTrigger"}]'))
        self.assertFalse(h.is_manual_trigger('[{"type":"@n8n/n8n-nodes-langchain.chatTrigger"}]'))
        self.assertFalse(h.is_manual_trigger(None))
        self.assertFalse(h.is_manual_trigger(""))
        self.assertFalse(h.is_manual_trigger("{}"))
        self.assertFalse(h.is_manual_trigger('{"type":"n8n-nodes-base.manualTrigger"}'))
        self.assertFalse(h.is_manual_trigger('not json'))


if __name__ == "__main__":
    unittest.main()


def test_event_driven_relay_is_ok_after_a_success_and_failing_after_an_error(tmp_path):
    import sqlite3
    import sys
    from datetime import datetime, timezone
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import n8n_workflow_health as h
    db = tmp_path / "database.sqlite"
    con = sqlite3.connect(db)
    con.executescript("create table workflow_entity(id text, name text, active int);"
                      "create table execution_entity(id integer primary key, workflowId text, status text, startedAt text);"
                      "create table execution_data(executionId integer, data text);"
                      "insert into workflow_entity values('w1','04_Telegram_Notify',1);")
    con.execute("insert into execution_entity(workflowId,status,startedAt) values('w1','error','2026-11-05 19:49:24.000')")
    con.execute("insert into execution_data values(1,'[]')")
    con.commit()
    now = datetime(2026, 11, 6, 13, 0, tzinfo=timezone.utc)
    r = h.assess(db, now=now, healthz=True, targets={"04_Telegram_Notify": h.TARGETS["04_Telegram_Notify"]})
    assert r["workflows"]["04_Telegram_Notify"]["verdict"] == "FAILING"
    con.execute("insert into execution_entity(workflowId,status,startedAt) values('w1','success','2026-11-06 12:30:00.000')")
    con.execute("insert into execution_data values(2,'[]')")
    con.commit()
    r = h.assess(db, now=now, healthz=True, targets={"04_Telegram_Notify": h.TARGETS["04_Telegram_Notify"]})
    assert r["workflows"]["04_Telegram_Notify"]["verdict"] == "OK"
