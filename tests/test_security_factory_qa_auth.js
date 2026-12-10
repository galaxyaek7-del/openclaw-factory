// Security regression test for the factory/QA auth hardening (FOUNDER DIRECTIVE
// — SECURITY & PERMISSION HARDENING AUDIT). Verifies that the unauthenticated
// arbitrary-file-read primitive on /api/qa/evaluate (filePath) and the
// unauthenticated state-mutating /api/factory/run are now closed.
//
//   node --test tests/test_security_factory_qa_auth.js
//
// Boots a real server.js subprocess with INTERNAL_SERVICE_TOKEN set, mirroring
// tests/test_api_contract.js. No real secrets required.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('child_process');
const path = require('path');

const PORT = 3195; // distinct from p0_security(3196), security_p1(3197), login_security(3198), api_contract(3199)
const BASE_URL = `http://localhost:${PORT}`;
const TEST_PASSWORD = 'sec-test-password';
const TEST_INTERNAL_TOKEN = 'sec-test-internal-token';
const REPO_ROOT = path.join(__dirname, '..');

let serverProcess;

async function waitForServer(timeoutMs = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${BASE_URL}/health`);
      if (res.status) return;
    } catch {
      // not up yet
    }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not become ready in time');
}

test.before(async () => {
  serverProcess = spawn(process.execPath, ['server.js'], {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      PORT: String(PORT),
      MISSION_CONTROL_PASSWORD: TEST_PASSWORD,
      INTERNAL_SERVICE_TOKEN: TEST_INTERNAL_TOKEN,
    },
  });
  serverProcess.stderr.on('data', (d) => process.stderr.write(`[server] ${d}`));
  await waitForServer();
});

test.after(() => {
  if (serverProcess) serverProcess.kill();
});

test('POST /api/qa/evaluate content-only (no filePath) stays 200 unauthenticated', async () => {
  const res = await fetch(`${BASE_URL}/api/qa/evaluate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content: 'hello world', productType: 'text', classification: 'TEST' }),
  });
  assert.equal(res.status, 200, 'read-only content QA must remain reachable for internal tooling');
});

test('POST /api/qa/evaluate WITH filePath is 401 unauthenticated (file-read primitive closed)', async () => {
  const res = await fetch(`${BASE_URL}/api/qa/evaluate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filePath: '../../etc/passwd', classification: 'TEST' }),
  });
  assert.equal(res.status, 401, 'unauthenticated filePath must be rejected');
});

test('POST /api/qa/evaluate WITH filePath + internal token is 200', async () => {
  const res = await fetch(`${BASE_URL}/api/qa/evaluate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Internal-Token': TEST_INTERNAL_TOKEN },
    body: JSON.stringify({ filePath: 'package.json', classification: 'TEST' }),
  });
  assert.equal(res.status, 200, 'authorized caller may use filePath');
});

test('POST /api/factory/run is 401 unauthenticated (state-mutating route closed)', async () => {
  const res = await fetch(`${BASE_URL}/api/factory/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ taskName: 'sec-test', classification: 'TEST' }),
  });
  assert.equal(res.status, 401, 'unauthenticated factory/run must be rejected');
});

test('POST /api/factory/run + internal token is not 401', async () => {
  const res = await fetch(`${BASE_URL}/api/factory/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Internal-Token': TEST_INTERNAL_TOKEN },
    body: JSON.stringify({ taskName: 'sec-test', classification: 'TEST' }),
  });
  assert.notEqual(res.status, 401, 'authorized caller may run factory/run');
});
