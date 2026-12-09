// Wiring proof for the server_errors log path (2026-12-09).
//
// tests/test_server_error_log.js proves lib/server_error_log.js behaves. This
// file proves server.js actually calls it — the half that matters, because the
// whole defect was a whitelisted MCP source (LOG_SOURCES.server_errors ->
// errors.log) pointing at a file nothing wrote, and a module-level test cannot
// see that its only caller was never wired.
//
// Why a fault-injection route is needed rather than a real one:
//   * runActionSync (server.js:3215) catches every ACTION_REGISTRY throw;
//   * /api/factory/run is the one unguarded throw, but it calls
//     attributionOS.track({type:'sale'}) first and would record a fake sale;
//   * the 400 path (entity.parse.failed) returns from the handler before the
//     log call, which is correct behaviour and is asserted below as such.
// So server.js exposes GET /__test/force-error only when
// __OPENCLAW_TEST_FORCE_ERROR__=1 — never set outside this test.
//
//   node tests/test_server_error_log_wiring.js

'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const REPO_ROOT = path.join(__dirname, '..');
const PORT = 3234; // 3233 is taken by test_server_error_handler.js
const BASE_URL = `http://localhost:${PORT}`;
const REAL_LOG = path.join(REPO_ROOT, 'errors.log');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gf_server_error_log_'));
const TEST_LOG = path.join(tmpDir, 'errors.log');
let serverProcess;

function realLogSize() {
  try { return fs.statSync(REAL_LOG).size; } catch { return -1; }
}

async function waitForServer(timeoutMs = 25000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${BASE_URL}/health`);
      if (res.status) return;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error('server did not become ready in time');
}

function readEntries() {
  if (!fs.existsSync(TEST_LOG)) return [];
  return fs.readFileSync(TEST_LOG, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
}

test.before(async () => {
  serverProcess = spawn(process.execPath, ['server.js'], {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      PORT: String(PORT),
      MISSION_CONTROL_PASSWORD: 'server-error-log-wiring-test-password',
      SERVER_ERROR_LOG: TEST_LOG,
      __OPENCLAW_TEST_FORCE_ERROR__: '1',
    },
  });
  await waitForServer();
});

test.after(() => {
  if (serverProcess) serverProcess.kill();
  try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch { /* best effort */ }
});

test('a real 500 reaches the handler and lands in the configured log, not the production one', async () => {
  const realBefore = realLogSize();

  const res = await fetch(`${BASE_URL}/__test/force-error`);
  assert.equal(res.status, 500);
  assert.match(res.headers.get('content-type') || '', /application\/json/);
  // the 500 body must stay opaque — no message, no stack, no file path
  const body = await res.json();
  assert.deepEqual(body, { success: false, error: 'internal error' });

  const entries = readEntries();
  assert.equal(entries.length, 1, `expected exactly one entry, got ${entries.length}`);
  const e = entries[0];
  assert.equal(e.kind, 'request_error');
  assert.equal(e.method, 'GET');
  assert.equal(e.path, '/__test/force-error');
  assert.equal(e.status, 500);
  assert.match(e.message, /__OPENCLAW_TEST_FORCE_ERROR__/);
  assert.ok(typeof e.at === 'string' && e.at.includes('T'), 'entry must carry an ISO timestamp');
  // the stack is recorded (that is the point of the file) but must be redacted
  assert.ok('stack' in e, 'stack is kept so the failure is diagnosable');

  // isolation: nothing may leak into the whitelisted production errors.log
  assert.equal(realLogSize(), realBefore,
    'the test must write only to SERVER_ERROR_LOG; production errors.log must not grow');
});

test('the 400 path still returns early and writes nothing', async () => {
  const before = readEntries().length;
  const res = await fetch(`${BASE_URL}/api/customer/interest`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{x',
  });
  assert.equal(res.status, 400);
  assert.equal(readEntries().length, before,
    'a caller mistake is a 400 and must not be recorded as a server error');
});

test('the server keeps serving after the logged failure', async () => {
  const res = await fetch(`${BASE_URL}/health`);
  assert.ok([200, 503].includes(res.status), `unexpected ${res.status}`);
});
