// Evidence-integrity hardening tests (2026-09-25): public ingestion
// endpoints must reject floods and forgeries WITHOUT writing ledger rows.
// Spawns its own server with a tiny ingestion limit (env knob, same
// convention as PRODUCTION_RATE_LIMIT_MAX). All payloads used here are
// invalid shapes (400/404) so even pre-limit requests write nothing --
// ZERO ledger pollution by construction. Verifies counts before/after
// via the real ledger files (read-only).
//
//   node --test tests/test_ingestion_hardening.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const PORT = 3297; // distinct from trust_center(3295), market_validation(3296), customer_front_door(3298)
const BASE_URL = `http://localhost:${PORT}`;
const REPO_ROOT = path.join(__dirname, '..');
const VIEWS_LEDGER = path.join(REPO_ROOT, 'data', 'affiliate_page_views.jsonl');
const CLICKS_LEDGER = path.join(REPO_ROOT, 'data', 'affiliate_clicks.jsonl');

let serverProcess;

function lineCount(p) {
  try {
    return fs.readFileSync(p, 'utf8').split('\n').filter(Boolean).length;
  } catch {
    return -1;
  }
}

async function waitForServer(timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${BASE_URL}/site/`);
      if (res.status) return;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error('server did not become ready in time');
}

test.before(async () => {
  serverProcess = spawn(process.execPath, ['server.js'], {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      PORT: String(PORT),
      MISSION_CONTROL_PASSWORD: 'ingestion-test-password',
      INGESTION_RATE_LIMIT_MAX: '3',
    },
  });
  await waitForServer();
});

test.after(() => {
  if (serverProcess) serverProcess.kill();
});

test('flood of invalid page-views is rate-limited with zero ledger writes', async () => {
  const before = lineCount(VIEWS_LEDGER);
  let seen429 = false;
  for (let i = 0; i < 8; i++) {
    const res = await fetch(`${BASE_URL}/api/page-view`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    if (res.status === 429) seen429 = true;
    assert.ok(res.status === 400 || res.status === 429, `expected 400/429, got ${res.status}`);
  }
  assert.ok(seen429, 'limiter must trip within 8 rapid calls at max=3');
  assert.equal(lineCount(VIEWS_LEDGER), before, 'rejected calls must never write');
});

test('forged affiliate click is rejected without ledger writes (404 unknown product, or 429 if bucket spent)', async () => {
  const before = lineCount(CLICKS_LEDGER);
  const res = await fetch(`${BASE_URL}/api/affiliate/click/does-not-exist-xyz`);
  assert.ok(res.status === 404 || res.status === 429, `expected 404/429, got ${res.status}`);
  assert.equal(lineCount(CLICKS_LEDGER), before, 'rejected click must never write');
});

test('finance/add without auth is 401 (no financial write path for strangers)', async () => {
  const res = await fetch(`${BASE_URL}/finance/add`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ platform: 'gumroad', amount: 9999 }),
  });
  assert.equal(res.status, 401);
});
