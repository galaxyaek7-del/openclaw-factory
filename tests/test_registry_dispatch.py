"""The Node registries and the Python dispatcher must agree (2026-12-09).

server.js declares two registries that Mission Control reads and buttons call:

  ACTION_REGISTRY  -> triggerAction() eventually spawns
                      `mission_control_api.py <section>` or calls action.run
  SERVICE_REGISTRY -> every handler() calls runPythonService(Cached)('<section>')

and mission_control_api.py::_ENDPOINTS is the only table main() consults
(`fn = _ENDPOINTS.get(endpoint)`, a miss printing `unknown endpoint: ...` and
exiting 1). Nothing in the repo cross-checked the two sides, so a section
renamed on one side only would ship as a Mission Control button or dashboard
card that fails at click time with a Python error instead of a missing route.

This is the same defect class as LOG_SOURCES.server_errors pointing at a file
nothing wrote: a declared reference with nothing behind it. Audited by hand on
2026-12-09 (0 missing of 7 action sections, 0 of 206 service sections, 0 of
222 services without a handler) — this file is what keeps that true.

Cost note: importing mission_control_api is ~0.03s; the 132 tests in
tests/test_mission_control_api.py take 5m36s on their own, which is why this
invariant lives in a focused file instead of being bolted onto that one.

    python -m pytest tests/test_registry_dispatch.py
"""

import re
import unittest
from pathlib import Path

import mission_control_api

ROOT = Path(__file__).resolve().parents[1]
SERVER_JS = (ROOT / "server.js").read_text(encoding="utf-8", errors="replace")


def _registry_block(source, declaration):
    """Return the source lines of `const <declaration> = [ ... ];`."""
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(declaration))
    end = next(i for i, line in enumerate(lines) if i > start and line.strip() == "];")
    return lines[start + 1:end]


def _top_level_objects(lines):
    """Split `[{...}, {...}]` body lines into individual object sources."""
    objects, depth, buf, inside = [], 0, [], False
    for line in lines:
        if not inside:
            if line.strip().startswith("{"):
                inside, depth, buf = True, 1, [line]
            continue
        buf.append(line)
        depth += line.count("{") - line.count("}")
        if depth <= 0:
            objects.append("\n".join(buf))
            inside = False
    return objects


ACTION_ENTRIES = _top_level_objects(_registry_block(SERVER_JS, "const ACTION_REGISTRY"))
SERVICE_ENTRIES = _top_level_objects(_registry_block(SERVER_JS, "const SERVICE_REGISTRY"))
ENDPOINTS = set(mission_control_api._ENDPOINTS)


class RegistryDispatchAgreement(unittest.TestCase):
    def test_registries_were_actually_parsed(self):
        # A silent parse failure would make every assertion below pass on an
        # empty set — the exact "vacuous green" this file exists to prevent.
        self.assertGreaterEqual(len(ACTION_ENTRIES), 70)
        self.assertGreaterEqual(len(SERVICE_ENTRIES), 200)
        self.assertGreaterEqual(len(ENDPOINTS), 290)

    def test_every_action_section_is_served_by_the_python_dispatcher(self):
        missing = sorted({
            m.group(1)
            for entry in ACTION_ENTRIES
            for m in [re.search(r"section:\s*'([^']+)'", entry)]
            if m and m.group(1) not in ENDPOINTS
        })
        self.assertEqual(missing, [], f"action sections with no _ENDPOINTS entry: {missing}")

    def test_every_service_section_is_served_by_the_python_dispatcher(self):
        referenced = set()
        for entry in SERVICE_ENTRIES:
            referenced.update(re.findall(r"runPythonService(?:Cached)?\(\s*'([^']+)'", entry))
            referenced.update(re.findall(r"pythonHealthCheck\(\s*'([^']+)'", entry))
        self.assertGreater(len(referenced), 150, "service section parse looks broken")
        missing = sorted(s for s in referenced if s not in ENDPOINTS)
        self.assertEqual(missing, [], f"service sections with no _ENDPOINTS entry: {missing}")

    def test_every_action_is_dispatchable(self):
        """triggerAction() has three branches; each needs its own payload."""
        undisp = []
        for entry in ACTION_ENTRIES:
            name = (re.search(r"name:\s*'([^']+)'", entry) or [None, "?"])
            name = name.group(1) if hasattr(name, "group") else "?"
            kind = re.search(r"kind:\s*'([^']+)'", entry)
            kind = kind.group(1) if kind else "sync"
            has_section = bool(re.search(r"section:\s*'", entry))
            if kind == "async":
                # asyncRunner || runPythonActionAsync(name, section)
                if "asyncRunner:" not in entry and not has_section:
                    undisp.append((name, "async with neither asyncRunner nor section"))
            elif not has_section and "run:" not in entry:
                # runActionSync(name, action.run)
                undisp.append((name, "neither section nor run"))
        self.assertEqual(undisp, [], f"actions triggerAction() cannot dispatch: {undisp}")

    def test_every_service_exposes_a_handler(self):
        # SERVICE_REGISTRY entries are read by the dashboard; an entry with no
        # handler is a card that renders nothing with no error to explain it.
        bare = [
            (re.search(r"name:\s*'([^']+)'", entry).group(1)
             if re.search(r"name:\s*'([^']+)'", entry) else "?")
            for entry in SERVICE_ENTRIES
            if not re.search(r"handler\s*:", entry)
        ]
        self.assertEqual(bare, [], f"services with no handler(): {bare}")

    def test_action_and_service_names_are_unique(self):
        # A duplicate name silently shadows the earlier entry in ACTION_BY_NAME
        # (a Map built by name), so the first definition becomes unreachable.
        for label, entries in (("action", ACTION_ENTRIES), ("service", SERVICE_ENTRIES)):
            names = [
                re.search(r"name:\s*'([^']+)'", entry).group(1)
                for entry in entries
                if re.search(r"name:\s*'([^']+)'", entry)
            ]
            dupes = sorted({n for n in names if names.count(n) > 1})
            self.assertEqual(dupes, [], f"duplicate {label} names: {dupes}")


if __name__ == "__main__":
    unittest.main()
