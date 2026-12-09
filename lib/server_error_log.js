'use strict';

// A real log for the non-fatal errors server.js already produces but never stored
// (2026-12-09).
//
// Dead-path incident: mcp_pilot/gf_readonly_server.py whitelists four log sources
// for the doctor's read-only `recent_logs` tool, and three of them resolve to files
// that exist (factory_loop.log, supervisor.log, server_crashes.log). The fourth,
// `server_errors` -> errors.log, resolved to a file nothing in the repo wrote, so
// that tool has returned "log not found (errors.log)" on every call since it shipped.
// The test that should have caught it (tests/test_gf_mcp_tools.py) only asserted that
// LOG_SOURCES contains two keys; it never checked that each key resolves to a path
// with a writer behind it.
//
// What this file backs: the last Express error handler (server.js) answers a
// malformed request with 400 and anything else with a 500 carrying no details, and
// sends the stack to console.error. That lands in logs/server_supervised.log mixed
// together with startup banners and supervisor lifecycle events — real, but not a
// place where "what failed, how often" can be read. Fatal errors already have their
// own file (server_crashes.log, written by the uncaughtException/unhandledRejection
// handlers) and deliberately stay there: duplicating them here would be noise, not
// coverage. This file is only for the non-fatal path.
//
// Two safety properties, both deliberate:
//   * every value is redacted with the same credential shapes mcp_pilot uses before
//     it is written — the repo is public, and an error message is exactly where a
//     token-bearing URL shows up (e.g. an upstream 401 echoing its own query).
//   * logging can never break a request: every entry point swallows its own failure,
//     the same rule server.js applies to finance_errors.log.
//
// The file is created empty at server boot (ensureLogFile) so the whitelisted MCP
// source is live from the first start instead of reporting "not found" until the
// first real 500 happens to occur.

const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const DEFAULT_FILE = process.env.SERVER_ERROR_LOG || path.join(ROOT, 'errors.log');
const MAX_BYTES = parseInt(process.env.SERVER_ERROR_LOG_MAX_BYTES || String(2 * 1024 * 1024), 10);
const KEEP = parseInt(process.env.SERVER_ERROR_LOG_KEEP || '2', 10);

// Mirrors mcp_pilot/gf_readonly_server.py::_SECRET_SHAPES / _LONG_HEX / _LONG_OPAQUE,
// in the same order, so a line written here and a line read back through the MCP tool
// are redacted the same way twice. A 40-char hex run is a git commit id and is kept;
// every other long hex or opaque run is not.
const SECRET_SHAPES = [
  /AKIA[0-9A-Z]{16}/g,
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/g,
  /gh[pousr]_[A-Za-z0-9]{36,}/g,
  /xox[baprs]-[A-Za-z0-9-]{10,}/g,
  /sk-[A-Za-z0-9]{20,}/g,
  /\b\d{8,10}:[A-Za-z0-9_-]{30,}\b/g,
  /(access_token|api[_-]?key|token|secret|password)=[^&\s"']+/gi,
];
const LONG_HEX = /\b[0-9a-fA-F]{16,}\b/g;
const LONG_OPAQUE = /[A-Za-z0-9_-]{36,}/g;
const SHA40 = /^[0-9a-f]{40}$/i;

function sanitizeText(value) {
  let out = String(value);
  for (const pattern of SECRET_SHAPES) out = out.replace(pattern, '[REDACTED]');
  out = out.replace(LONG_HEX, (m) => (m.length === 40 ? m : '[REDACTED]'));
  out = out.replace(LONG_OPAQUE, (m) => (SHA40.test(m) ? m : '[REDACTED]'));
  return out;
}

function sanitizeValue(value) {
  if (typeof value === 'string') return sanitizeText(value);
  if (Array.isArray(value)) return value.map(sanitizeValue);
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[sanitizeText(k)] = sanitizeValue(v);
    return out;
  }
  return value;
}

// Same rotation rule as scripts/supervisor.js::rotateLog and
// factory_loop.js::rotateLoopLog: an unbounded log on a long-running process is the
// defect those two already fixed, so errors.log gets the same treatment rather than
// becoming the third place where it was forgotten.
function rotateLog(file, { maxBytes = MAX_BYTES, keep = KEEP } = {}) {
  try {
    if (fs.statSync(file).size < maxBytes) return false;
  } catch { return false; }
  try {
    if (keep <= 0) {
      fs.writeFileSync(file, '');
      return true;
    }
    for (let i = keep; i >= 1; i -= 1) {
      const from = i === 1 ? file : `${file}.${i - 1}`;
      const to = `${file}.${i}`;
      try { fs.renameSync(from, to); } catch { /* an absent older generation is fine */ }
    }
    return true;
  } catch { return false; }
}

// Called once at server boot so the whitelisted `server_errors` MCP source reads an
// existing file (status OK, zero lines) instead of erroring with "log not found".
// Returns false rather than throwing: a failure to create a log must not stop boot.
function ensureLogFile(file = DEFAULT_FILE) {
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const existing = fs.existsSync(file) ? fs.statSync(file) : null;
    if (existing) return existing.isFile(); // a directory where the log belongs is a failure, not a success
    fs.writeFileSync(file, '', 'utf8');
    return true;
  } catch { return false; }
}

// Appends one JSON line. Returns true only if the line reached the disk. Never
// throws — this is called from the request-error path, where a logging failure must
// not turn a 500 into a hung request.
function logServerError(entry, { file = DEFAULT_FILE, now = () => new Date().toISOString(), maxBytes = MAX_BYTES, keep = KEEP } = {}) {
  try {
    const line = JSON.stringify(sanitizeValue({ at: now(), ...entry }));
    rotateLog(file, { maxBytes, keep });
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.appendFileSync(file, line + '\n', 'utf8');
    return true;
  } catch { return false; }
}

module.exports = { ensureLogFile, logServerError, rotateLog, sanitizeText, DEFAULT_FILE, MAX_BYTES, KEEP, ROOT };
