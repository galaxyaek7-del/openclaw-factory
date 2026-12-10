# -*- coding: utf-8 -*-
"""ADR path containment (security, 2026-12-10).

draft_adr_post() used to read any caller-supplied path, so an authenticated
Mission Control caller could pass `.env` (real secrets) or /etc/passwd and get
the first 6000 chars echoed back inside the AI draft — an arbitrary-file-read
primitive. The fix confines reads to OpenClaw_Brain/00_Governance and .md files.

No network: the AI orchestrator is a local fake installed only inside the two
tests that call draft_adr_post(). It must NOT be written into sys.modules at
import time — the gate runs every Python test file in ONE pytest process, so a
module-level fake would leak into later files (it broke test_execution_governance
on 2026-12-10) — patch.dict scopes and restores it.
"""
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_in_public  # noqa: E402  (top-level imports are stdlib only; no AI import)

_calls = []


def _fake_modules():
    orch = types.ModuleType("ai_capability.orchestrator")

    def generate(*args, **kwargs):
        _calls.append((args, kwargs))
        return {"content": "DRAFT", "provider": "test"}

    orch.generate = generate
    pkg = types.ModuleType("ai_capability")
    pkg.orchestrator = orch
    return {"ai_capability": pkg, "ai_capability.orchestrator": orch}


class AdrContainment(unittest.TestCase):
    def setUp(self):
        _calls.clear()
        self.base = Path(tempfile.mkdtemp())
        (self.base / "ADR-001-test.md").write_text("# ADR real", encoding="utf-8")
        (self.base / ".env").write_text("SECRET=1", encoding="utf-8")
        (self.base / "notes.txt").write_text("x", encoding="utf-8")
        # Existing .md files OUTSIDE the base so only the containment check (not
        # the existence/.md check) can reject them.
        self.outside = self.base.parent / f"outside_{self.base.name}.md"
        self.outside.write_text("# outside", encoding="utf-8")
        self.escape_probe = self.base.parent / f"escape_probe_{self.base.name}.md"
        self.escape_probe.write_text("# escape", encoding="utf-8")

    def tearDown(self):
        for p in (self.outside, self.escape_probe):
            try:
                p.unlink()
            except OSError:
                pass
        shutil.rmtree(self.base, ignore_errors=True)

    def test_accepts_md_inside_base(self):
        p = build_in_public._resolve_adr_path("ADR-001-test.md", base_dir=self.base)
        self.assertEqual(p, (self.base / "ADR-001-test.md").resolve())

    def test_accepts_absolute_inside_base(self):
        p = build_in_public._resolve_adr_path(str(self.base / "ADR-001-test.md"), base_dir=self.base)
        self.assertEqual(p, (self.base / "ADR-001-test.md").resolve())

    def test_rejects_parent_escape(self):
        with self.assertRaises(ValueError):
            build_in_public._resolve_adr_path(f"../{self.escape_probe.name}", base_dir=self.base)

    def test_rejects_absolute_outside(self):
        with self.assertRaises(ValueError):
            build_in_public._resolve_adr_path(str(self.outside), base_dir=self.base)

    def test_rejects_non_md_even_inside(self):
        with self.assertRaises(ValueError):
            build_in_public._resolve_adr_path(".env", base_dir=self.base)
        with self.assertRaises(ValueError):
            build_in_public._resolve_adr_path("notes.txt", base_dir=self.base)

    def test_rejects_missing(self):
        with self.assertRaises(ValueError):
            build_in_public._resolve_adr_path("NOPE.md", base_dir=self.base)

    def test_draft_adr_post_refuses_escape_before_calling_ai(self):
        with mock.patch.dict(sys.modules, _fake_modules()):
            with self.assertRaises(ValueError):
                build_in_public.draft_adr_post(f"../{self.escape_probe.name}", base_dir=self.base)
        self.assertEqual(_calls, [], "the AI provider must never run for an escaping path")

    def test_draft_adr_post_reads_legit_adr(self):
        with mock.patch.dict(sys.modules, _fake_modules()):
            out = build_in_public.draft_adr_post("ADR-001-test.md", base_dir=self.base)
        self.assertEqual(out["source_adr"], "ADR-001-test.md")
        self.assertEqual(len(_calls), 1)


if __name__ == "__main__":
    unittest.main()
