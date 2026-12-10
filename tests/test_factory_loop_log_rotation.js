// factory_loop.js log rotation (founder arbitration 2026-11-18).
// Real finding: factory_loop.log had reached ~19 MB with no cap, because
// appendLoopLog() only ever appended. rotateLoopLog() now moves the file to a
// bounded generation before an append once it reaches the cap.
//
// Uses an isolated temp path throughout -- never the real factory_loop.log a
// running supervisor owns.
//
//   node --test tests/test_factory_loop_log_rotation.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { rotateLoopLog } = require('../factory_loop.js');

function tempLog(tag) {
  return path.join(os.tmpdir(), `test_loop_rotation_${tag}_${process.pid}_${Date.now()}_${Math.random().toString(36).slice(2)}.log`);
}

function cleanup(base, keep) {
  for (let i = 0; i <= keep + 1; i += 1) {
    try { fs.unlinkSync(i === 0 ? base : `${base}.${i}`); } catch { /* absent is fine */ }
  }
}

test('below the cap: no rotation, content untouched', () => {
  const log = tempLog('small');
  try {
    fs.writeFileSync(log, 'a\nb\n');
    assert.equal(rotateLoopLog(log, { maxBytes: 100, keep: 2 }), false);
    assert.equal(fs.readFileSync(log, 'utf8'), 'a\nb\n');
    assert.equal(fs.existsSync(`${log}.1`), false);
  } finally { cleanup(log, 2); }
});

test('at/over the cap: current becomes .1 and generations shift', () => {
  const log = tempLog('rotate');
  try {
    fs.writeFileSync(`${log}.1`, 'older\n');
    fs.writeFileSync(log, 'x'.repeat(50));
    assert.equal(rotateLoopLog(log, { maxBytes: 10, keep: 3 }), true);
    assert.equal(fs.existsSync(log), false);
    assert.equal(fs.readFileSync(`${log}.1`, 'utf8'), 'x'.repeat(50));
    assert.equal(fs.readFileSync(`${log}.2`, 'utf8'), 'older\n');
  } finally { cleanup(log, 3); }
});

test('keeping is bounded: the oldest generation is dropped, never accumulated', () => {
  const log = tempLog('bound');
  try {
    fs.writeFileSync(`${log}.1`, 'g1\n');
    fs.writeFileSync(`${log}.2`, 'g2\n');
    fs.writeFileSync(log, 'current\n');
    assert.equal(rotateLoopLog(log, { maxBytes: 1, keep: 2 }), true);
    assert.equal(fs.readFileSync(`${log}.1`, 'utf8'), 'current\n');
    assert.equal(fs.readFileSync(`${log}.2`, 'utf8'), 'g1\n');
    assert.equal(fs.existsSync(`${log}.3`), false);
  } finally { cleanup(log, 2); }
});

test('keep=0 truncates in place instead of renaming', () => {
  const log = tempLog('truncate');
  try {
    fs.writeFileSync(log, 'data\n');
    assert.equal(rotateLoopLog(log, { maxBytes: 1, keep: 0 }), true);
    assert.equal(fs.readFileSync(log, 'utf8'), '');
    assert.equal(fs.existsSync(`${log}.1`), false);
  } finally { cleanup(log, 0); }
});

test('a missing log is not an error and does not throw', () => {
  const log = tempLog('missing');
  try {
    assert.equal(rotateLoopLog(log, { maxBytes: 1, keep: 2 }), false);
  } finally { cleanup(log, 2); }
});
