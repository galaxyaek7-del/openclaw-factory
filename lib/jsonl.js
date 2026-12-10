// Galaxy Forge — shared JSONL-reading primitive.
//
// Engineering Evolution Mode follow-up (Level 2 system analysis): this
// exact 5-line "read file, split on newline, parse each line, skip a
// corrupt one silently" pattern was independently reimplemented in at
// least 8 places across the repo (factory_loop.js, self_awareness.js,
// lib/recovery_log.js, and lib/dashboard_data.js's own internal
// readJsonlTail()) before this module existed. The root cause wasn't
// missing code — lib/dashboard_data.js already had a correct version —
// it was missing DISCOVERABILITY: that version lived inside a file named
// for a different purpose, so nothing signalled "reusable" to whoever
// wrote the next JSONL-reading function. This is the canonical, findable
// home for it now. scripts/check_jsonl_duplication.js is the permanent
// safeguard that stops the count from silently growing again — see that
// script's own header for how it works and how to update its baseline
// when a genuinely different behavior (not just another copy of this
// one) is needed.
//
// Two real, different behaviors are deliberately NOT handled here and
// should not be forced into this function via a mode flag: (1) a few
// server.js routes keep a corrupt line as `{ raw: line }` instead of
// discarding it, so a caller can see something was there and malformed;
// (2) scripts/ops_daily_checks.js counts corruption without consuming
// the parsed data at all (an integrity check, not a data read). Forcing
// either into this function's API would turn "one shared primitive"
// into a small configuration DSL — the actual complexity would move,
// not disappear. Both stay their own small, explicit, commented code.

const fs = require('fs');

// Under this size a finite-limit read uses the simple whole-file path; at
// or above it, only the tail is read from disk (stress test 2026-12-10:
// a 25 MB file cost 91 ms and full-file RSS to return just 5 lines).
const DEFAULT_TAIL_THRESHOLD_BYTES = 1024 * 1024;

// A UTF-8 BOM (written by e.g. PowerShell `Set-Content -Encoding utf8`) makes
// JSON.parse throw, which used to drop the FIRST real record silently. Strip
// it from the head of the content and from the head of any line before parsing.
function stripBom(s) {
  return s.charCodeAt(0) === 0xFEFF ? s.slice(1) : s;
}

function parseLines(rawLines) {
  return rawLines.map(line => {
    try { return JSON.parse(stripBom(line)); } catch (_) { return null; }
  }).filter(Boolean);
}

// Reads only the last `n` non-empty lines without loading the whole file:
// reads from the end in 64 KiB chunks until it has more than `n` newlines.
// '\n' (0x0A) never occurs inside a multi-byte UTF-8 sequence, so byte
// splitting is safe and the concatenated buffer decodes as valid UTF-8. If we
// began mid-line (pos > 0), the leading fragment is dropped.
function readTailLines(filePath, n) {
  const fd = fs.openSync(filePath, 'r');
  try {
    const size = fs.fstatSync(fd).size;
    const chunkSize = 64 * 1024;
    let pos = size;
    let buf = Buffer.alloc(0);
    let newlines = 0;
    while (pos > 0 && newlines <= n) {
      const readSize = Math.min(chunkSize, pos);
      pos -= readSize;
      const chunk = Buffer.allocUnsafe(readSize);
      fs.readSync(fd, chunk, 0, readSize, pos);
      buf = Buffer.concat([chunk, buf]);
      for (let i = 0; i < chunk.length; i += 1) if (chunk[i] === 0x0A) newlines += 1;
    }
    const lines = buf.toString('utf8').split('\n').filter(Boolean);
    if (pos > 0 && lines.length) lines.shift();
    return lines.slice(-n);
  } finally {
    fs.closeSync(fd);
  }
}

// Reads a JSONL file, silently skipping any line that fails to parse —
// a corrupt/partial line (e.g. from a crash mid-write) must never make
// the whole read throw. Returns [] if the file doesn't exist or can't be
// read at all. `limit` (default: read everything) tails the LAST N raw
// lines before parsing, not after. For a finite limit on a large file only
// the tail is read from disk; small files and the no-limit case keep the
// exact earlier whole-file behavior (any tail-read failure falls back to it).
function readJsonlEntries(filePath, limit = Infinity, options = {}) {
  if (!fs.existsSync(filePath)) return [];
  const tailThreshold = options.tailThresholdBytes ?? DEFAULT_TAIL_THRESHOLD_BYTES;
  try {
    if (!(Number.isFinite(limit) && limit >= 1)) {
      const all = stripBom(fs.readFileSync(filePath, 'utf8')).split('\n').filter(Boolean);
      return parseLines(Number.isFinite(limit) ? all.slice(-limit) : all);
    }
    let size = Infinity;
    try { size = fs.statSync(filePath).size; } catch (_) { size = Infinity; }
    if (size < tailThreshold) {
      const all = stripBom(fs.readFileSync(filePath, 'utf8')).split('\n').filter(Boolean);
      return parseLines(all.slice(-limit));
    }
    try {
      return parseLines(readTailLines(filePath, limit));
    } catch (_) {
      const all = stripBom(fs.readFileSync(filePath, 'utf8')).split('\n').filter(Boolean);
      return parseLines(all.slice(-limit));
    }
  } catch (_) {
    return [];
  }
}

module.exports = { readJsonlEntries, DEFAULT_TAIL_THRESHOLD_BYTES };
