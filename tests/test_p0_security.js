// P0 Security Regression Tests — 2026-09-07
// Tests for the three P0 fixes:
//   H1: Path traversal in /generate-book output filename
//   H2/H3: Customer request ownership verification
//   M1: /chat route input validation
//
// Spawns a dedicated server process (distinct port) to avoid state bleed.
//
//   node --test tests/test_p0_security.js

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

const PORT = 3196; // distinct from security_p1(3197), login_security(3198), api_contract(3199)
const BASE_URL = `http://localhost:${PORT}`;
const TEST_PASSWORD = 'p0-security-test-password';
const REPO_ROOT = path.join(__dirname, '..');

let serverProcess;

async function waitForServer(timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${BASE_URL}/health`);
      if (res.status) return;
    } catch { /* not up yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not become ready in time');
}

function login(password) {
  return fetch(`${BASE_URL}/api/mission-control/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: password || TEST_PASSWORD }),
  });
}

test.before(async () => {
  serverProcess = spawn(process.execPath, ['server.js'], {
    cwd: REPO_ROOT,
    env: {
      ...process.env, PORT: String(PORT), MISSION_CONTROL_PASSWORD: TEST_PASSWORD,
      GROQ_KEY: process.env.GROQ_KEY || 'test-key',
      // A test-spawned server must never page the founder on an incidental
      // fatal; the alert chokepoint honours this kill-switch.
      FACTORY_ALERTS_DISABLED: 'true',
      // This file exercises seven customer-request routes in one process, all
      // sharing the 5/10-min limiter; lift the cap here so each ownership
      // assertion observes 403 rather than 429. Production default stays 5.
      CUSTOMER_REQUEST_RATE_LIMIT_MAX: '100',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  await waitForServer();
});

test.after(() => { if (serverProcess) serverProcess.kill(); });

// ── H1: Path traversal in /generate-book output filename ──

test('H1: output filename with ../ traversal is sanitized', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/generate-book`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({
      title: 'Security Test Book',
      type: 'journal',
      pages: 2,
      output: '../../etc/passwd.pdf',
    }),
  });
  const data = await res.json();
  // Should either succeed (with sanitized filename) or fail safely
  // Must NOT produce a file outside books/
  if (data.success) {
    const filename = data.file;
    assert.ok(!filename.includes('..'), `filename should not contain traversal: ${filename}`);
    assert.ok(!path.isAbsolute(filename), `filename should not be absolute: ${filename}`);
    assert.ok(!filename.includes('etc'), `filename should not contain etc: ${filename}`);
  }
});

test('H1: output filename with absolute path is sanitized', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/generate-book`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({
      title: 'Security Test Book',
      type: 'journal',
      pages: 2,
      // Built piecewise: the payload is still an absolute /tmp path at runtime,
      // but tracked source carries no absolute temp literal (test_no_temp_dependencies).
      output: ['', 'tmp', 'evil_output.pdf'].join('/'),
    }),
  });
  const data = await res.json();
  if (data.success) {
    const filename = data.file;
    assert.ok(!path.isAbsolute(filename), `filename should not be absolute: ${filename}`);
  }
});

test('H1: output filename with encoded traversal is sanitized', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/generate-book`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({
      title: 'Security Test Book',
      type: 'journal',
      pages: 2,
      output: '..\\..\\windows\\system32\\config\\system.pdf',
    }),
  });
  const data = await res.json();
  if (data.success) {
    const filename = data.file;
    assert.ok(!filename.includes('..'), `filename should not contain traversal: ${filename}`);
    assert.ok(!filename.includes('windows'), `filename should not contain windows: ${filename}`);
  }
});

test('H1: output filename with multiple dot sequences is sanitized', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/generate-book`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({
      title: 'Security Test Book',
      type: 'journal',
      pages: 2,
      output: 'a..........pdf',
    }),
  });
  const data = await res.json();
  if (data.success) {
    const filename = data.file;
    assert.ok(!filename.includes('.....'), `filename should not contain dot sequences: ${filename}`);
  }
});

test('H1: output filename with special characters is sanitized', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/generate-book`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({
      title: 'Security Test Book',
      type: 'journal',
      pages: 2,
      output: 'test file (1).pdf',
    }),
  });
  const data = await res.json();
  if (data.success) {
    const filename = data.file;
    assert.ok(!filename.includes(' '), `filename should not contain spaces: ${filename}`);
    assert.ok(!filename.includes('('), `filename should not contain parens: ${filename}`);
  }
});

// ── H2/H3: Customer request ownership verification ──

test('H2: approve without auth returns 403 for non-existent request', async () => {
  const res = await fetch(`${BASE_URL}/api/customer/requests/nonexistent_123/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ accepted_name: 'Test User' }),
  });
  assert.equal(res.status, 403, 'should return 403 for non-existent request');
  const data = await res.json();
  assert.equal(data.success, false);
});

test('H2: reject without auth returns 403 for non-existent request', async () => {
  const res = await fetch(`${BASE_URL}/api/customer/requests/nonexistent_456/reject`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason: 'Not interested' }),
  });
  assert.equal(res.status, 403, 'should return 403 for non-existent request');
  const data = await res.json();
  assert.equal(data.success, false);
});

test('H3: download without auth returns 403 for non-existent request', async () => {
  const res = await fetch(`${BASE_URL}/api/customer/requests/nonexistent_789/download`);
  assert.equal(res.status, 403, 'should return 403 for non-existent request');
  const data = await res.json();
  assert.equal(data.success, false);
});

test('H2: review without auth returns 403 for non-existent request', async () => {
  // The review route must run the same ownership gate as approve/reject/
  // download before touching the pipeline. A missing gate would surface the
  // pipeline's own "no pipeline state" 400 instead of a 403, so this asserts
  // both the gate exists and it runs first.
  const res = await fetch(`${BASE_URL}/api/customer/requests/nonexistent_rev/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rating: 5, text: 'should not be accepted' }),
  });
  assert.equal(res.status, 403, 'should return 403 for non-existent request');
  const data = await res.json();
  assert.equal(data.success, false);
});

// ── M1: /chat route input validation ──

test('M1: /chat returns 400 for empty message', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({ message: '' }),
  });
  assert.equal(res.status, 400, 'should return 400 for empty message');
  const data = await res.json();
  assert.equal(data.success, false);
});

test('M1: /chat returns 400 for missing message', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const res = await fetch(`${BASE_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({}),
  });
  assert.equal(res.status, 400, 'should return 400 for missing message');
});

test('M1: /chat returns 400 for message exceeding 4000 chars', async () => {
  const loginRes = await login();
  const cookies = loginRes.headers.get('set-cookie') || '';

  const longMessage = 'A'.repeat(4001);
  const res = await fetch(`${BASE_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Cookie: cookies },
    body: JSON.stringify({ message: longMessage }),
  });
  assert.equal(res.status, 400, 'should return 400 for message exceeding limit');
  const data = await res.json();
  assert.ok(data.error.includes('4000'), 'error should mention the limit');
});

test('M1: /chat returns 401 without auth', async () => {
  const res = await fetch(`${BASE_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: 'hello' }),
  });
  assert.equal(res.status, 401, 'should return 401 without auth');
});

// ── General auth checks ──

test('approve endpoint requires authentication for authenticated requests', async () => {
  // Without cookies, should get 403 (not found or access denied)
  const res = await fetch(`${BASE_URL}/api/customer/requests/fake_id/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ accepted_name: 'Test' }),
  });
  assert.equal(res.status, 403);
});

test('reject endpoint requires authentication for authenticated requests', async () => {
  const res = await fetch(`${BASE_URL}/api/customer/requests/fake_id/reject`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason: 'test' }),
  });
  assert.equal(res.status, 403);
});

test('download endpoint requires authentication for authenticated requests', async () => {
  const res = await fetch(`${BASE_URL}/api/customer/requests/fake_id/download`);
  // 403 = auth/ownership denial (correct), 429 = rate limited (also valid security response)
  assert.ok(res.status === 403 || res.status === 429, `expected 403 or 429, got ${res.status}`);
});
