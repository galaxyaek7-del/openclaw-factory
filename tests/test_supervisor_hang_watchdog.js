// Hang watchdog sleep-vs-real-hang verdict (2026-12-09).
//
// Real incident this pins down: every hung_child_killed in supervisor.log landed on
// the exact second Windows left modern standby — 06:45:41 (age 21,608,100 ms),
// 21:40:59 (17,452,476), 16:34:27 (14,639,505), 06:33:24 (14,614,267),
// 02:29:50 (40,102,802) — against STALE_MS = 2,700,000 (45 min). Node timers do not
// fire while the system is suspended, so those ages are standby time, not hang time,
// and the SIGKILL hit a healthy loop mid-task: that is what produced
// NEEDS_CONFIRMATION (manual resolve 2026-12-08), the aborted founder alert seconds
// after respawn, and the 6h silent gap in factory_loop.log.
//
// Pure-verdict coverage only; spawn/restart integration stays in test_supervisor.js.
//
//   node --test tests/test_supervisor_hang_watchdog.js

const test = require('node:test');
const assert = require('node:assert/strict');

const { hangVerdict } = require('../scripts/supervisor.js');

const STALE_MS = 45 * 60 * 1000;      // SUPERVISOR_STALE_MS=2700000 (start_factory_supervised.ps1)
const INTERVAL_MS = 60 * 1000;        // min(60000, max(1000, STALE_MS/4)) as computed in startHangWatchdog

function verdict(over = {}) {
  return hangVerdict({ ageMs: 0, driftMs: INTERVAL_MS, intervalMs: INTERVAL_MS, staleMs: STALE_MS, ...over });
}

test('fresh heartbeat with normal drift is not killed', () => {
  const v = verdict({ ageMs: 5 * 60 * 1000 });
  assert.equal(v.suspension, false);
  assert.equal(v.gapMs, 0);
  assert.equal(v.kill, false);
  assert.equal(v.awakeAgeMs, 5 * 60 * 1000, 'no suspension: awake age is the plain age');
});

test('stale heartbeat with normal drift is killed — the original behaviour is preserved', () => {
  const v = verdict({ ageMs: STALE_MS + 60 * 1000 });
  assert.equal(v.suspension, false);
  assert.equal(v.kill, true);
  assert.equal(v.awakeAgeMs, STALE_MS + 60 * 1000);
});

test('a missing heartbeat file (age 0) is never proof of a hang', () => {
  assert.equal(verdict({ ageMs: 0 }).kill, false);
  assert.equal(verdict({ ageMs: 0, driftMs: 6 * 60 * 60 * 1000 }).kill, false);
});

test('drift at exactly the threshold is not yet a suspension', () => {
  const v = verdict({ ageMs: STALE_MS + 1000, driftMs: INTERVAL_MS * 3 });
  assert.equal(v.suspension, false, 'strict >: 3x the interval is still a normal check');
  assert.equal(v.kill, true, 'so the plain age rule applies');
});

test('drift one millisecond past the threshold is a suspension', () => {
  const v = verdict({ ageMs: STALE_MS + 1000, driftMs: INTERVAL_MS * 3 + 1 });
  assert.equal(v.suspension, true);
});

test('standby freeze: 6h sleep around a healthy loop is not a hang (the 2026-12-09 incident)', () => {
  // factory_loop.log last written 00:45:33, killed 06:45:41 with age_ms 21,608,100.
  // The loop had ticked normally right up to the sleep; only the OS was suspended.
  const v = verdict({ ageMs: 21608100, driftMs: 21600000 });
  assert.equal(v.suspension, true);
  assert.equal(v.kill, false, 'a loop frozen by standby is not a hung loop');
  assert.ok(v.awakeAgeMs < STALE_MS, `awake age ${v.awakeAgeMs} must stay under ${STALE_MS}`);
  assert.ok(v.awakeAgeMs < 5 * 60 * 1000, 'only the pre-sleep silence counts, not the 6h of standby');
});

test('the largest observed false kill (11h age, 2026-12-08 02:29:50) is also cleared', () => {
  const v = verdict({ ageMs: 40102802, driftMs: 40042802 });
  assert.equal(v.suspension, true);
  assert.equal(v.kill, false);
  assert.ok(v.awakeAgeMs < STALE_MS);
});

test('a hang that began before the sleep still kills across the standby gap', () => {
  // Heartbeat written, loop hangs, 50 min of awake silence, then 6h of standby.
  // awake age = 50 min at last check + one interval = 51 min > 45 min.
  const ageMs = 6 * 60 * 60 * 1000 + 50 * 60 * 1000;
  const driftMs = 6 * 60 * 60 * 1000;
  const v = verdict({ ageMs, driftMs });
  assert.equal(v.suspension, true);
  assert.equal(v.kill, true, 'sleep must not launder a hang that predates it');
  assert.ok(v.awakeAgeMs > STALE_MS);
});

test('a hang shorter than STALE_MS before the sleep is not killed on resume', () => {
  // 20 min of awake silence, then 6h standby: 20 min + one interval < 45 min.
  const ageMs = 6 * 60 * 60 * 1000 + 20 * 60 * 1000;
  const driftMs = 6 * 60 * 60 * 1000;
  const v = verdict({ ageMs, driftMs });
  assert.equal(v.suspension, true);
  assert.equal(v.kill, false);
});

test('awake age is age minus only the unobservable stretch, never negative', () => {
  // A short drift with a much larger age cannot credit more gap than elapsed time.
  const v = verdict({ ageMs: 10 * 60 * 1000, driftMs: 5 * 60 * 1000 });
  assert.equal(v.suspension, true);
  assert.equal(v.gapMs, 5 * 60 * 1000 - INTERVAL_MS);
  assert.ok(v.awakeAgeMs >= 0);
  assert.equal(v.kill, false);
});

test('every real kill from supervisor.log is reproduced by the pre-fix rule and cleared by the new one', () => {
  // {age_ms, drift_ms} reconstructed from supervisor.log + the Kernel-Power resume
  // timestamps the kills landed on. drift is the standby stretch the watchdog missed.
  const incidents = [
    { age_ms: 21608100, drift_ms: 21600000 }, // 2026-12-09 06:45:41
    { age_ms: 17452476, drift_ms: 17400000 }, // 2026-12-08 21:40:59
    { age_ms: 14639505, drift_ms: 14580000 }, // 2026-12-08 16:34:27
    { age_ms: 14614267, drift_ms: 14580000 }, // 2026-12-08 06:33:24
    { age_ms: 40102802, drift_ms: 40042802 }, // 2026-12-08 02:29:50
  ];
  for (const i of incidents) {
    assert.ok(i.age_ms > STALE_MS, 'the old rule did kill these');
    const v = verdict({ ageMs: i.age_ms, driftMs: i.drift_ms });
    assert.equal(v.suspension, true, `incident ${i.age_ms} must be read as a suspension`);
    assert.equal(v.kill, false, `incident ${i.age_ms} must no longer be killed`);
  }
});

test('a genuine awake hang with no suspension is still killed after STALE_MS', () => {
  // The supervisor's own check runs every INTERVAL_MS, so drift stays at one interval
  // while the loop is silent: gap is 0 and the full age counts.
  for (const ageMs of [STALE_MS + 1, 60 * 60 * 1000, 12 * 60 * 60 * 1000]) {
    const v = verdict({ ageMs, driftMs: INTERVAL_MS });
    assert.equal(v.suspension, false);
    assert.equal(v.kill, true, `age ${ageMs} must still kill`);
  }
});

test('a supervisor stalled (not the OS) defers the kill by one check instead of losing it', () => {
  // Event-loop starvation of 10 min is read as a suspension, so the kill moves to the
  // next check rather than firing on a misread age — it must not be dropped.
  const v = verdict({ ageMs: STALE_MS + 5 * 60 * 1000, driftMs: 10 * 60 * 1000 });
  assert.equal(v.suspension, true);
  assert.equal(v.kill, false, 'defers: the awake credit eats part of the age');
  const next = verdict({ ageMs: STALE_MS + 5 * 60 * 1000 + INTERVAL_MS, driftMs: INTERVAL_MS });
  assert.equal(next.kill, true, 'the very next normal check kills it');
});
