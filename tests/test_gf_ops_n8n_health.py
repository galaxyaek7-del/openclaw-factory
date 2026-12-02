"""Cycle 96 — n8n nervous-system health parsing + error classification."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import n8n_health as nh  # noqa: E402


class TestClassifyError(unittest.TestCase):
    def test_env_access_denied(self):
        self.assertEqual(nh.classify_error("ExpressionError", "access to env vars denied"),
                         "ENV_ACCESS_DENIED")

    def test_dns_failure(self):
        self.assertEqual(nh.classify_error("NodeApiError", "getaddrinfo ENOTFOUND host"),
                         "DNS_FAILURE")

    def test_conn_refused(self):
        self.assertEqual(nh.classify_error("NodeApiError", "connect ECONNREFUSED 127.0.0.1:3000"),
                         "CONN_REFUSED")

    def test_http_code(self):
        self.assertEqual(nh.classify_error("NodeApiError", "bad", http_code=401), "HTTP_401")

    def test_unknown(self):
        self.assertEqual(nh.classify_error(None, None), "UNKNOWN")


class TestExtractExecutionError(unittest.TestCase):
    def _payload(self):
        arr = [
            {"startData": {}},                                  # 0
            "Poll Sales (server.js Brain)",                     # 1
            {"name": "4", "message": "5"},                      # 2 error obj
            {"Poll Sales": [{}]},                               # 3 runData
            "ExpressionError",                                  # 4
            "access to env vars denied",                        # 5
            {"runData": "3", "lastNodeExecuted": "1", "error": "2"},  # 6 resultData
        ]
        return json.dumps(arr)

    def test_extracts_category_and_node(self):
        info = nh.extract_execution_error(self._payload())
        self.assertEqual(info["category"], "ENV_ACCESS_DENIED")
        self.assertEqual(info["node"], "Poll Sales (server.js Brain)")
        self.assertEqual(info["name"], "ExpressionError")

    def test_non_error_payload_returns_none(self):
        self.assertIsNone(nh.extract_execution_error(json.dumps([{"runData": "1"}, {}])))

    def test_garbage_returns_none(self):
        self.assertIsNone(nh.extract_execution_error("not json"))


class TestDecodeData(unittest.TestCase):
    def test_gzip_bytes(self):
        import gzip
        self.assertEqual(nh.decode_data(gzip.compress(b"hello")), "hello")

    def test_plain_str(self):
        self.assertEqual(nh.decode_data("plain text"), "plain text")


def _error_data():
    return json.dumps([{"runData": {}, "error": {"name": "NodeApiError", "message": "timeout"}}])


class TestBuildReport(unittest.TestCase):
    def _db(self):
        d = tempfile.mkdtemp(prefix="gf_n8n_test_")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "database.sqlite")
        con = sqlite3.connect(p)
        con.executescript(
            "create table workflow_entity (id text, name text, active int, activeVersionId text);"
            "create table execution_entity (id int, workflowId text, status text, startedAt text);"
            "create table execution_data (executionId int, data text);"
        )
        con.commit()
        con.close()
        return p

    def test_active_version_and_current_vs_historical_errors(self):
        p = self._db()
        con = sqlite3.connect(p)
        con.execute("insert into workflow_entity values ('w1','02_Sales_Poll',0,'v1')")
        con.execute("insert into workflow_entity values ('w2','01_Market_Scout',0,'v2')")
        con.execute("insert into workflow_entity values ('w3','Demo',0,null)")
        con.execute("insert into execution_entity values (1,'w1','error','2026-11-14 07:00:00')")
        con.execute("insert into execution_entity values (2,'w1','success','2026-11-15 07:00:00')")
        con.execute("insert into execution_data values (1,?)", (_error_data(),))
        con.execute("insert into execution_entity values (3,'w3','error','2026-11-15 08:00:00')")
        con.execute("insert into execution_data values (3,?)", (_error_data(),))
        con.commit()
        con.close()

        r = nh.build_report(p)
        self.assertEqual(r["current_error_categories"], {})
        self.assertEqual(r["error_categories"], {"NodeApiError": 2})
        self.assertTrue(r["nervous_system_healthy"])
        self.assertFalse(r["nervous_system_fully_verified"])
        self.assertEqual(r["active_workflows"], 2)
        self.assertEqual(r["unverified_active_workflows"],
                         [{"name": "01_Market_Scout", "reason": "no execution evidence"}])
        wf = {w["name"]: w for w in r["workflows"]}
        self.assertTrue(wf["02_Sales_Poll"]["active"])
        self.assertEqual(wf["02_Sales_Poll"]["active_source"], "activeVersionId")

    def test_latest_error_is_current_failure(self):
        p = self._db()
        con = sqlite3.connect(p)
        con.execute("insert into workflow_entity values ('w1','03_Production_Notify',0,'v1')")
        con.execute("insert into execution_entity values (1,'w1','success','2026-11-14 07:00:00')")
        con.execute("insert into execution_entity values (2,'w1','error','2026-11-15 07:00:00')")
        con.execute("insert into execution_data values (2,?)", (_error_data(),))
        con.commit()
        con.close()

        r = nh.build_report(p)
        self.assertEqual(r["current_error_categories"], {"NodeApiError": 1})
        self.assertFalse(r["nervous_system_healthy"])


if __name__ == "__main__":
    unittest.main()
