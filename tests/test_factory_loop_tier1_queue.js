// Integration test for factory_loop.js's tier1_queue step (2026-12-16):
// the durable Tier-1 queue had proven restart recovery but no caller. These
// tests use an isolated queue file, never data/factory_change_queue.jsonl, and
// limit=1 so the report_render artifact is never written for real.
//
//   node --test tests/test_factory_loop_tier1_queue.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const fl = require('../factory_loop.js');

const PYTHON = process.env.PYTHON || 'python';

function readQueue(file) {
  return fs.readFileSync(file, 'utf8').trim().split(/\r?\n/).filter(Boolean).map(JSON.parse);
}

test('factory_loop wires the queue exactly once per tick (no duplicate step)', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'factory_loop.js'), 'utf8');
  assert.equal((src.match(/markStep\('tier1_queue'\)/g) || []).length, 1,
    'tier1_queue must be a single step; a duplicate drains the queue twice per tick');
  assert.equal(src.includes('tier1_change_queue'), false,
    'stale duplicate tier1_change_queue step is still wired');
});

test('runTier1Queue: nonexistent interpreter -> ok:false with a detail', async () => {
  const result = await fl.runTier1Queue({ pythonPath: 'this-binary-does-not-exist-anywhere' });
  assert.equal(result.ok, false);
  assert.ok(result.detail && result.detail.length > 0);
});

test('runTier1Queue: interpreter that cannot run the script -> ok:false parse-failure', async () => {
  const result = await fl.runTier1Queue({ pythonPath: 'node' });
  assert.equal(result.ok, false);
  assert.ok(result.detail && result.detail.length > 0);
});

test('runTier1Queue: enqueues once, deduplicates, then executes a whitelisted task', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gf-tier1-'));
  const queuePath = path.join(dir, 'queue.jsonl');
  try {
    const first = await fl.runTier1Queue({ queuePath, limit: 0, pythonPath: PYTHON });
    assert.equal(first.ok, true, first.detail);
    assert.equal(first.action, 'enqueued');
    assert.ok(fs.existsSync(queuePath), 'queue file was not created');

    const lines = readQueue(queuePath);
    const keys = lines.map((e) => e.idempotency_key).filter(Boolean);
    assert.equal(new Set(keys).size, keys.length, 'duplicate idempotency key in one enqueue pass');
    assert.ok(keys.some((k) => k.startsWith('daily:health_check:')), 'health_check not enqueued');
    assert.ok(keys.some((k) => k.startsWith('daily:report_render:')), 'report_render not enqueued');
    assert.ok(lines.every((e) => e.tier === 'TIER_1_AUTO'), 'non-Tier-1 task entered the queue');

    const second = await fl.runTier1Queue({ queuePath, limit: 0, pythonPath: PYTHON });
    assert.equal(second.ok, true, second.detail);
    assert.equal(second.action, 'none', 'a second same-day pass re-enqueued work');

    const afterDedupe = readQueue(queuePath);
    const counts = {};
    for (const e of afterDedupe) {
      if (e.idempotency_key) counts[e.idempotency_key] = (counts[e.idempotency_key] || 0) + 1;
    }
    assert.ok(Object.values(counts).every((n) => n === 1), 'duplicate enqueue row persisted');

    // limit=1 runs priority 10 (health_check) first; report_render stays QUEUED
    // so this test never writes a real report artifact.
    const third = await fl.runTier1Queue({ queuePath, limit: 1, pythonPath: PYTHON });
    assert.equal(third.ok, true, third.detail);
    assert.equal(third.action, 'ran');
    assert.equal(third.executed.length, 1);
    assert.equal(third.executed[0].action, 'health_check');
    assert.equal(third.executed[0].state, 'EXECUTED');

    const final = readQueue(queuePath);
    const health = final.find((e) => e.action === 'health_check' && e.idempotency_key);
    assert.ok(health, 'health_check enqueue record disappeared');
    assert.ok(final.some((e) => e.id === health.id && e.state === 'DONE' && e.verified === true),
      'health_check never reached a verified DONE state');
    assert.ok(final.some((e) => e.action === 'report_render' && e.state === 'QUEUED'),
      'report_render should remain queued at limit=1');
    assert.ok(final.every((e) => e.state !== 'EXECUTED'), 'legacy EXECUTED state leaked into the queue');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
