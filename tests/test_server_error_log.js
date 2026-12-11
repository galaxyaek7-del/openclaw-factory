// lib/server_error_log.js — the non-fatal server errors that had no log at all
// (2026-12-09).
//
// Real defect this pins down: mcp_pilot/gf_readonly_server.py whitelists four log
// sources for the read-only `recent_logs` tool, and `server_errors` -> errors.log had
// no writer anywhere in the repo, so that tool returned "log not found" on every
// call since it shipped. server.js's last error handler sent the stack to
// console.error only, which lands mixed with startup banners in
// logs/server_supervised.log — not a place where error history can be read.
//
// No network, no server: the file lives in a temp dir and `now` is injected.
//
//   node --test tests/test_server_error_log.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { ensureLogFile, logServerError, rotateLog, sanitizeText } = require('../lib/server_error_log.js');

function tmpFile(suffix = '.log') {
  return path.join(os.tmpdir(), `server_errors_${process.pid}_${Date.now()}_${Math.random().toString(36).slice(2)}${suffix}`);
}

function readLines(file) {
  try { return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean); } catch { return []; }
}

test('ensureLogFile creates the file once and never throws', () => {
  const file = tmpFile();
  try {
    assert.equal(ensureLogFile(file), true);
    assert.equal(fs.existsSync(file), true);
    assert.equal(fs.statSync(file).size, 0);
    // second boot must be a no-op, not an error or a truncation of existing history
    fs.appendFileSync(file, '{"at":"x"}\n');
    assert.equal(ensureLogFile(file), true);
    assert.equal(readLines(file).length, 1);
  } finally { fs.rmSync(file, { force: true }); }
});

test('ensureLogFile reports failure instead of throwing on an unusable path', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sel_'));
  try {
    // a directory where a file is expected: mkdir succeeds, writeFileSync throws EISDIR
    assert.equal(ensureLogFile(dir), false);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('logServerError appends one parseable JSON line with the request context', () => {
  const file = tmpFile();
  try {
    const at = '2026-12-09T12:00:00.000Z';
    const ok = logServerError({
      kind: 'request_error',
      method: 'POST',
      path: '/api/agent/scout',
      status: 500,
      type: null,
      message: 'boom',
      stack: 'Error: boom\n    at handler (server.js:8703:15)',
    }, { file, now: () => at });
    assert.equal(ok, true);
    const [line] = readLines(file);
    const entry = JSON.parse(line);
    assert.equal(entry.at, at);
    assert.equal(entry.kind, 'request_error');
    assert.equal(entry.method, 'POST');
    assert.equal(entry.path, '/api/agent/scout');
    assert.equal(entry.status, 500);
    assert.equal(entry.message, 'boom');
    assert.match(entry.stack, /server\.js:8703/);
    // one call, one line: a second call must append, not rewrite
    logServerError({ kind: 'request_error', message: 'second' }, { file, now: () => at });
    assert.equal(readLines(file).length, 2);
  } finally { fs.rmSync(file, { force: true }); }
});

test('a logging failure returns false and never throws — the 500 path must survive it', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sel_'));
  try {
    // a directory where a file is expected
    assert.equal(logServerError({ message: 'x' }, { file: dir }), false);
    // a regular file used as a parent directory: recursive mkdir cannot fix ENOTDIR
    const blocker = path.join(dir, 'blocker');
    fs.writeFileSync(blocker, 'not a directory');
    assert.equal(logServerError({ message: 'y' }, { file: path.join(blocker, 'errors.log') }), false);
    // no entry at all must not throw either
    assert.doesNotThrow(() => logServerError(null, { file: path.join(dir, 'ok.log') }));
    assert.equal(readLines(path.join(dir, 'ok.log')).length, 1);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('credential-shaped text is redacted on write, not left for the reader', () => {
  const cases = [
    ['1234567890:AAHdqTcvCH1vGWJxfj4pW4QxR5qXyZ8nQwI', '[REDACTED]'],   // Telegram bot token
    ['sk-' + 'abcdef1234567890abcdef1234567890', '[REDACTED]'],         // API key (built at runtime: a fake key must not trip the secret scanner)
    ['https://x.example/?access_token=abc123def456&v=1', '[REDACTED]'], // env/query style
    ['digest ' + 'a'.repeat(64), '[REDACTED]'],                         // sha256 hex
    ['opaque ' + 'z'.repeat(40), '[REDACTED]'],                         // long opaque run
  ];
  for (const [input, expected] of cases) {
    const out = sanitizeText(input);
    assert.ok(out.includes(expected), `${input.slice(0, 24)}... -> ${out}`);
    assert.ok(!/AAHdqTcv|abcdef1234|abc123def456/.test(out), `leaked: ${out}`);
  }
  // a 40-char hex run is a git commit id and must survive — the doctor reads those
  const sha = 'a1b2c3d4e5f60718293a4b5c6d7e8f9012345678';
  assert.equal(sanitizeText(`commit ${sha} landed`), `commit ${sha} landed`);
});

test('redaction reaches nested values, including the stack string', () => {
  const file = tmpFile();
  try {
    logServerError({
      message: 'unauthorized',
      stack: 'Error: token=supersecretvalue\n    at f (server.js:1:1)',
      meta: { url: 'https://api.example/v1?api_key=deadbeefcafe1234', note: 'ok' },
    }, { file, now: () => '2026-12-09T12:00:00.000Z' });
    const entry = JSON.parse(readLines(file)[0]);
    assert.ok(!entry.stack.includes('supersecretvalue'), entry.stack);
    assert.ok(!JSON.stringify(entry.meta).includes('deadbeefcafe1234'));
    assert.equal(entry.meta.note, 'ok');
  } finally { fs.rmSync(file, { force: true }); }
});

test('the log rotates instead of growing without bound', () => {
  const file = tmpFile();
  try {
    fs.writeFileSync(file, JSON.stringify({ at: 'old', message: 'first entry that is long enough to matter' }) + '\n');
    const oldSize = fs.statSync(file).size;
    assert.ok(oldSize > 0);

    // under the cap: nothing rotates
    assert.equal(rotateLog(file, { maxBytes: oldSize + 1000, keep: 1 }), false);
    assert.equal(readLines(file).length, 1);

    // over the cap: the old generation is kept as .1, the file itself is emptied
    assert.equal(rotateLog(file, { maxBytes: 10, keep: 1 }), true);
    assert.equal(readLines(file).length, 0);
    assert.equal(readLines(`${file}.1`).length, 1);
    assert.match(readLines(`${file}.1`)[0], /first entry/);

    // logServerError honours the same cap through its own options: an oversized
    // file is rotated before the new line, so .1 keeps the old entries.
    fs.writeFileSync(file, 'x'.repeat(500) + '\n');
    logServerError({ message: 'after rotate' }, { file, maxBytes: 10, keep: 1, now: () => '2026-12-09T12:00:00.000Z' });
    assert.equal(readLines(file).length, 1);
    assert.match(readLines(file)[0], /after rotate/);
    assert.equal(readLines(`${file}.1`).length, 1);
    assert.match(readLines(`${file}.1`)[0], /^x{500}$/);
  } finally {
    for (const f of [file, `${file}.1`, `${file}.2`]) fs.rmSync(f, { force: true });
  }
});

test('keep:0 truncates rather than leaving an unbounded file', () => {
  const file = tmpFile();
  try {
    fs.writeFileSync(file, 'x'.repeat(500) + '\n');
    assert.equal(rotateLog(file, { maxBytes: 10, keep: 0 }), true);
    assert.equal(fs.statSync(file).size, 0);
    assert.equal(fs.existsSync(`${file}.1`), false);
  } finally { fs.rmSync(file, { force: true }); }
});
