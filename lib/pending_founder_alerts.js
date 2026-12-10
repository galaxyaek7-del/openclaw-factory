'use strict';

// Undelivered founder alerts are kept and retried instead of being lost
// (2026-12-09).
//
// Real incident: on 2026-12-09 06:45:56 the loop logged
//   {step:'recovery_notify', event:'error', error:'This operation was aborted'}
//   {step:'founder_alert', event:'not_delivered', channel:'none'}
// eleven seconds after respawn, while the network was still coming out of modern
// standby. sendFounderAlert() correctly reported delivered:false — and the payload
// was dropped, because nothing held it. The factory's own "did the founder find out"
// question had no memory: a single failed send was indistinguishable from never
// having tried.
//
// This is the same rule the golden-opportunity path already follows ("a failed send
// must be retryable on the next tick, not silently marked as sent"), extended to
// every founder alert. It is a plain JSONL queue drained from the loop's own tick —
// no daemon, no scheduler, nothing new running on its own (ADR-107/110/115/142/147/157
// still forbid those; this only stores a line and retries when the loop already runs).

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const DEFAULT_FILE = path.join(ROOT, 'data', 'founder_alerts_pending.jsonl');
const MAX_ATTEMPTS = parseInt(process.env.FOUNDER_ALERT_MAX_ATTEMPTS || '8', 10);

// Canonical, key-order-independent serialization at EVERY depth.
//
// The previous `JSON.stringify(payload, Object.keys(payload).sort())` passed the
// sorted key list as JSON's *replacer allowlist*, not a sort. It only appeared to
// work for flat payloads: every nested key whose name was not also a top-level key
// serialized as nothing, so two genuinely different nested payloads (e.g. two
// retry_queue_status by_task counts) hashed to the SAME id and one was dropped as a
// "duplicate". Sorting recursively fixes that while keeping the flat guarantee.
// A volatile field such as generated_at intentionally stays in the identity: a later
// event is a later event, not the same alert (see the attempt-cap test).
function canonicalize(value) {
  if (Array.isArray(value)) return value.map(canonicalize);
  if (value && typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).sort()) out[key] = canonicalize(value[key]);
    return out;
  }
  return value;
}

// Stable across runs: the payload is what the founder will read, so two identical
// payloads are one alert, not two queue entries.
function alertId(payload) {
  const stable = JSON.stringify(canonicalize(payload || {}));
  return crypto.createHash('sha1').update(stable).digest('hex').slice(0, 16);
}

function readEntries(file = DEFAULT_FILE) {
  let raw;
  try { raw = fs.readFileSync(file, 'utf8'); } catch { return []; }
  const out = [];
  for (const line of raw.split('\n')) {
    if (!line.trim()) continue;
    try { out.push(JSON.parse(line)); } catch { /* a corrupt line must not lose the rest */ }
  }
  return out;
}

function writeEntries(entries, file = DEFAULT_FILE) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, entries.map((e) => JSON.stringify(e)).join('\n') + (entries.length ? '\n' : ''), 'utf8');
  fs.renameSync(tmp, file);
}

// Returns {queued, duplicate, exhausted}. An alert that already failed MAX_ATTEMPTS
// times is not queued again — retrying forever would turn one outage into a flood.
function enqueue(payload, { file = DEFAULT_FILE, maxAttempts = MAX_ATTEMPTS, now = () => new Date().toISOString() } = {}) {
  const entries = readEntries(file);
  const id = alertId(payload);
  const existing = entries.find((e) => e.id === id);
  if (existing) {
    if (existing.attempts >= maxAttempts) return { queued: false, duplicate: true, exhausted: true, id };
    return { queued: false, duplicate: true, exhausted: false, id };
  }
  entries.push({ id, payload, attempts: 0, first_at: now(), last_at: now(), last_error: null });
  writeEntries(entries, file);
  return { queued: true, duplicate: false, exhausted: false, id };
}

// Drains the queue through `send(payload)` — the same signature sendFounderAlert
// exposes. Delivered (true) and relay-acknowledged ('unconfirmed') both count as
// done: an n8n acknowledgement is not proof of delivery, but it is proof the message
// left this machine, so holding it would re-send on every tick.
// Returns {tried, delivered, kept, exhausted}.
async function flush(send, { file = DEFAULT_FILE, maxAttempts = MAX_ATTEMPTS, now = () => new Date().toISOString() } = {}) {
  const entries = readEntries(file);
  if (!entries.length) return { tried: 0, delivered: 0, kept: 0, exhausted: 0 };
  const kept = [];
  let delivered = 0;
  let exhausted = 0;
  for (const entry of entries) {
    let result = null;
    try {
      result = await send(entry.payload);
    } catch (err) {
      result = { delivered: false, error: err.message };
    }
    if (result && (result.delivered === true || result.delivered === 'unconfirmed')) {
      delivered += 1;
      continue;
    }
    entry.attempts += 1;
    entry.last_at = now();
    entry.last_error = (result && (result.error || result.direct_error)) || 'not delivered';
    if (entry.attempts >= maxAttempts) {
      exhausted += 1;
      continue; // dropped on purpose; a live retry stays visible in the log instead
    }
    kept.push(entry);
  }
  writeEntries(kept, file);
  return { tried: entries.length, delivered, kept: kept.length, exhausted };
}

function pendingCount(file = DEFAULT_FILE) {
  return readEntries(file).length;
}

module.exports = { alertId, enqueue, flush, pendingCount, readEntries, DEFAULT_FILE, MAX_ATTEMPTS };
