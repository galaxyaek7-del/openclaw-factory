'use strict';

// Am I running as a test? (2026-12-09)
//
// Two ways a test runs, both must be detected:
//   `node --test tests/x.js`  sets NODE_TEST_CONTEXT
//   `node tests/x.js`         does not — this is exactly how
//                             scripts/factory_regression.py runs every JS test, so
//                             a guard that checks only NODE_TEST_CONTEXT is silently
//                             disarmed inside the gate that is supposed to exercise it.
// The entry module settles the second case: nothing outside tests/ is ever a test
// entry point, and require.main is the process entry, not a transient require.
//
// Extracted from lib/founder_alert.js (which needed it first) so the second and
// third callers do not re-derive the rule and drift: the whole defect this exists
// to prevent is two implementations disagreeing about what "under test" means.
// lib/founder_alert.js re-exports it under its own name so its public API is
// unchanged.

function underTestRunner() {
  if (process.env.NODE_TEST_CONTEXT) return true;
  const entry = require.main && require.main.filename;
  return Boolean(entry) && /[\\/]tests[\\/]/.test(entry);
}

module.exports = { underTestRunner };
