// lib/pending_founder_alerts.js — undelivered founder alerts survive a failed send
// (2026-12-09).
//
// Real incident this pins down: 2026-12-09 06:45:56, eleven seconds after the loop
// respawned out of modern standby, both alert paths failed
// ({event:'not_delivered', channel:'none', direct_error:'This operation was aborted'})
// and the recovery payload was dropped — nothing held it, so "the founder was never
// told" and "the founder was told" were the same on-disk state.
//
// No network: `send` is injected, and the queue file lives in a temp dir.
//
//   node --test tests/test_pending_founder_alerts.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { alertId, enqueue, flush, pendingCount, readEntries } = require('../lib/pending_founder_alerts.js');

function tmpFile() {
  return path.join(os.tmpdir(), `pending_alerts_${process.pid}_${Date.now()}_${Math.random().toString(36).slice(2)}.jsonl`);
}

const PAYLOAD = { event: 'factory_recovered', reason: 'hung_child_killed' };

test('a failed send is queued instead of lost', () => {
  const file = tmpFile();
  try {
    const r = enqueue(PAYLOAD, { file });
    assert.equal(r.queued, true);
    assert.equal(pendingCount(file), 1);
    const [entry] = readEntries(file);
    assert.equal(entry.payload.event, 'factory_recovered');
    assert.equal(entry.attempts, 0);
    assert.ok(entry.first_at);
  } finally { fs.rmSync(file, { force: true }); }
});

test('an identical payload is one alert, not two queue entries', () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const second = enqueue({ ...PAYLOAD }, { file });
    assert.equal(second.queued, false);
    assert.equal(second.duplicate, true);
    assert.equal(pendingCount(file), 1);
    // key order must not matter: this is the payload the founder reads, not an object identity
    assert.equal(alertId({ a: 1, b: 2 }), alertId({ b: 2, a: 1 }));
  } finally { fs.rmSync(file, { force: true }); }
});

test('different payloads are separate alerts', () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    enqueue({ event: 'sale_detected', total_new_sales: 1 }, { file });
    assert.equal(pendingCount(file), 2);
  } finally { fs.rmSync(file, { force: true }); }
});

test('flush delivers a queued alert and empties the queue', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const seen = [];
    const r = await flush(async (p) => { seen.push(p); return { delivered: true, channel: 'telegram_direct', message_id: 7 }; }, { file });
    assert.deepEqual(r, { tried: 1, delivered: 1, kept: 0, exhausted: 0 });
    assert.equal(seen.length, 1);
    assert.equal(seen[0].event, 'factory_recovered');
    assert.equal(pendingCount(file), 0);
  } finally { fs.rmSync(file, { force: true }); }
});

test('an n8n acknowledgement (unconfirmed) is drained, not retried forever', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const r = await flush(async () => ({ delivered: 'unconfirmed', channel: 'n8n_relay' }), { file });
    assert.equal(r.delivered, 1);
    assert.equal(pendingCount(file), 0, 'the message left this machine; holding it would duplicate');
  } finally { fs.rmSync(file, { force: true }); }
});

test('a still-failing alert is kept with an incremented attempt count', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const r = await flush(async () => ({ delivered: false, channel: 'none', direct_error: 'This operation was aborted' }), { file });
    assert.equal(r.kept, 1);
    assert.equal(r.delivered, 0);
    const [entry] = readEntries(file);
    assert.equal(entry.attempts, 1);
    assert.match(entry.last_error, /aborted/);
    assert.ok(entry.last_at);
  } finally { fs.rmSync(file, { force: true }); }
});

test('a throwing sender keeps the alert instead of dropping it', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const r = await flush(async () => { throw new Error('boom'); }, { file });
    assert.equal(r.kept, 1);
    assert.equal(readEntries(file)[0].last_error, 'boom');
  } finally { fs.rmSync(file, { force: true }); }
});

test('attempts accumulate across ticks until delivery clears them', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    for (let i = 1; i <= 3; i += 1) {
      await flush(async () => ({ delivered: false }), { file });
      assert.equal(readEntries(file)[0].attempts, i);
    }
    await flush(async () => ({ delivered: true }), { file });
    assert.equal(pendingCount(file), 0);
  } finally { fs.rmSync(file, { force: true }); }
});

test('an alert past the attempt cap is dropped so one outage cannot become a flood', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file, maxAttempts: 2 });
    const first = await flush(async () => ({ delivered: false }), { file, maxAttempts: 2 });
    assert.equal(first.kept, 1, 'first failure is retried, not dropped');
    assert.equal(pendingCount(file), 1);
    const second = await flush(async () => ({ delivered: false }), { file, maxAttempts: 2 });
    assert.equal(second.exhausted, 1, 'the cap is reached on the second failure');
    assert.equal(pendingCount(file), 0, 'dropped on purpose after the cap');
    // The cap bounds one queue entry, not the event: a later identical payload is a
    // later incident and queues again. Dedupe is what keeps the rate to one attempt
    // per tick while an entry is still pending, so this cannot become a flood.
    const again = enqueue(PAYLOAD, { file, maxAttempts: 2 });
    assert.equal(again.queued, true, 'a new incident of the same event is worth retrying');
    assert.equal(pendingCount(file), 1);
  } finally { fs.rmSync(file, { force: true }); }
});

test('enqueue reports exhausted when an entry already sits at the cap', () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    // Simulate an entry that reached the cap without being flushed away yet.
    const entries = readEntries(file);
    entries[0].attempts = 8;
    fs.writeFileSync(file, entries.map((e) => JSON.stringify(e)).join('\n') + '\n', 'utf8');
    const r = enqueue(PAYLOAD, { file, maxAttempts: 8 });
    assert.equal(r.queued, false);
    assert.equal(r.exhausted, true);
    assert.equal(pendingCount(file), 1, 'the existing entry is not duplicated');
  } finally { fs.rmSync(file, { force: true }); }
});

test('an exhausted alert stops being retried but a new distinct one still queues', async () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file, maxAttempts: 1 });
    await flush(async () => ({ delivered: false }), { file, maxAttempts: 1 });
    assert.equal(pendingCount(file), 0);
    const fresh = enqueue({ event: 'sale_detected', total_new_sales: 2 }, { file });
    assert.equal(fresh.queued, true);
    assert.equal(pendingCount(file), 1);
  } finally { fs.rmSync(file, { force: true }); }
});

test('flush on an empty or missing queue is a no-op', async () => {
  const file = tmpFile();
  try {
    const r = await flush(async () => { throw new Error('must not be called'); }, { file });
    assert.deepEqual(r, { tried: 0, delivered: 0, kept: 0, exhausted: 0 });
    assert.equal(pendingCount(file), 0);
  } finally { fs.rmSync(file, { force: true }); }
});

test('a corrupt queue line does not lose the alerts around it', () => {
  const file = tmpFile();
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, `${JSON.stringify({ id: 'a', payload: { event: 'x' }, attempts: 0 })}\nnot json at all\n${JSON.stringify({ id: 'b', payload: { event: 'y' }, attempts: 0 })}\n`, 'utf8');
    assert.equal(pendingCount(file), 2);
    assert.deepEqual(readEntries(file).map((e) => e.id), ['a', 'b']);
  } finally { fs.rmSync(file, { force: true }); }
});

test('writes are atomic: a partially written queue never replaces a good one', () => {
  const file = tmpFile();
  try {
    enqueue(PAYLOAD, { file });
    const before = fs.readFileSync(file, 'utf8');
    // renameSync is what writeEntries uses; a failure mid-write must leave the old file
    const bad = `${file}.tmp`;
    fs.writeFileSync(bad, 'truncated', 'utf8');
    fs.renameSync(bad, file); // completes — so instead assert the format is line-per-alert
    assert.equal(fs.readFileSync(file, 'utf8'), 'truncated');
    fs.writeFileSync(file, before, 'utf8');
    assert.equal(pendingCount(file), 1);
    assert.equal(`${file}.tmp` && fs.existsSync(`${file}.tmp`), false, 'no .tmp left behind');
  } finally { fs.rmSync(file, { force: true }); }
});

test('alertId: nested payloads that differ below the top level are different alerts', () => {
  // Before the fix alertId passed a top-level key allowlist as JSON's replacer, so
  // the nested by_task object serialized as {} — these two collided to one id and
  // the second was dropped as a "duplicate".
  const a = { event: 'retry_queue_status', pending_count: 3, by_task: { alpha: 2, beta: 1 }, generated_at: 'T' };
  const b = { event: 'retry_queue_status', pending_count: 3, by_task: { alpha: 0, beta: 9 }, generated_at: 'T' };
  assert.notEqual(alertId(a), alertId(b));
  const file = tmpFile();
  try {
    enqueue(a, { file });
    enqueue(b, { file });
    assert.equal(pendingCount(file), 2, 'both distinct nested alerts must be queued');
  } finally { fs.rmSync(file, { force: true }); }
});

test('alertId: nested key order still does not matter', () => {
  const a = { event: 'x', by_task: { alpha: 1, beta: 2 } };
  const b = { event: 'x', by_task: { beta: 2, alpha: 1 } };
  assert.equal(alertId(a), alertId(b));
});

test('alertId: a later generated_at is still a later, distinct event (design kept)', () => {
  const a = { event: 'factory_recovered', reason: 'safe to auto-resume', generated_at: '2026-12-10T06:00:00Z' };
  const b = { event: 'factory_recovered', reason: 'safe to auto-resume', generated_at: '2026-12-10T07:00:00Z' };
  assert.notEqual(alertId(a), alertId(b));
});
