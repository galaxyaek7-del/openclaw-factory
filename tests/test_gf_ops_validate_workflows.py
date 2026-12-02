"""Cycle 97 — GF-OPS workflow definition validator."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import validate_workflows as vw  # noqa: E402


def _gf_definitions_present():
    try:
        return any(fn.startswith("GF-") and fn.endswith(".json") for fn in os.listdir(vw.WF_DIR))
    except OSError:
        return False


@unittest.skipUnless(_gf_definitions_present(),
                     "n8n_workflows/GF-*.json are local-only (absent from this checkout)")
class TestRealDefinitions(unittest.TestCase):
    def test_all_committed_definitions_valid(self):
        report = vw.validate_all()
        self.assertEqual(report["count"], 5)
        for wf in report["workflows"]:
            self.assertTrue(wf["definition"], wf["file"] + " " + str(wf["errors"]))
            self.assertTrue(wf["valid"], wf["file"] + " " + str(wf["errors"]))
        self.assertTrue(report["all_valid"])

    def test_cycle97_set_is_superseded_by_factory_loop(self):
        # The founder chose factory_loop.js as the host; the n8n GF-* set must
        # be retired, never left looking activation-ready.
        report = vw.validate_all()
        self.assertEqual(report["ready_count"], 0)
        self.assertEqual(report["retired_count"], 5)
        for wf in report["workflows"]:
            self.assertTrue(wf["retired"], wf["file"])
            self.assertEqual(wf["status"], "SUPERSEDED_BY_FACTORY_LOOP_TICK")

    def test_definitions_are_read_only(self):
        report = vw.validate_all()
        # No write-capable node and no $env anywhere.
        for wf in report["workflows"]:
            joined = " ".join(wf["errors"])
            self.assertNotIn("write-capable", joined)
            self.assertNotIn("$env", joined)


def _write(dirpath, obj):
    p = Path(dirpath) / "GF-BAD.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return str(p)


def _base(nodes):
    return {"name": "GF-BAD", "nodes": nodes,
            "connections": {}, "meta": {"gf_status": "DEFINITION_NOT_ACTIVATED"}}


class TestRejectsBadDefinitions(unittest.TestCase):
    def test_rejects_env_expression(self):
        d = tempfile.mkdtemp()
        p = _write(d, _base([{
            "parameters": {"command": "echo {{ $env.SECRET }}"},
            "id": "x", "name": "x", "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1, "position": [0, 0]}]))
        r = vw.validate_definition(p)
        self.assertFalse(r["valid"])
        self.assertTrue(any("$env" in e for e in r["errors"]))

    def test_rejects_write_node(self):
        d = tempfile.mkdtemp()
        p = _write(d, _base([{
            "parameters": {}, "id": "h", "name": "h",
            "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.4, "position": [0, 0]}]))
        r = vw.validate_definition(p)
        self.assertFalse(r["valid"])
        self.assertTrue(any("write-capable" in e for e in r["errors"]))

    def test_rejects_unsupported_version(self):
        d = tempfile.mkdtemp()
        p = _write(d, _base([{
            "parameters": {"command": "cd /d C:\\openclaw-dasgboard && python -m gf_ops.alerts"},
            "id": "c", "name": "c", "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 9, "position": [0, 0]}]))
        r = vw.validate_definition(p)
        self.assertFalse(r["valid"])


if __name__ == "__main__":
    unittest.main()
