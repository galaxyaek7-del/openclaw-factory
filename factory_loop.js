#!/usr/bin/env node
/**
 * Galaxy Forge — Self-Healing Loop (Task [8])
 *
 * Runs as its OWN process, separate from server.js, so a bug here can never
 * crash the dashboard (Constitution §7: Self-Healing / never terminate the
 * whole factory). It talks to the dashboard only over HTTP (/health,
 * /generate-book) and reads factory files directly on disk.
 *
 * Usage:
 *   node factory_loop.js                     # runs forever, one tick every 10 minutes
 *   node factory_loop.js --once              # runs a single tick and exits (testing)
 *   node factory_loop.js --weekly-report      # force-generate this week's report now
 *   node factory_loop.js --weekly-report --force  # ...and overwrite if already generated today
 *
 * Every Sunday (any tick that lands on a Sunday), if this week's report
 * doesn't exist yet, a weekly report is generated to:
 *   reports/WEEK_YYYY-MM-DD.md   (dated archive)
 *   FACTORY_WEEKLY_REPORT.md     (always-current copy of the latest report)
 * and a summary row is appended to FACTORY_STATUS.md.
 */

// Same trust model as server.js: this loop reads the shared .env directly
// (INTERNAL_SERVICE_TOKEN, PADDLE_API_KEY, GROQ_KEY, etc.) so the internal
// /api/sales/poll call authenticates instead of failing `unauthenticated`
// every tick (FINAL AUTONOMOUS REVENUE SWEEP 2026-08-15 finding).
require('dotenv').config({ quiet: true });

const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn, execSync, execFileSync } = require('child_process');
const selfAwareness = require('./self_awareness');
const n8nNotify = require('./lib/n8n_notify');
const founderAlert = require('./lib/founder_alert');
const pendingFounderAlerts = require('./lib/pending_founder_alerts');
const telegramDirect = require('./lib/telegram_direct');
const departmentEvents = require('./lib/department_events');
const {
  notifyN8nProductionEvent, buildGoldenHunterNotifyPayload,
  buildFactoryStoppedUnexpectedlyPayload, buildFactoryRecoveredPayload,
  buildRetryQueueStatusPayload,
  buildPendingReviewNeededPayload, buildNewSaleDetectedPayload,
} = n8nNotify;
const factoryState = require('./lib/factory_state');
const healthTrend = require('./lib/health_trend');
const { checkStartupSafety, resolveRecovery } = require('./scripts/factory_startup_check');

const FACTORY_DIR = __dirname;
const DASHBOARD_URL = process.env.DASHBOARD_URL || 'http://localhost:3000';
// Enterprise Security & Cyber Defense Mission, Phase 2, finding 2.1
// (2026-07-23): server.js's /api/distribute, /api/sales/poll, and
// /generate-book now require either a real Mission Control session (this
// process has none) or this shared secret, read from the same .env file
// server.js itself reads — same trust model as MISSION_CONTROL_PASSWORD,
// a single shared credential for a single-operator factory's own
// internal automation, not a fake per-service identity system.
const INTERNAL_SERVICE_TOKEN = process.env.INTERNAL_SERVICE_TOKEN;
function internalAuthHeaders() {
  return INTERNAL_SERVICE_TOKEN ? { 'X-Internal-Token': INTERNAL_SERVICE_TOKEN } : {};
}
// ADR-065 Step 3(a): separate from server.js's N8N_PRODUCTION_WEBHOOK_URL
// (a different, already-documented payload contract) — unset by default,
// same fail-safe-if-unconfigured discipline as that one. Points at the
// prepared n8n_workflows/04_Telegram_Notify.prepared.json workflow once the
// founder imports/activates it (n8n_workflows/README.md has the exact
// manual steps — a Telegram bot token is an external credential this
// factory cannot create for itself).
const N8N_TELEGRAM_WEBHOOK_URL = process.env.N8N_TELEGRAM_WEBHOOK_URL || null;
const INTERVAL_MS = 10 * 60 * 1000; // 10 minutes

// FACTORY_LOOP_LOG_PATH lets tests point this at a temp file. Without it,
// tests/test_factory_loop_tick_overlap.js wrote "simulated tick failure" and
// tick_skipped_overlap entries into the real production log (found 2026-10-22).
const LOOP_LOG = process.env.FACTORY_LOOP_LOG_PATH || path.join(FACTORY_DIR, 'factory_loop.log');
// Log rotation (founder arbitration 2026-11-18). Real finding: factory_loop.log
// had grown to ~19 MB (~3 months of ticks) with nothing capping it, on a machine
// with 96 GB free -- not yet fatal, but unbounded on a long-running supervisor.
// Rotate before an append once the file reaches the cap; keep a bounded number
// of generations. Best-effort by design: a rotation failure must never block a
// tick or lose the entry, so the caller still appends to the current file.
const LOOP_LOG_MAX_BYTES = parseInt(process.env.FACTORY_LOOP_LOG_MAX_BYTES || String(8 * 1024 * 1024), 10);
const LOOP_LOG_KEEP = parseInt(process.env.FACTORY_LOOP_LOG_KEEP || '3', 10);
// Kill switch + heartbeat (TASKS.md items 4-5, 2026-11-18). STOP is an
// emergency, human-owned switch: while it exists no new tick starts and the
// loop exits 0, so a supervisor treats it as a clean stop rather than a crash
// to restart. heartbeat.json is real liveness evidence written every cycle.
const STOP_FILE = process.env.FACTORY_STOP_PATH || path.join(FACTORY_DIR, 'STOP');
const HEARTBEAT_FILE = process.env.FACTORY_HEARTBEAT_PATH || path.join(FACTORY_DIR, 'data', 'heartbeat.json');
const SCOUT_LOG = path.join(FACTORY_DIR, 'scout_runs.log');
const FINANCE_FILE = path.join(FACTORY_DIR, 'finance_data.json');
const BOOKS_DIR = path.join(FACTORY_DIR, 'books');
const GENERATION_LOG_FILE = path.join(BOOKS_DIR, '_generation_log.jsonl');
const GOLDEN_JSON_FILE = path.join(FACTORY_DIR, 'golden_opportunities.json');
const GOLDEN_HUNTER_EVENTS_FILE = path.join(FACTORY_DIR, 'data', 'golden_hunter_events.jsonl');
// Persistent per-opportunity alert ledger: an opportunity is alerted at most
// once, ever. Distinct from the events log (which is an append-only history)
// and from any per-day state: the same niche must never re-alert on a later
// tick or a later day. Only a successful delivery is recorded.
const GOLDEN_ALERTS_SENT_FILE = path.join(FACTORY_DIR, 'data', 'golden_hunter_alerts_sent.json');
// Operational kill switch: create this file (or set GF_GOLDEN_ALERTS_ENABLED=false)
// to stop founder alerts without touching the scheduler or deleting any code.
const GOLDEN_ALERTS_DISABLED_FILE = path.join(FACTORY_DIR, 'data', 'golden_alerts.disabled');
const GOLDEN_FRESHNESS_MS = 24 * 60 * 60 * 1000; // ADR-009: >24h old = stale, skip without failing
const NEEDS_ATTENTION_FILE = path.join(FACTORY_DIR, 'NEEDS_ATTENTION.md');
const ATTENTION_STREAK_THRESHOLD = 3; // consecutive occurrences before flagging

// Real live publishing from the automatic loop requires BOTH this env var
// AND a platform secret (e.g. GUMROAD_ACCESS_TOKEN) — channels/gumroad_arm.py
// enforces the token check independently, so setting this alone can never
// push anything live. Absent (the default): every automatic distribution
// attempt stays dry_run, no exceptions (OCTOPUS_ARCHITECTURE.md §10.4/ADR-6).
// FOUNDER FREEZE (2026-11-05): the first paying customer is the only goal, so no loop may
// create a new digital product. GF_FREEZE_NEW_PRODUCTS=true (set in .env) stops every automatic
// path that builds or lists a product: book/PDF generation (triggerGenerateBook), Golden Hunter
// auto-production, the daily agent product chain, live distribution, and publish_approved
// (scripts/publish_approved_daily.py honours the same flag). Nothing is deleted: unset it to resume.
//
// DEMAND GATE (founder, second order 2026-11-05): with GF_DEMAND_GATED=true the freeze lifts ONLY while
// demand_gate.py reports real demand (a sale, an outside click, buyer interest, buyer-side market
// evidence). Fail-closed: if the gate cannot be evaluated, the freeze stays. While it is open at most
// GF_DEMAND_GATE_DAILY_CAP (default 3) new products are generated per day. Every other gate (QA,
// publication clearance, central Quality Gate, write gate) still applies on top.
const PRODUCT_FREEZE_FLAG = String(process.env.GF_FREEZE_NEW_PRODUCTS || '').toLowerCase() === 'true';
const DEMAND_GATED = String(process.env.GF_DEMAND_GATED || '').toLowerCase() === 'true';
const DEMAND_GATE_CACHE_MS = 10 * 60 * 1000;
let demandGateCache = { at: 0, value: null };

function readDemandGate(nowMs = Date.now(), runner = null) {
  if (demandGateCache.value && nowMs - demandGateCache.at < DEMAND_GATE_CACHE_MS) return demandGateCache.value;
  let value;
  try {
    const run = runner || ((cmd, args, opts) => execFileSync(cmd, args, opts));
    const out = run(process.platform === 'win32' ? 'python' : 'python3',
      [path.join(__dirname, 'demand_gate.py'), '--json'],
      { cwd: __dirname, encoding: 'utf-8', timeout: 20000, windowsHide: true });
    value = JSON.parse(out);
    if (typeof value.open !== 'boolean') throw new Error('malformed gate output');
  } catch (e) {
    value = { open: false, daily_cap: 0, signals: {}, why: 'demand gate unavailable, staying frozen: ' + String(e.message || e).slice(0, 120), error: true };
  }
  demandGateCache = { at: nowMs, value };
  return value;
}

function isProductFrozen() {
  if (!PRODUCT_FREEZE_FLAG) return false;
  if (!DEMAND_GATED) return true;
  return !readDemandGate().open;
}

// One production slot per new product while the gate is open (counter file, one JSON object per UTC day).
const DEMAND_SLOTS_PATH = process.env.GF_DEMAND_SLOTS_PATH || path.join(__dirname, 'data', 'demand_gate_slots.json');
function demandSlotsUsedToday(now = new Date()) {
  try {
    const doc = JSON.parse(fs.readFileSync(DEMAND_SLOTS_PATH, 'utf-8'));
    return doc.date === now.toISOString().slice(0, 10) ? Number(doc.used) || 0 : 0;
  } catch (_) { return 0; }
}
function takeDemandSlot(now = new Date()) {
  // returns true when a slot was taken (or no cap applies), false when today's cap is spent
  if (!PRODUCT_FREEZE_FLAG || !DEMAND_GATED) return true;
  const gate = readDemandGate();
  const used = demandSlotsUsedToday(now);
  if (!gate.open || used >= (gate.daily_cap || 0)) return false;
  try {
    fs.mkdirSync(path.dirname(DEMAND_SLOTS_PATH), { recursive: true });
    fs.writeFileSync(DEMAND_SLOTS_PATH, JSON.stringify({ date: now.toISOString().slice(0, 10), used: used + 1 }));
  } catch (_) { return false; }
  return true;
}
function livePublishEnabled() { return process.env.FACTORY_LIVE_PUBLISH === 'true' && !isProductFrozen(); }

// Real automatic production from a Golden Hunter discovery requires this
// separate, explicit flag — unset (the default) means the bridge always
// picks the top opportunity and RECORDS what it would produce, but never
// spends a real Groq call. ADR-009: not set anywhere in this repo/.env.
function autoProduceEnabled() { return process.env.FACTORY_AUTO_PRODUCE === 'true' && !isProductFrozen(); }
const REPORTS_DIR = path.join(FACTORY_DIR, 'reports');
const WEEKLY_REPORT_STABLE = path.join(FACTORY_DIR, 'FACTORY_WEEKLY_REPORT.md');
const OPPORTUNITIES_FILE = path.join(FACTORY_DIR, 'OPPORTUNITIES.md');
const FACTORY_STATUS_FILE = path.join(FACTORY_DIR, 'FACTORY_STATUS.md');
const MARKET_HUNTER_LOG = path.join(FACTORY_DIR, 'market_hunter_runs.log');
const REJECTED_NICHES_FILE = path.join(FACTORY_DIR, 'REJECTED_NICHES.md');
// GSC ownership verification (2026-09-25): the founder drops Google's
// official HTML verification file into gsc_inbox/ (see its README -- plain
// language, no CLI needed). The tick below auto-deploys it via the tested
// scripts/deploy_gsc_verification.py. Inbox HTML is never committed as-is;
// only the validated Google file reaches the repo root.
const GSC_INBOX_DIR = path.join(FACTORY_DIR, 'gsc_inbox');
const GSC_FILENAME_RE = /^google[a-z0-9]+\.html$/;
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;
const REJECTION_COOLDOWN_MS = WEEK_MS;

// ── PID LOCKFILE GUARD ──
// Two factory_loop.js instances were found running concurrently (audit
// task), ticking in near-lockstep and double-writing every log/state file
// and racing on triggerGenerateBook(). This guard refuses a second startup
// while a live instance already holds the lock. Acquired only from main()
// — i.e. only when this file is executed directly (`node factory_loop.js`)
// — never as a side effect of `require('./factory_loop')`, so importing
// this module's exported functions for reuse/testing stays side-effect-free.
const LOCK_FILE = path.join(FACTORY_DIR, '.factory_loop.lock');

function isPidAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return false;
  }
}

// V5.5 (2026-09-29) — PID-recycling guard. isPidAlive() via kill(pid, 0)
// only proves a PID EXISTS, not that it is still factory_loop.js: after an
// unclean death the OS recycles the PID (observed live this session: a
// stale lock holding PID 1588 matched a browser process, and every restart
// exited with "another factory_loop running" for 3 days). On win32, verify
// the process image is really node.js via tasklist (argv array — no shell,
// the PID is parseInt-validated before use). Any check failure keeps the
// fail-closed "treat as alive" behavior: a wrongly-skipped start is always
// safer than a double-run. An explicitly injected checker aside, tasklist is
// Windows-only; other platforms keep the established kill(pid, 0) behavior.
// execFn is injectable purely so tests can prove the reclaim/block paths
// without touching real processes — same convention as lockFile/exitFn.
function isPidAliveWithIdentity(pid, execFn = null) {
  try {
    process.kill(pid, 0);
  } catch (err) {
    return false; // PID genuinely gone — identical to isPidAlive
  }
  // An explicitly injected checker always runs (lets tests prove the
  // parse/reclaim paths on any platform); otherwise tasklist is Windows-only.
  const run = execFn || (process.platform !== 'win32' ? null : require('child_process').execFileSync);
  if (!run) return true;
  try {
    const out = run('tasklist', ['/FI', `PID eq ${Number(pid)}`, '/FO', 'CSV', '/NH'], { encoding: 'utf8' });
    const image = String(out).split(',')[0].replace(/"/g, '').trim().toLowerCase();
    if (!image) return true; // unparseable — fail closed, as before
    return image === 'node.exe';
  } catch (err) {
    return true; // tasklist unavailable — fail closed, as before
  }
}

// lockFile/exitFn are parameterized (defaulting to the real values) purely
// so tests can exercise this against an isolated temp file and a fake exit
// function — never the real, currently-running factory's own lock file.
//
// Atomic "write then publish" claim, replacing every former direct
// fs.writeFileSync(lockFile, pid, { flag: 'wx' }) call (2026-10-12).
//
// REAL BUG this closes: { flag: 'wx' } is a single JS call but NOT a single
// filesystem operation — it is open(O_CREAT|O_EXCL) followed by a separate
// write(). Between those two syscalls the path exists but is EMPTY. The CI
// failure this fix responds to (tests/test_factory_loop_lock.js's 8-process
// test, Linux-only — 5/5 local Windows runs could not reproduce it, matching
// this exact file's own prior 2026-10-05 comments about this bug class being
// Linux-CI-only) showed the WINNER's own final lock content read back as ''.
// The only path that can produce that: a second, unrelated process's blind
// first-line claim attempt (meant for the "no lock exists yet" case) landing
// in the brief window where a reclaiming winner had renamed the old lock
// aside but not yet recreated it — i.e. two independent { flag: 'wx' }
// call sites racing to fill the SAME brief "path absent" gap, each unaware
// of the other's in-flight write.
//
// Fix: never create the public lockFile path with empty-then-filled
// content. Write the pid to a throwaway, per-attempt-unique temp path first
// (no contention possible — the name embeds our own pid + a counter), then
// fs.linkSync() it into the real lockFile path. link() is a single atomic
// filesystem operation: the destination name either springs into existence
// already pointing at a fully-written inode, or the call fails EEXIST
// without creating anything — there is no intermediate "exists but empty"
// state for any other process to observe. Verified on this platform
// (Windows/NTFS) and relied on as standard POSIX behavior on Linux CI.
let _lockClaimCounter = 0;
function _claimLockAtomically(lockFile, pid) {
  const tmpPath = `${lockFile}.claim.${pid}.${process.hrtime.bigint()}.${_lockClaimCounter++}`;
  fs.writeFileSync(tmpPath, String(pid));
  try {
    fs.linkSync(tmpPath, lockFile);
  } finally {
    // The hard link we just created at lockFile is an independent directory
    // entry pointing at the same inode — removing this throwaway name never
    // affects lockFile's own content, win or lose.
    try { fs.unlinkSync(tmpPath); } catch (_) { /* best effort */ }
  }
}

// Return value (Unified Recovery System §2, 2026-07-18): true iff a stale
// lock (dead PID) was reclaimed — the real, concrete "did the previous
// instance die uncleanly" signal the new startup safety check needs.
// false for a clean create or a blocked-exit path. Purely additive — no
// existing caller reads this return value, so this changes no behavior.
function acquireLock(lockFile = LOCK_FILE, exitFn = process.exit, execFn = null) {
  // Red-team audit (Phase 10 follow-up) — MEDIUM finding, fixed: the old
  // version did existsSync -> read -> isPidAlive -> writeFileSync as four
  // separate calls, not one atomic operation, so two instances starting in
  // the same narrow window could both see "no live lock" and both write —
  // exactly the failure this guard exists to prevent (see comment above).
  // _claimLockAtomically() makes the common case (no lock file yet) a
  // single atomic publish: the OS itself guarantees only one process can
  // win it, no check-then-act gap, and no empty-file window (see its own
  // docstring above for the real bug this closes).
  try {
    _claimLockAtomically(lockFile, process.pid);
    return false;
  } catch (err) {
    if (err.code !== 'EEXIST') {
      console.error('[factory_loop] lockfile check failed, continuing without guard:', err.message);
      return false;
    }
  }
  // Tracks whether we have begun the stale-lock STEAL. Set immediately before
  // the rename and cleared never: once we start stealing, any unexpected
  // filesystem error means another process owns the transition, and the only
  // safe side is to stand down. See the outer catch for why this matters.
  let reclaiming = false;
  // A lock file already exists — check whether its owner is still alive.
  let existingPid;
  try {
    existingPid = parseInt(fs.readFileSync(lockFile, 'utf8').trim(), 10);
  } catch (readErr) {
    // Real race fixed 2026-10-05: the lock file can vanish between our failed
    // exclusive-create above and this read, because the previous owner released
    // it or another process is mid-reclaim (unlink -> create). The old code let
    // this fall through to the outer catch, which logs "continuing without
    // guard" and returns WITHOUT calling exitFn -- so the caller concluded it
    // had acquired a lock it does not hold. Two processes reclaiming the same
    // stale lock then both reported success, which is precisely what
    // tests/test_factory_loop_lock.js asserts against.
    //
    // Vanishing mid-flight means someone else owns the transition. Backing off
    // is the safe side, and it matches the identical ENOENT case in the
    // unlink path below.
    if (readErr.code === 'ENOENT') {
      console.log('[factory_loop] lock file changed hands during acquisition, exiting');
      exitFn(0);
      return false;
    }
    throw readErr;
  }
  // REAL BUG, found 2026-10-05 on the Linux CI, not locally. The assertion was
  //   "the lock file must hold the real winner's own pid"  ->  '' !== '3890'
  //
  // Cause: the lock is created with an exclusive create that WRITES THE PID
  // AFTERWARDS:
  //
  //   fs.writeFileSync(lockFile, String(process.pid), { flag: 'wx' });
  //
  // Between the file being created and the pid being written, the file EXISTS
  // but is EMPTY. A racing reader in that window does
  // `parseInt('')` -> NaN, and the old code then evaluated
  // `Number.isFinite(NaN) && ...` -> false, which it read as "no live owner",
  // i.e. DEAD. So it renamed the brand-new lock aside and restored it as an
  // EMPTY file -- overwriting the real winner's pid. The winner still believed
  // it held the lock, which is precisely the mutual-exclusion failure this
  // whole guard exists to prevent.
  //
  // "I could not read a pid" is not the same claim as "the owner is dead", and
  // only the second one justifies stealing. An unreadable lock is therefore
  // treated as "someone is mid-write, or the file is corrupt": stand down and
  // leave the file exactly as found. Losing is safe; corrupting a live owner's
  // lock is not.
  if (!Number.isFinite(existingPid)) {
    console.log('[factory_loop] lock file holds no readable pid (mid-write or corrupt), exiting without touching it');
    exitFn(0);
    return false;
  }
  try {
    if (isPidAliveWithIdentity(existingPid, execFn)) {
      console.log(`[factory_loop] another factory_loop running (PID ${existingPid}), exiting`);
      exitFn(0);
      return false;
    }
    // Zero-assumption audit follow-up — Medium finding, fixed: this used to
    // reclaim a stale lock with a plain writeFileSync, three separate calls
    // (read -> isPidAlive -> write) after the common-path fix above only
    // closed the "no lock file yet" race, not this one. Two processes
    // starting right after a crash (stale lock still present) could both
    // pass the dead-PID check above and both believe they'd reclaimed it.
    //
    // Real race fixed 2026-10-05. The previous fix here was unlink-then-
    // exclusive-create, justified in a comment as: "the OS guarantees only one
    // caller can ever successfully unlink the SAME directory entry — a second
    // caller's unlink throws ENOENT". That reasoning is WRONG. A directory entry
    // is a path, not a fixed inode: if A unlinks and re-creates before B's
    // unlink runs, B's unlink succeeds against A's BRAND NEW file and B's
    // exclusive-create then succeeds too. Both acquire. Measured locally with
    // two real racing processes:
    //   [{"pid":18952,"acquired":true},{"pid":16500,"acquired":true}]
    //
    // The fix is to make the steal verifiable rather than assumed:
    //   1. renameSync moves the lock aside atomically (ENOENT = someone else
    //      already took it, so we stand down);
    //   2. read back what we actually moved and compare it to the stale pid we
    //      decided to reclaim. If it differs, we stole a LIVE lock that changed
    //      hands between our read and our rename — so put it back byte for byte
    //      and stand down. Losing is the safe side.
    //   3. only then claim it with the exclusive create, which is the one
    //      primitive that actually grants mutual exclusion.
    reclaiming = true;
    const stolenAs = `${lockFile}.reclaim.${process.pid}.${Date.now()}`;
    try {
      fs.renameSync(lockFile, stolenAs);
    } catch (stealErr) {
      if (stealErr.code === 'ENOENT') {
        console.log('[factory_loop] another factory_loop already reclaimed the stale lock, exiting');
        exitFn(0);
        return false;
      }
      throw stealErr;
    }

    let stolenContent = null;
    try {
      stolenContent = fs.readFileSync(stolenAs, 'utf8').trim();
    } finally {
      try { fs.unlinkSync(stolenAs); } catch (_) { /* best effort */ }
    }

    if (stolenContent !== String(existingPid)) {
      // We removed a lock that had already changed hands. Put it back exactly
      // as found so its real owner is still guarded, then stand down.
      try {
        _claimLockAtomically(lockFile, stolenContent);
      } catch (_) {
        // Another process re-created it first; that is the correct outcome.
      }
      console.log('[factory_loop] stale lock changed hands during reclaim, restoring it and exiting');
      exitFn(0);
      return false;
    }

    try {
      _claimLockAtomically(lockFile, process.pid);
      return true;
    } catch (claimErr) {
      if (claimErr.code === 'EEXIST') {
        console.log('[factory_loop] lost the reclaim race at the final claim, exiting');
        exitFn(0);
        return false;
      }
      throw claimErr;
    }
  } catch (err) {
    // Disk full, permissions, etc. — never let the lockfile itself block
    // startup; worst case this run just isn't guarded against a duplicate.
    // REAL BUG, found 2026-10-05 by a two-process race test that failed only
    // ~1 run in 15, never deterministically. Original failure, verbatim:
    //
    //   [factory_loop] lockfile check failed, continuing without guard: ENOENT:
    //   no such file or directory, open '.../x.lock.reclaim.3292.1791193485282'
    //   {"pid":3292,"acquired":true,"exitedViaGuard":false}
    //
    // Both racing processes reported success while only one of them held the
    // lock. Why: the entry we had just renamed aside could not be read back
    // (it had been removed underneath us), the error escaped to here, and this
    // catch did two fatal things:
    //
    //   1. it returned WITHOUT calling exitFn. main() calls
    //      `const wasStaleLock = acquireLock()` and ignores the return value
    //      entirely, so "I was not told to exit" was silently interpreted as
    //      "I hold the lock". The losing process therefore ran a full
    //      concurrent factory loop against the real holder -- exactly what this
    //      guard exists to prevent, and it was completely silent.
    //   2. it told the caller it was "continuing without guard", which is only
    //      ever true for a genuine pre-claim infrastructure failure (the first
    //      exclusive-create above). Once the steal is under way, somebody else
    //      owns the lock transition; continuing is the unsafe side.
    //
    // Fix: if we were stealing, stand down. Losing is safe -- the winner is
    // already running -- whereas continuing unlocked was not.
    if (reclaiming) {
      console.log('[factory_loop] stale-lock reclaim failed mid-flight, exiting:', err.message);
      exitFn(0);
      return false;
    }
    // No steal was under way: this is the original, deliberate pre-claim
    // fallback for a genuine filesystem failure (disk full, permissions).
    console.error('[factory_loop] lockfile check failed, continuing without guard:', err.message);
    return false;
  }
}

function releaseLock(lockFile = LOCK_FILE) {
  try {
    fs.unlinkSync(lockFile);
  } catch (err) {
    // Nothing safe left to do on cleanup — file may already be gone, or may
    // belong to a newer process that reclaimed a stale lock after us.
  }
}

function rotateLoopLog(logPath = LOOP_LOG, { maxBytes = LOOP_LOG_MAX_BYTES, keep = LOOP_LOG_KEEP } = {}) {
  try {
    const size = fs.statSync(logPath).size;
    if (!(size >= maxBytes)) return false;
    if (!(keep > 0)) {
      fs.truncateSync(logPath, 0);
      return true;
    }
    for (let i = keep; i >= 1; i -= 1) {
      const target = `${logPath}.${i}`;
      const source = i === 1 ? logPath : `${logPath}.${i - 1}`;
      try { if (fs.existsSync(target)) fs.unlinkSync(target); } catch { /* retried by the rename below */ }
      if (fs.existsSync(source)) fs.renameSync(source, target);
    }
    return true;
  } catch (err) {
    // ENOENT: no log yet, nothing to rotate. Anything else is reported (the
    // caller still appends) -- rotation must never stand between a tick and
    // its log line.
    if (err.code !== 'ENOENT') console.error('[factory_loop] log rotation failed:', err.message);
    return false;
  }
}

function appendLoopLog(entry) {
  try {
    rotateLoopLog();
    fs.appendFileSync(LOOP_LOG, JSON.stringify({ timestamp: new Date().toISOString(), ...entry }) + '\n');
  } catch (err) {
    // If we can't even log, there's nothing safe left to do but say so on
    // stderr — this must never throw back into the caller.
    console.error('[factory_loop] failed to write factory_loop.log:', err.message);
  }
}

// ── CIRCUIT BREAKER (Anti-Fragility / Digital Sanitation) ──
// Root cause of the retry-storm this fixes: book_generator.py's
// generate_book() can return success:true (the PDF really was written) while
// still setting published:false (CONSTITUTION.md §17, Dual Inspection,
// blocked it). server.js's /generate-book handler used to drop `published`/
// `inspection` from its response entirely, so this loop had no way to tell
// a quarantined book from a real success — it just saw success:true and,
// finding no matching file on disk next tick (title/theme drift, re-runs,
// etc.), tried the exact same rejected niche again. Every 10 minutes.
// Every failure now becomes durable knowledge in REJECTED_NICHES.md instead.
function summarizeInspectionFailure(inspection) {
  if (!inspection) return 'سبب غير معروف (لا بيانات فحص مُرفَقة)';
  const failures = [
    ...((inspection.technical && inspection.technical.failures) || []),
    ...((inspection.commercial && inspection.commercial.failures) || []),
  ];
  return failures.length ? failures.join('؛ ') : 'رُفض دون سبب مُفصَّل';
}

function recordRejectedNiche(niche, title, reason) {
  const now = new Date();
  const entry = [
    `## 🚫 ${now.toISOString()}`,
    `**النيتش:** ${niche || ''}`,
    `**العنوان:** ${title || ''}`,
    `**السبب:** ${reason}`,
    '',
  ].join('\n') + '\n';
  try {
    if (!fs.existsSync(REJECTED_NICHES_FILE)) {
      fs.writeFileSync(REJECTED_NICHES_FILE,
        '# 🚫 Rejected Niches — ذاكرة قاطع الدائرة (Circuit Breaker)\n\n' +
        'نيتشات فشلت في اجتياز الفحص المزدوج (Dual Inspection, CONSTITUTION.md §17) — ' +
        'تُحفَظ هنا كي لا يُعاد توليدها ويُهدَر استدعاء Groq عليها قبل انتهاء فترة التهدئة ' +
        '(7 أيام). Anti-Fragility: كل فشل هنا معرفة دائمة، لا مجرد خطأ منسي.\n\n');
    }
    fs.appendFileSync(REJECTED_NICHES_FILE, entry);
  } catch (err) {
    console.error('[factory_loop] failed to write REJECTED_NICHES.md:', err.message);
  }
}

function readRejectedNiches() {
  if (!fs.existsSync(REJECTED_NICHES_FILE)) return [];
  const text = fs.readFileSync(REJECTED_NICHES_FILE, 'utf8');
  const blocks = text.split(/^## /m).slice(1); // drop the file header before the first entry
  const entries = [];
  for (const block of blocks) {
    const tsMatch = block.match(/^🚫\s*(\S+)/);
    const nicheMatch = block.match(/\*\*النيتش:\*\*\s*(.+)/);
    const reasonMatch = block.match(/\*\*السبب:\*\*\s*(.+)/);
    if (tsMatch && nicheMatch) {
      entries.push({
        timestamp: tsMatch[1],
        niche: nicheMatch[1].trim(),
        reason: reasonMatch ? reasonMatch[1].trim() : '',
      });
    }
  }
  return entries;
}

// Returns null if the niche is clear to try, or {reason, rejectedAt,
// retryAfter} if a cooldown from a past rejection is still active. The
// cooldown window is recomputed from `now` each call (not stored per-entry)
// so a single constant (REJECTION_COOLDOWN_MS) stays the one source of truth.
function isNicheRejected(niche, now = new Date()) {
  if (!niche) return null;
  const nicheLower = niche.trim().toLowerCase();
  const cutoffMs = now.getTime() - REJECTION_COOLDOWN_MS;
  const matches = readRejectedNiches().filter(e => e.niche.trim().toLowerCase() === nicheLower);
  if (!matches.length) return null;
  const latest = matches.reduce((a, b) => (Date.parse(a.timestamp) > Date.parse(b.timestamp) ? a : b));
  const rejectedMs = Date.parse(latest.timestamp);
  if (!Number.isFinite(rejectedMs) || rejectedMs < cutoffMs) return null; // cooldown expired
  return {
    reason: latest.reason,
    rejectedAt: latest.timestamp,
    retryAfter: new Date(rejectedMs + REJECTION_COOLDOWN_MS).toISOString(),
  };
}

// A real AbortController-based timeout — unlike a bare Promise.race, this
// actually cancels the underlying HTTP request instead of just abandoning it
// to keep running in the background after we stop waiting for it.
async function fetchWithTimeout(url, options, ms, label) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    return await fetch(url, { ...(options || {}), signal: controller.signal });
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`${label} timed out after ${ms}ms`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

// ── DIAGNOSE ──
async function diagnose() {
  try {
    // 15 s, not 5 s (2026-10-29): the first /health after a server start is cold
    // (7.3 s measured: PowerShell disk check + network probes). Later calls are
    // served from cache in ~0.03 s, so the longer limit costs nothing normally;
    // with 5 s the loop marked the server unreachable 6 times in one day and
    // skipped that tick's heal/hunt/publish steps.
    const res = await fetchWithTimeout(`${DASHBOARD_URL}/health`, {}, 15000, 'health');
    const health = await res.json();
    return { reachable: true, health };
  } catch (err) {
    return { reachable: false, error: err.message };
  }
}

function readScoutLog() {
  if (!fs.existsSync(SCOUT_LOG)) return [];
  const lines = fs.readFileSync(SCOUT_LOG, 'utf8').split('\n').filter(Boolean);
  const entries = [];
  for (const line of lines) {
    try { entries.push(JSON.parse(line)); } catch (_) { /* skip a malformed line, don't fail the read */ }
  }
  return entries;
}

function countBooks() {
  if (!fs.existsSync(BOOKS_DIR)) return 0;
  return fs.readdirSync(BOOKS_DIR).filter(f => f.toLowerCase().endsWith('.pdf')).length;
}

// The last line of books/_generation_log.jsonl is the exact record
// book_generator.py's generate_book() wrote for the request that just
// completed (schemas/product.py's Product.from_jsonl_record() bridges
// this same record into a Product) — _log_generation() is called
// synchronously right before generate_book() returns, so by the time
// /generate-book's HTTP response reaches us, the record is already on disk.
function readLastGenerationRecord(logPath = GENERATION_LOG_FILE) {
  if (!fs.existsSync(logPath)) return null;
  const lines = fs.readFileSync(logPath, 'utf8').split('\n').filter(Boolean);
  if (!lines.length) return null;
  try {
    return JSON.parse(lines[lines.length - 1]);
  } catch (_) {
    return null;
  }
}

function formatDistributionAction(distribution) {
  return { action: distribution.ok ? 'distributed' : 'failed', detail: distribution.detail };
}

// Calls the distribution backbone (distributor.py, via server.js's
// POST /api/distribute) for one already-generated, already-inspected
// record. dry_run stays true unless a human has explicitly set
// FACTORY_LIVE_PUBLISH=true — and even then, channels/gumroad_arm.py
// independently refuses to push live without GUMROAD_ACCESS_TOKEN. Every
// attempt (dry-run or live, success or failure) is recorded to
// data/sales_ledger.jsonl by distributor.py itself, regardless of the
// outcome here.
async function triggerDistribute(record) {
  try {
    const res = await fetchWithTimeout(`${DASHBOARD_URL}/api/distribute`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...internalAuthHeaders() },
      body: JSON.stringify({ record, dry_run: !livePublishEnabled() }),
    }, 140000, 'api-distribute');
    const data = await res.json();

    if (!data.success) {
      return { ok: false, dry_run: null, detail: `فشل التوزيع: ${data.error}`, outcomes: null };
    }

    const outcomes = data.outcomes || [];
    const summary = outcomes.length
      ? outcomes.map(o => {
          if (!o.attempted) return `${o.arm}: تخطّي (${o.skip_reason})`;
          const r = o.result;
          return `${o.arm}: ${r.ok ? 'نجاح' : 'فشل'}${r.dry_run ? ' [dry-run]' : ' [حي]'}${r.error ? ' — ' + r.error : ''}`;
        }).join('؛ ')
      : 'لا أذرع مسجَّلة';

    return { ok: true, dry_run: data.dry_run, detail: summary, outcomes };
  } catch (err) {
    return { ok: false, dry_run: null, detail: `فشل الاتصال بـ /api/distribute: ${err.message}`, outcomes: null };
  }
}

// ── SALES POLL (ADR-016) ──
// Calls POST /api/sales/poll (scripts/poll_sales.py) every tick so a real
// Gumroad sale is recorded to data/sales_ledger.jsonl without a human ever
// running --sales by hand. Fails safe exactly like triggerDistribute: no
// GUMROAD_ACCESS_TOKEN means channels/gumroad_arm.py's get_sales() reports
// a skip_reason, never a crash, and this function turns that into a normal
// "none" tick action, not a "failed" one.
async function pollSales(reachable) {
  if (!reachable) {
    return { action: 'skipped', detail: 'السيرفر غير متاح — تخطي استطلاع المبيعات هذه الدورة' };
  }
  try {
    const res = await fetchWithTimeout(`${DASHBOARD_URL}/api/sales/poll`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...internalAuthHeaders() },
      body: JSON.stringify({}),
    }, 60000, 'api-sales-poll'); // 2026-11-05: above the server's own 45s kill, so a slow poll ends as a clean server error instead of a client abort (3 aborts in 24h)
    const data = await res.json();

    if (!data.success) {
      return { action: 'failed', detail: `فشل استطلاع المبيعات: ${data.error}` };
    }

    const outcomes = data.outcomes || [];
    const summary = outcomes.length
      ? outcomes.map(o => {
          if (o.skip_reason) return `${o.arm}: تخطّي (${o.skip_reason})`;
          if (o.error) return `${o.arm}: خطأ (${o.error})`;
          return `${o.arm}: ${o.new_sales} مبيعة جديدة`;
        }).join('؛ ')
      : 'لا أذرع مسجَّلة';

    const totalNewSales = data.total_new_sales || 0;
    if (totalNewSales > 0) {
      // Fire-and-forget, same discipline as every other n8n notify call —
      // a Telegram hiccup must never affect the real, already-recorded sale.
      notifyFactoryRecoveryEvent(buildNewSaleDetectedPayload(outcomes, totalNewSales)).catch(() => {});
    }

    return {
      action: totalNewSales > 0 ? 'found_sales' : 'none',
      detail: `استطلاع المبيعات: ${summary}`,
    };
  } catch (err) {
    return { action: 'failed', detail: `فشل الاتصال بـ /api/sales/poll: ${err.message}` };
  }
}

// B38 low-disk mode (2026-10-29): C: reached 1.3% free (opencode.db, 127 GB).
// A full disk can cut a JSONL append in half and corrupt a ledger. Below
// LOW_DISK_GB free, the loop stops the heaviest writer -- PDF/cover generation,
// which all goes through triggerGenerateBook() -- and keeps ledgers, monitoring
// and alerts running. Refreshed at the start of every tick from the disk check.
const LOW_DISK_GB = 2;
let lowDisk = { active: false, free_gb: null };

function lowDiskState(checks) {
  const d = checks && checks.disk;
  const free = d && typeof d.free_gb === 'number' ? d.free_gb : null;
  return { active: free != null && free < LOW_DISK_GB, free_gb: free };
}

function setLowDiskState(state) { lowDisk = state || { active: false, free_gb: null }; }

async function triggerGenerateBook(brief) {
  if (isProductFrozen()) {
    return { ok: false, frozen: true,
      detail: 'تجميد المنتجات الجديدة (GF_FREEZE_NEW_PRODUCTS=true): لا توليد كتب/منتجات' };
  }
  if (!takeDemandSlot()) {
    return { ok: false, frozen: true,
      detail: 'بوابة الطلب: استُنفد سقف اليوم من المنتجات الجديدة (GF_DEMAND_GATE_DAILY_CAP)' };
  }
  if (lowDisk.active) {
    return { ok: false, low_disk: true,
      detail: `وضع القرص المنخفض: ${lowDisk.free_gb}GB حرة (< ${LOW_DISK_GB}GB) — توليد الكتب/الأغلفة موقوف مؤقتاً` };
  }
  try {
    const res = await fetchWithTimeout(`${DASHBOARD_URL}/generate-book`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...internalAuthHeaders() },
      body: JSON.stringify({
        title: brief.title,
        topic: brief.topic,
        chapters: brief.chapters,
        audience: brief.audience,
        price: brief.price,
        // ADR-071: forwards product_type:"techdoc" through to server.js's
        // /generate-book when briefFromGoldenOpportunity() built a ladder-
        // tagged brief — undefined for every other brief (JSON.stringify
        // drops it), so this is a no-op for every existing caller.
        ...(brief.product_type ? { product_type: brief.product_type } : {}),
      }),
    }, 150000, 'generate-book');
    const data = await res.json();

    // success:true + published:false means Dual Inspection quarantined it
    // (CONSTITUTION.md §17) — a real, distinct outcome from a plain failure.
    // NOTE: the actual REJECTED_NICHES.md write now happens inside
    // book_generator.py's generate_book() itself (CONSTITUTION.md §19/§20
    // fix — every caller of /generate-book, including Scout, shares that
    // one recording point now). Recording it AGAIN here would double-write
    // the same rejection every time hunt() calls this endpoint — this stays
    // read-only: just recognizing the outcome to report it correctly.
    if (data.success && data.published === false) {
      const reason = summarizeInspectionFailure(data.inspection);
      return { ok: false, rejected: true, detail: `تم التوليد لكن رُفض النشر (Dual Inspection): ${reason}` };
    }

    if (!data.success) {
      // data.error was undefined on 2026-11-06 22:01 (the whole reply was swallowed as "undefined"): say what came back instead
      return { ok: false, detail: `فشل التوليد: ${data.error || data.message || ('رد غير متوقع: ' + JSON.stringify(data).slice(0, 160))}` };
    }

    // data.success && data.published === true from here on: BOTH inspectors
    // passed (CONSTITUTION.md §17 — Technical/QA + Commercial Auditor). No
    // human step from here — hand the fresh record straight to the
    // distributor automatically (Publishing Council, OCTOPUS_ARCHITECTURE.md).
    const result = { ok: true, detail: `تم توليد الكتاب: ${data.filename} (${data.pages} صفحة)` };
    const record = readLastGenerationRecord();
    if (!record || record.file !== data.filename) {
      result.distribution = {
        ok: false, dry_run: null, outcomes: null,
        detail: 'تعذّر مطابقة سجل التوليد الأخير في books/_generation_log.jsonl — تخطّي التوزيع الآلي هذه المرة',
      };
    } else {
      result.distribution = await triggerDistribute(record);
    }
    return result;
  } catch (err) {
    return { ok: false, detail: `فشل الاتصال بـ /generate-book: ${err.message}` };
  }
}

// ── GOLDEN HUNTER BRIDGE (ADR-009) ──
// Connects market_hunter.py/profit_oracle.py's daily output
// (golden_opportunities.json) to actual production — the gap identified in
// AUTOMATION_GAPS_REPORT.md §1: discovery ran automatically but nothing
// ever consumed it. This bridge is read-only toward Golden Hunter itself —
// it never imports or calls market_hunter.py/profit_oracle.py, only reads
// their already-written output file.

// 2026-11-06: the same low-score niche was re-evaluated every tick and logged 5,574 identical "skipped" events (133 a day, in two files).
// A skip identical to the newest record (same niche and reason) on the same UTC day is not written again; the tick result is unchanged.
function isRepeatedGoldenHunterSkip(fields, logPath, now = new Date()) {
  if (fields.action !== 'skipped' || !fields.niche || !fields.reason) return false;
  try {
    const size = fs.statSync(logPath).size;
    const fd = fs.openSync(logPath, 'r');
    const len = Math.min(size, 8192);
    const buf = Buffer.alloc(len);
    fs.readSync(fd, buf, 0, len, size - len);
    fs.closeSync(fd);
    const lines = buf.toString('utf8').split(String.fromCharCode(10)).filter((l) => l.trim().startsWith('{'));
    const last = JSON.parse(lines[lines.length - 1]);
    return last.action === 'skipped' && last.niche === fields.niche && last.reason === fields.reason
      && String(last.timestamp || '').slice(0, 10) === now.toISOString().slice(0, 10);
  } catch (_) { return false; }
}

function appendGoldenHunterEvent(fields, logPath = GOLDEN_HUNTER_EVENTS_FILE, departmentEventsLogPath = departmentEvents.DEFAULT_LOG_PATH) {
  try {
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    if (isRepeatedGoldenHunterSkip(fields, logPath)) return { timestamp: new Date().toISOString(), ...fields, _deduped: true };
    const record = { timestamp: new Date().toISOString(), ...fields };
    fs.appendFileSync(logPath, JSON.stringify(record) + '\n');
    // EOS Phase 2, Round 2 (2026-07-19): also emits a real correlation-
    // index entry -- envelope only (no business data duplicated), same
    // call site as the real write above, never a re-derivation scan.
    // Best-effort: a department_events write failure must never affect
    // the real golden_hunter_events.jsonl record just written.
    try {
      departmentEvents.emit({
        department: 'golden_hunter', event_type: `golden_hunter.${fields.action || 'event'}`,
        ref_id: fields.niche || null, source_log: 'data/golden_hunter_events.jsonl',
        summary: fields.detail || fields.action || '',
      }, departmentEventsLogPath);
    } catch (_) { /* best effort, never blocks the real event log */ }
    return record;
  } catch (err) {
    // Logging failure must never break the tick itself.
    console.error('[factory_loop] failed to write golden_hunter_events.jsonl:', err.message);
    return { ...fields, _logFailed: true };
  }
}

function readGoldenHunterEvents(logPath = GOLDEN_HUNTER_EVENTS_FILE) {
  if (!fs.existsSync(logPath)) return [];
  const lines = fs.readFileSync(logPath, 'utf8').split('\n').filter(Boolean);
  const events = [];
  for (const line of lines) {
    try { events.push(JSON.parse(line)); } catch (_) { /* skip a malformed line */ }
  }
  return events;
}

function normalizeNiche(niche) {
  return String(niche || '').trim().toLowerCase();
}

// The same real opportunity is re-evaluated every tick. A delivered founder
// alert must never repeat: this is alert state, never a decision or a
// production gate. A failed delivery does not count, so a real outage can
// still be retried on the next tick. Kept for backward compatibility and
// audit reads; the authoritative gate is the persistent ledger below.
function goldenHunterAlertAlreadySentToday(niche, logPath = GOLDEN_HUNTER_EVENTS_FILE, nowMs = Date.now()) {
  const target = normalizeNiche(niche);
  if (!target) return false;
  const today = new Date(nowMs).toISOString().slice(0, 10);
  return readGoldenHunterEvents(logPath).some(e => {
    if (e.action !== 'founder_alert' || normalizeNiche(e.niche) !== target) return false;
    if (e.event !== 'delivered' && e.event !== 'relay_acknowledged_unconfirmed') return false;
    return String(e.timestamp || '').slice(0, 10) === today;
  });
}

// A stable identity for "this opportunity": prefer an explicit id when the
// scorer/candidate provides one, otherwise the normalized niche (the same
// key the alert text and the dedup history already use).
function goldenAlertKey(niche, opportunityScore) {
  const s = opportunityScore || {};
  const explicit = [s.opportunity_id, s.opportunityId, s.id, s.candidate_id]
    .find(v => v !== undefined && v !== null && String(v).trim());
  if (explicit !== undefined) return `id:${String(explicit).trim()}`;
  const n = normalizeNiche(niche);
  return n ? `niche:${n}` : '';
}

function readGoldenAlertsSent(sentPath = GOLDEN_ALERTS_SENT_FILE) {
  try {
    const raw = JSON.parse(fs.readFileSync(sentPath, 'utf8'));
    if (raw && typeof raw === 'object' && raw.sent && typeof raw.sent === 'object') return raw;
  } catch (_) { /* missing or malformed -> empty ledger, never throw */ }
  return { sent: {} };
}

function goldenAlertAlreadySent(niche, opportunityScore, sentPath = GOLDEN_ALERTS_SENT_FILE) {
  const key = goldenAlertKey(niche, opportunityScore);
  if (!key) return false;
  return Boolean(readGoldenAlertsSent(sentPath).sent[key]);
}

// Recorded only after a real delivery (delivered === true, or an
// n8n-relay acknowledgement reported as 'unconfirmed'). A failed send must
// not poison the ledger, or a transient outage would silence a real alert.
function recordGoldenAlertSent(niche, opportunityScore, sentPath = GOLDEN_ALERTS_SENT_FILE, nowMs = Date.now()) {
  const key = goldenAlertKey(niche, opportunityScore);
  if (!key) return null;
  const data = readGoldenAlertsSent(sentPath);
  const now = new Date(nowMs).toISOString();
  const prev = data.sent[key] || { first_sent_at: now, count: 0 };
  data.sent[key] = {
    niche: String(niche || '').trim(),
    first_sent_at: prev.first_sent_at || now,
    last_sent_at: now,
    count: (prev.count || 0) + 1,
  };
  data.updated_at = now;
  try {
    fs.mkdirSync(path.dirname(sentPath), { recursive: true });
    const tmp = `${sentPath}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2));
    fs.renameSync(tmp, sentPath);
  } catch (err) {
    console.error('[factory_loop] failed to record sent golden alert:', err.message);
    return null;
  }
  return data.sent[key];
}

// Kill switch checked at the alert call site, independent of the scheduler.
// `GF_GOLDEN_ALERTS_ENABLED=false` or the presence of
// data/golden_alerts.disabled stops alerts without stopping the loop or
// deleting anything.
function goldenAlertsEnabled(env = process.env, disabledPath = GOLDEN_ALERTS_DISABLED_FILE) {
  if (String(env.GF_GOLDEN_ALERTS_ENABLED || '').trim().toLowerCase() === 'false') return false;
  try { if (fs.existsSync(disabledPath)) return false; } catch (_) { /* no file -> enabled */ }
  return true;
}

function shouldNotifyGoldenHunter(niche, opportunityScore, logPath = GOLDEN_HUNTER_EVENTS_FILE, nowMs = Date.now(),
  sentPath = GOLDEN_ALERTS_SENT_FILE, env = process.env, disabledPath = GOLDEN_ALERTS_DISABLED_FILE) {
  return Boolean(goldenAlertsEnabled(env, disabledPath)
    && opportunityScore && opportunityScore.ok && opportunityScore.accepted
    && Number.isFinite(opportunityScore.score)
    && !goldenAlertAlreadySent(niche, opportunityScore, sentPath));
}

// Only a real (dry_run:false) prior attempt blocks retrying the same niche
// — a dry-run "would have produced X" entry is informational only and must
// never permanently block the real attempt once FACTORY_AUTO_PRODUCE is
// eventually enabled.
function goldenNicheAlreadyAttempted(niche, logPath = GOLDEN_HUNTER_EVENTS_FILE) {
  const target = normalizeNiche(niche);
  if (!target) return false;
  return readGoldenHunterEvents(logPath).some(
    e => e.action === 'attempted' && e.dry_run === false && normalizeNiche(e.niche) === target
  );
}

function readGoldenOpportunities(jsonPath = GOLDEN_JSON_FILE) {
  if (!fs.existsSync(jsonPath)) return null;
  try {
    return JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
  } catch (_) {
    return null;
  }
}

// Highest profit_score among non-SKIP verdicts only — a niche profit_oracle
// itself flagged SKIP (<60) is never auto-produced, matching the same
// quality bar a human reviewing GOLDEN_OPPORTUNITIES.md would apply.
function pickTopGoldenOpportunity(data) {
  const results = Array.isArray(data && data.results) ? data.results : [];
  const eligible = results.filter(r => r && r.verdict && r.verdict !== 'SKIP' && typeof r.profit_score === 'number');
  if (!eligible.length) return null;

  // ADR-070: ladder-accepted opportunities (profit_oracle.
  // ladder_opportunity_score(), the Strategic Production Priority Ladder
  // gate, ADR-066) always outrank plain profit_score-ranked ones — the
  // whole point of the ladder pivot is that a lower-profit_score AI SaaS/
  // B2B opportunity should still win over a higher-profit_score KDP one
  // (real, confirmed case: an AI SaaS niche scored profit_score 69 under
  // the old scorer, an old KDP printable scored 71 — without this, the
  // KDP one would still win). Entries without ladder info (every pre-
  // ladder golden_opportunities.json, and every existing test's synthetic
  // fixture) fall through to the exact prior behavior, unchanged.
  const ladderAccepted = eligible.filter(r => r.ladder_accepted === true);
  if (ladderAccepted.length) {
    return ladderAccepted.reduce((best, r) => (r.ladder_score > best.ladder_score ? r : best));
  }
  return eligible.reduce((best, r) => (r.profit_score > best.profit_score ? r : best));
}

const MIN_BUTTER_PRICE = 30; // CONSTITUTION.md §16 — last-resort fallback only, mirrors profit_oracle.py's own MIN_BUTTER_PRICE

// ADR-010: calls the REAL, existing profit_oracle.butter_price(niche) —
// the single constitutional source of truth for CONSTITUTION.md §16's $30
// floor — via a purely additive `--butter-price` CLI flag on
// profit_oracle.py. golden_opportunities.json's recommended_price
// (score_opportunity()'s _score_margin() keyword-tier estimate) is NOT
// butter-compliant and can land below $30 (observed for real: $19 for
// "مخطط شهري قابل للطباعة العودة للمدارس", 2026-07-11) — so it is never
// used directly as a production price.
function getButterPrice(niche, { timeoutMs = 15000, scriptPath = path.join(FACTORY_DIR, 'profit_oracle.py'), pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [scriptPath, '--butter-price'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, error: `تعذّر تشغيل profit_oracle.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, error: 'انتهت مهلة profit_oracle.py --butter-price (15 ثانية)' });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, error: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (result.success && Number.isFinite(result.butter_price)) {
          finish({ ok: true, price: result.butter_price });
        } else {
          finish({ ok: false, error: result.error || `ناتج غير متوقع: ${output}${errOut}` });
        }
      } catch (e) {
        finish({ ok: false, error: `Parse error: ${output}${errOut}` });
      }
    });

    try {
      python.stdin.write(JSON.stringify({ niche }));
      python.stdin.end();
    } catch (err) {
      finish({ ok: false, error: err.message });
    }
  });
}

// ADR-026 (ELITE_ASSET_DOCTRINE.md §4): same spawn pattern as
// getButterPrice() above, calling profit_oracle.py's new
// --opportunity-score flag. Golden Hunter's market_hunter.py searches for
// KDP-book-shaped signals only (ELITE_ASSET_DOCTRINE.md §5's honest
// finding — not redirected to Tier 1/2 yet), so every opportunity from
// this bridge is scored as "tier4" here, never guessed at a higher tier.
function getOpportunityScore(niche, { timeoutMs = 15000, scriptPath = path.join(FACTORY_DIR, 'profit_oracle.py'), pythonPath, tier = 'tier4' } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [scriptPath, '--opportunity-score'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, error: `تعذّر تشغيل profit_oracle.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, error: 'انتهت مهلة profit_oracle.py --opportunity-score (15 ثانية)' });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, error: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (result.success && Number.isFinite(result.opportunity_score)) {
          finish({ ok: true, score: result.opportunity_score, accepted: result.accepted, reason: result.reason, components: result.components });
        } else {
          finish({ ok: false, error: result.error || `ناتج غير متوقع: ${output}${errOut}` });
        }
      } catch (e) {
        finish({ ok: false, error: `Parse error: ${output}${errOut}` });
      }
    });

    try {
      python.stdin.write(JSON.stringify({ niche, tier }));
      python.stdin.end();
    } catch (err) {
      finish({ ok: false, error: err.message });
    }
  });
}

// ADR-070 (mission follow-up, 2026-07-17): same spawn pattern as
// getOpportunityScore() above, calling profit_oracle.py's --ladder-score
// flag (profit_oracle.ladder_opportunity_score(), ADR-066) instead of
// --opportunity-score. Returns the exact same {ok, score, accepted,
// reason, components} shape so every downstream caller in huntGolden()
// (skip-detail logging, notifyGoldenHunterAccepted()) works identically
// regardless of which gate produced the result.
function getLadderOpportunityScore(niche, ladder, { timeoutMs = 15000, scriptPath = path.join(FACTORY_DIR, 'profit_oracle.py'), pythonPath, evidencePath, externalSignal, competitorDbFile } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [scriptPath, '--ladder-score'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, error: `تعذّر تشغيل profit_oracle.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, error: 'انتهت مهلة profit_oracle.py --ladder-score (15 ثانية)' });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, error: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (result.success && Number.isFinite(result.ladder_score)) {
          // ADR-073: price threaded through too — a Telegram notification's
          // "key numbers" (mission follow-up, 2026-07-18) means both the
          // score and the real ladder-band price, not score alone.
          finish({ ok: true, score: result.ladder_score, price: result.price, accepted: result.accepted, reason: result.reason, components: result.components });
        } else {
          finish({ ok: false, error: result.error || `ناتج غير متوقع: ${output}${errOut}` });
        }
      } catch (e) {
        finish({ ok: false, error: `Parse error: ${output}${errOut}` });
      }
    });

    try {
      // evidencePath (Proof of Payment doctrine, ADR-121) / externalSignal
      // (Strategic Doctrine v2, ADR-122, real customer-pain evidence a
      // caller already computed via analyze_customer_pain() elsewhere) /
      // competitorDbFile (GALAXY FORGE PRODUCT STRATEGY, ADR-126): test
      // isolation / explicit real evidence passthrough only -- a real
      // automatic-tick caller never sets any of these, so profit_oracle.py
      // falls back to its real defaults (real ledger, no pain evidence,
      // real shared competitor database) exactly as before these
      // parameters existed.
      python.stdin.write(JSON.stringify({ niche, ladder, evidence_path: evidencePath, external_signal: externalSignal, competitor_db_file: competitorDbFile }));
      python.stdin.end();
    } catch (err) {
      finish({ ok: false, error: err.message });
    }
  });
}

// Autonomous Digital Company v1 follow-up (2026-07-19): "data flows, not
// isolated modules" — executive_intelligence's real per-engine success-
// rate detection (ADR-052) now actually gates a real business decision
// (whether to dispatch a new production run this cycle) via profit_oracle.
// py's new --production-health-gate flag, instead of only ever appearing
// in a standalone daily report. Same spawn pattern as getLadderOpportunity
// Score() above; needs no stdin (checks real, factory-wide history, not a
// per-niche input). Fails OPEN on a spawn/parse error, same discipline as
// every other gate in this file — never block production because this
// NEWER check itself failed to run.
function checkProductionEngineHealth({ timeoutMs = 15000, scriptPath = path.join(FACTORY_DIR, 'profit_oracle.py'), pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [scriptPath, '--production-health-gate'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: true, reason: `تعذّر تشغيل بوابة صحة الإنتاج (فشل فتح فشل) — لا حظر: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: true, reason: 'انتهت مهلة بوابة صحة الإنتاج (15 ثانية) — لا حظر (فشل فتح)' });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: true, reason: `خطأ بوابة صحة الإنتاج — لا حظر (فشل فتح): ${err.message}` }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (result.success) {
          finish({ ok: result.ok, reason: result.reason, engine_health: result.engine_health });
        } else {
          finish({ ok: true, reason: `بوابة صحة الإنتاج أبلغت عن فشل — لا حظر (فشل فتح): ${result.error || output}${errOut}` });
        }
      } catch (e) {
        finish({ ok: true, reason: `فشل تحليل ناتج بوابة صحة الإنتاج — لا حظر (فشل فتح): ${e.message}` });
      }
    });
  });
}

// ADR-065 Step 3(a): fire-and-forget real notification the moment a real
// opportunity clears profit_oracle's acceptance gate — reuses
// lib/n8n_notify.js's generic sender (same one server.js's production
// pipeline already uses), never a second HTTP implementation. Deliberately
// never awaited by its caller (huntGolden()) and never throws: a
// notification is observability, not part of the production decision
// itself — it must never be able to delay or fail a real tick.
async function notifyGoldenHunterAccepted(niche, opportunityScore, {
  sentPath = GOLDEN_ALERTS_SENT_FILE,
  env = process.env,
  disabledPath = GOLDEN_ALERTS_DISABLED_FILE,
} = {}) {
  try {
    // A digital candidate is deliberately accepted without a numeric oracle
    // score (score: null). Sending that as "null/100" is a false alert, so the
    // notification gate is separate from the production gate.
    if (!opportunityScore || !Number.isFinite(opportunityScore.score)) {
      return { attempted: false, suppressed: true, reason: 'non_numeric_score' };
    }
    if (!goldenAlertsEnabled(env, disabledPath)) {
      return { attempted: false, suppressed: true, reason: 'alerts_disabled' };
    }
    if (goldenAlertAlreadySent(niche, opportunityScore, sentPath)) {
      return { attempted: false, suppressed: true, reason: 'already_sent' };
    }
    const payload = buildGoldenHunterNotifyPayload(niche, opportunityScore);
    // Cycle 95: direct Telegram first (real message_id), n8n only as fallback.
    const result = await founderAlert.sendFounderAlert(payload, {
      n8nOptions: {
        webhookUrl: N8N_TELEGRAM_WEBHOOK_URL,
        envVarName: 'N8N_TELEGRAM_WEBHOOK_URL',
        log: (entry) => appendGoldenHunterEvent({ action: 'n8n_notify', niche, ...entry }),
      },
      log: (entry) => appendGoldenHunterEvent({ action: 'founder_alert', niche, ...entry }),
    });
    // Only a real delivery earns a ledger entry: a failed send must be
    // retryable on the next tick, not silently marked as sent.
    if (result && (result.delivered === true || result.delivered === 'unconfirmed')) {
      recordGoldenAlertSent(niche, opportunityScore, sentPath);
    }
    return result;
  } catch (err) {
    return { attempted: false, error: err.message };
  }
}

// Unified Recovery System §4 (2026-07-18): the same fire-and-forget,
// never-throws pattern as notifyGoldenHunterAccepted() above, reused for
// the factory's own stopped/recovered events rather than a second
// notify implementation.
async function notifyFactoryRecoveryEvent(payload) {
  try {
    // Cycle 95: direct Telegram first (real message_id), n8n only as fallback.
    const result = await founderAlert.sendFounderAlert(payload, {
      n8nOptions: {
        webhookUrl: N8N_TELEGRAM_WEBHOOK_URL,
        envVarName: 'N8N_TELEGRAM_WEBHOOK_URL',
        log: (entry) => appendLoopLog({ diagnosis: { status: 'recovery_notify' }, actions: [{ step: 'recovery_notify', ...entry }] }),
      },
      log: (entry) => appendLoopLog({ diagnosis: { status: 'founder_alert' }, actions: [{ step: 'founder_alert', event: payload && payload.event, ...entry }] }),
    });
    // 2026-12-09: a send both paths rejected is kept, not dropped. On 06:45:56 the
    // recovery alert failed eleven seconds after respawn (network still leaving
    // standby) and was lost — nothing held it, so the founder was never told the
    // factory had been down. pendingFounderAlerts retries it from the next tick.
    if (result && result.delivered === false) {
      try {
        const q = pendingFounderAlerts.enqueue(payload);
        if (q.queued) {
          appendLoopLog({
            diagnosis: { status: 'founder_alert' },
            actions: [{ step: 'founder_alert', event: 'queued_for_retry', alert_id: q.id, detail: 'both paths failed; will retry on later ticks' }],
          });
        }
      } catch { /* queueing must never break the alert path itself */ }
    }
    return result;
  } catch (err) {
    return { attempted: false, error: err.message };
  }
}

// Builds a /generate-book-compatible brief straight from a scored
// opportunity — bypasses Scout's free-association Groq prompt entirely,
// since the niche is already real, tested data from profit_oracle.py, not
// something to re-invent. The price is NOT taken from opportunity.
// recommended_price directly (see getButterPrice() above) — it always goes
// through butter_price(), with a fail-safe floor-clamp if that call itself
// fails for any reason (never silently use an unchecked, possibly
// sub-floor, raw price).
async function briefFromGoldenOpportunity(opportunity, butterOpts = {}) {
  // ADR-071 (mission follow-up, 2026-07-18): a ladder-tagged opportunity
  // (Strategic Production Priority Ladder, MASTER_CHARTER.md §2) already
  // carries its own real, ladder-band price — ladder_price, computed by
  // profit_oracle.ladder_opportunity_score() via butter_price()'s elite/
  // premium bands (ADR-066). Using getButterPrice()'s default "book" band
  // below would silently reprice a $388 AI SaaS opportunity down into
  // KDP's $30-100 book band. Routes to book_generator.
  // generate_product_package() (product_type: "techdoc") via server.js's
  // /generate-book instead of the AI-generated-book path — early return,
  // the rest of this function (getButterPrice()-based book pricing) is
  // completely unchanged for every non-ladder opportunity.
  if (opportunity.ladder && Number.isFinite(opportunity.ladder_price)) {
    return {
      title: opportunity.niche,
      topic: opportunity.niche,
      audience: 'القارئ العام',
      price: opportunity.ladder_price,
      product_type: 'techdoc',
      _raw_recommended_price: opportunity.ladder_price,
      _price_source: 'ladder_price',
      _butter_price_error: null,
    };
  }

  const rawMatch = /([0-9]+(\.[0-9]+)?)/.exec(opportunity.recommended_price || '');
  const rawPrice = rawMatch ? parseFloat(rawMatch[1]) : null;

  const butter = await getButterPrice(opportunity.niche, butterOpts);
  let price, priceSource;
  if (butter.ok) {
    price = butter.price;
    priceSource = 'butter_price';
  } else {
    price = Math.max(rawPrice !== null ? rawPrice : MIN_BUTTER_PRICE, MIN_BUTTER_PRICE);
    priceSource = 'fallback_floor_clamped';
  }

  return {
    title: opportunity.niche,
    topic: opportunity.niche,
    audience: 'القارئ العام',
    price,
    chapters: 8,
    _raw_recommended_price: rawPrice,
    _price_source: priceSource,
    _butter_price_error: butter.ok ? null : butter.error,
  };
}

// Pure decision logic (data + "now" in, a verdict out) — separated from
// huntGolden() specifically so it's unit-testable with fabricated data,
// without ever reading/writing the real golden_opportunities.json.
function evaluateGoldenOpportunities(data, nowMs = Date.now()) {
  if (!data) {
    return { ok: false, reason: 'missing_or_unreadable', detail: 'golden_opportunities.json غير موجود أو غير قابل للقراءة — تخطٍّ بلا فشل' };
  }

  const generatedAtMs = Date.parse(data.generated_at);
  if (!Number.isFinite(generatedAtMs)) {
    return { ok: false, reason: 'invalid_timestamp', detail: 'generated_at غير صالح في golden_opportunities.json' };
  }

  const ageMs = nowMs - generatedAtMs;
  if (ageMs > GOLDEN_FRESHNESS_MS) {
    const ageHours = Math.round(ageMs / (60 * 60 * 1000));
    return { ok: false, reason: 'stale', age_hours: ageHours, detail: `golden_opportunities.json قديم (${ageHours} ساعة، الحد 24) — تخطٍّ بلا فشل` };
  }

  const top = pickTopGoldenOpportunity(data);
  if (!top) {
    return { ok: false, reason: 'no_eligible_opportunity', detail: 'لا فرصة بحكم GOOD/GOLDEN في golden_opportunities.json حالياً' };
  }

  return { ok: true, top };
}

const GOLDEN_MAX_EVALUATIONS = Number(process.env.GF_GOLDEN_MAX_EVALUATIONS || 5);
const GOLDEN_REJECTION_COOLDOWN_DAYS = Number(process.env.GF_GOLDEN_COOLDOWN_DAYS || 7);

// Founder order 2026-11-06 ("bypass the thresholds in the factory"): the tier-4 Opportunity Score floor (81.2) is a book-era bar and
// left the hunter with no candidate at all (best of 5 evaluated: 55.2). GF_GOLDEN_SCORE_FLOOR lowers THIS floor only; quality gates, the
// write gate, publication clearance and the truth rules are untouched, and FACTORY_AUTO_PRODUCE still decides whether anything is produced
// (off: a passing niche is only recorded as a dry-run). Unset or invalid = no override (the original floor applies).
function goldenScoreFloorOverride(env = process.env) {
  const v = Number(env.GF_GOLDEN_SCORE_FLOOR);
  return env.GF_GOLDEN_SCORE_FLOOR !== undefined && env.GF_GOLDEN_SCORE_FLOOR !== '' && Number.isFinite(v) && v >= 0 && v <= 100 ? v : null;
}

function applyGoldenScoreFloor(sc, floor) {
  if (!sc || !sc.ok || sc.accepted || floor === null || floor === undefined || !(sc.score >= floor)) return sc;
  return { ...sc, accepted: true, overridden: true, reason: `${sc.reason} | مقبول بتجاوز العتبة: GF_GOLDEN_SCORE_FLOOR=${floor} (العتبة الأصلية لم تُجتز)` };
}

// Daily cap on what the hunter actually starts to produce (real, non-dry-run attempts today, UTC). Lowering the score floor must not turn
// into unbounded production: the default is 3 a day (GF_GOLDEN_DAILY_CAP; 0 = produce nothing, unset/invalid = 3).
function goldenDailyCap(env = process.env) {
  const v = Number(env.GF_GOLDEN_DAILY_CAP);
  return env.GF_GOLDEN_DAILY_CAP !== undefined && env.GF_GOLDEN_DAILY_CAP !== '' && Number.isInteger(v) && v >= 0 ? v : 3;
}

function goldenProductionsToday(events, nowMs = Date.now()) {
  // successful (or not-yet-known) real attempts only: a chain run that QA stopped, or a failed generation, produced nothing
  const day = new Date(nowMs).toISOString().slice(0, 10);
  return (events || []).filter((e) => e && e.action === 'attempted' && e.dry_run === false && e.ok !== false && String(e.timestamp || '').slice(0, 10) === day).length;
}

// Every real attempt costs model calls (the agent chain makes about six), successful or not: a second, higher cap bounds the cost.
function goldenDailyAttemptCap(env = process.env) {
  const v = Number(env.GF_GOLDEN_DAILY_ATTEMPTS);
  return env.GF_GOLDEN_DAILY_ATTEMPTS !== undefined && env.GF_GOLDEN_DAILY_ATTEMPTS !== '' && Number.isInteger(v) && v >= 0 ? v : 12;
}

function goldenAttemptsToday(events, nowMs = Date.now()) {
  const day = new Date(nowMs).toISOString().slice(0, 10);
  return (events || []).filter((e) => e && e.action === 'attempted' && e.dry_run === false && String(e.timestamp || '').slice(0, 10) === day).length;
}

// 2026-11-06 (founder: move the hunter from books to the other digital products): candidates produced by golden_hunter/digital_discovery.py
// (real signals translated into concrete digital products, checked against the live catalog and tagged strong/weak by a deterministic
// buyer-relevance rule) are added to the pool and ranked FIRST among non-ladder niches. Only `strong` candidates reach the hunter.
const DIGITAL_CANDIDATES_FILE = path.join(FACTORY_DIR, 'data', 'digital_candidates.json');
function readDigitalCandidates(file = DIGITAL_CANDIDATES_FILE) {
  try {
    const arr = JSON.parse(fs.readFileSync(file, 'utf8'));
    return (Array.isArray(arr) ? arr : []).filter((c) => c && c.niche && c.quality === 'strong' && (c.status || 'candidate') === 'candidate');
  } catch (_) { return []; }
}
function withDigitalCandidates(data, file = DIGITAL_CANDIDATES_FILE) {
  const base = Array.isArray(data && data.results) ? data.results : [];
  const extra = readDigitalCandidates(file).map((c) => ({
    niche: c.niche, verdict: 'GOOD', profit_score: 60, digital: true, product_type: c.product_type, topic: c.topic, audience: c.audience,
    price: c.price, source: c.source,
  }));
  return { ...(data || {}), results: [...base, ...extra] };
}
function digitalChainInput(cand) {
  return `${cand.niche} — ${cand.topic || ''} (type: ${cand.product_type}, buyer: ${cand.audience || 'small business'}, suggested price $${cand.price})`;
}

// A forum or news headline is not a product niche ("Can I stop Google search results from showing my site...?"): it wastes a scoring call.
function looksLikeHeadline(niche) {
  const n = String(niche || '').trim();
  return n.includes('?') || n.includes('؟') || n.length > 80 || /^(how|why|what|when|should|can i|do you|am i|is it|apply|breaking|building|alternatives to)\b/i.test(n);
}

// Mild preference (a tie-breaker, never a threshold change) for niches that fit the current business: spreadsheet tools for money decisions.
const GOLDEN_FIT_RE = /(calculator|spreadsheet|workbook|excel|break-?even|cash ?flow|budget|invoice|pricing|payroll|tax|compliance|forecast|tracker|حاسبة|جدول|ميزانية|تدفق نقدي|ضريبة|امتثال)/i;
const goldenFitBonus = (niche) => (GOLDEN_FIT_RE.test(String(niche || '')) ? 5 : 0);

// Candidates for one hunter pass: eligible (not SKIP, numeric profit_score), ONE entry per niche (the best), ladder-accepted first
// (by ladder_score) then by profit_score, ties by niche so the order is deterministic. `exclude` is a Set of niches to leave out.
function rankGoldenOpportunities(data, { exclude = new Set() } = {}) {
  const results = Array.isArray(data && data.results) ? data.results : [];
  const best = new Map();
  for (const r of results) {
    if (!r || !r.niche || !r.verdict || r.verdict === 'SKIP' || typeof r.profit_score !== 'number') continue;
    if (looksLikeHeadline(r.niche)) continue;
    if (exclude.has(r.niche)) continue;
    const cur = best.get(r.niche);
    const key = (x) => (x.ladder_accepted === true ? 1000 + (x.ladder_score || 0) : 0) + (x.digital ? 500 : 0) + (x.profit_score + goldenFitBonus(x.niche)) / 1000;
    if (!cur || key(r) > key(cur)) best.set(r.niche, r);
  }
  const rank = (x) => ((x.ladder_accepted === true ? 1000 + (x.ladder_score || 0) : 0) + (x.digital ? 500 : 0)) * 1000 + x.profit_score + goldenFitBonus(x.niche);
  return [...best.values()].sort((a, b) => (rank(b) - rank(a)) || String(a.niche).localeCompare(String(b.niche)));
}

// Niches the hunter itself rejected (below the score floor, circuit breaker, already attempted) in the last N days.
function recentlyRejectedGoldenNiches(logPath = GOLDEN_HUNTER_EVENTS_FILE, days = GOLDEN_REJECTION_COOLDOWN_DAYS, nowMs = Date.now()) {
  const out = new Set();
  let events = [];
  try { events = readGoldenHunterEvents(logPath); } catch (_) { return out; }
  const since = nowMs - days * 24 * 60 * 60 * 1000;
  for (const e of events) {
    if (!e || e.action !== 'skipped' || !e.niche || e.niche === '*pool*') continue;
    if (!['opportunity_score_below_floor', 'circuit_breaker', 'already_attempted', 'variant_of_attempted'].includes(e.reason)) continue;
    const t = Date.parse(e.timestamp);
    if (Number.isFinite(t) && t >= since) out.add(e.niche);
  }
  return out;
}

// 2026-11-06 (founder: modify the mechanisms): for a NON-ladder niche the hunter used to call the legacy book generator, so a niche that
// passed the lowered floor became a book PDF while the company sells spreadsheet tools. The default route is now the same agent chain the
// daily product chain uses (Scout v2 -> QA -> finance -> design -> builder -> publisher), one idempotent task per niche, ending in a
// founder-review package (nothing is built for sale or published; the chain may also decline a niche that has no money decision behind it).
// GF_GOLDEN_ROUTE=legacy restores the book generator.
// A niche that overlaps a LIVE product title is skipped before the (paid) agent chain runs: the first live golden-route run proposed a
// "Freelance Project Profitability & Hourly Rate Calculator" while a "Freelance Project Profitability Tracker" is already on sale.
const DUP_STOP = new Set(['calculator', 'tracker', 'planner', 'model', 'template', 'workbook', 'excel', 'small', 'business', 'tool', 'with', 'your', 'for', 'and', 'the']);
function titleTokens(text) {
  return new Set(String(text || '').toLowerCase().match(/[a-z]{4,}|[؀-ۿ]{3,}/g) || []);
}
function findLiveDuplicate(text, titles, threshold = 0.5) {
  const a = [...titleTokens(text)].filter((w) => !DUP_STOP.has(w));
  if (a.length < 2) return null;
  let best = null;
  for (const t of titles || []) {
    const b = new Set([...titleTokens(t)].filter((w) => !DUP_STOP.has(w)));
    const shared = a.filter((w) => b.has(w)).length;
    const score = shared / a.length;  // how much of the NEW idea is already covered by that live title
    if (shared >= 2 && score >= threshold && (!best || score > best.score)) best = { title: t, score: Math.round(score * 100) / 100 };
  }
  return best;
}
function liveCatalogTitles(file = path.join(FACTORY_DIR, 'customer_site', 'catalog.json')) {
  try {
    const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
    return ((doc.data || doc).products || []).map((p) => p.title).filter(Boolean);
  } catch (_) { return []; }
}

// "قوالب SVG قابلة للقص للأطفال" and "... للرجال" are one niche with two endings; both were produced on 2026-11-06 and used two of the three daily
// package slots. A niche whose keywords are mostly the same as a niche already attempted in the last N days is a variant and is skipped.
function findVariantOfAttempted(niche, events, days = 30, nowMs = Date.now(), threshold = 0.6) {
  const a = titleTokens(niche);
  if (a.size < 3) return null;
  const since = nowMs - days * 24 * 60 * 60 * 1000;
  for (const e of events || []) {
    if (!e || e.action !== 'attempted' || e.dry_run !== false || !e.niche || e.niche === niche) continue;
    const t = Date.parse(e.timestamp);
    if (Number.isFinite(t) && t < since) continue;
    const b = titleTokens(e.niche);
    const shared = [...a].filter((w) => b.has(w)).length;
    const jac = shared / (a.size + b.size - shared);
    if (shared >= 3 && jac >= threshold) return e.niche;
  }
  return null;
}

// Groq limits each MODEL separately (gpt-oss-20b: 200,000 tokens per day, shared by the daily chain, Scout and everything else; measured
// 2026-11-06 at 199,490 used). The hunter's chains run on their own model so they cannot starve the daily essentials, and an exhausted
// budget is a "skipped" tick, not thirteen failures a day.
function goldenHunterModel(env = process.env) {
  return String(env.GF_HUNTER_MODEL || 'openai/gpt-oss-120b').trim() || 'openai/gpt-oss-120b';
}
function isModelBudgetError(text) {
  return /rate limit reached|tokens per (day|minute)|\b429\b|rate_limit_exceeded/i.test(String(text || ''));
}

function goldenRoute(env = process.env) {
  return String(env.GF_GOLDEN_ROUTE || 'chain').toLowerCase() === 'legacy' ? 'legacy' : 'chain';
}

async function runGoldenNicheThroughChain(niche, { client, input } = {}) {
  const { runDailyProductChain } = require('./lib/daily_product_chain');
  const day = new Date().toISOString().slice(0, 10);
  const taskId = `golden_${require('crypto').createHash('sha1').update(String(niche)).digest('hex').slice(0, 8)}_${day.replace(/-/g, '')}`;
  const key = process.env.GROQ_KEY || process.env.GROQ_API_KEY;
  if (!client && key && !agentChainGroq) { const Groq = require('groq-sdk'); agentChainGroq = new Groq({ apiKey: key }); }
  const dup = findLiveDuplicate(niche, liveCatalogTitles());
  if (dup) return { ok: false, rejected: true, detail: `تخطّي: النيش "${niche}" يتداخل مع منتج حي "${dup.title}" (${Math.round(dup.score * 100)}%) — لا تشغيل للسلسلة`, package_path: null, task_id: taskId };
  const { invokeAgent } = require('./lib/agent_runtime');
  const model = goldenHunterModel();
  const r = await runDailyProductChain({ client: client || agentChainGroq, day, taskId, trends: [input || niche], invoke: (o) => invokeAgent({ ...o, model }) });
  const ok = r.action === 'blocked' || r.action === 'done';
  return { ok, rejected: r.action === 'stopped', rateLimited: !ok && isModelBudgetError(r.detail), detail: r.detail, package_path: r.package_path || null, task_id: r.task_id };
}

async function huntGolden(reachable) {
  if (!reachable) {
    return { action: 'skipped', ...appendGoldenHunterEvent({ action: 'skipped', reason: 'dashboard_unreachable', detail: 'السيرفر غير متاح — تخطّي جسر Golden Hunter هذه الدورة' }) };
  }

  const data = readGoldenOpportunities();
  const evaluation = evaluateGoldenOpportunities(data);
  if (!evaluation.ok) {
    const rec = appendGoldenHunterEvent({ action: 'skipped', reason: evaluation.reason, age_hours: evaluation.age_hours, detail: evaluation.detail });
    return { action: 'skipped', detail: rec.detail };
  }
  // 2026-11-06 (hunter v2 selection): the hunter used to take the single top candidate every tick, so one rejected niche (score 52.3,
  // below the floor) was re-picked forever and nothing else was ever evaluated. Now: distinct niches, ladder-accepted first, niches
  // rejected in the last 7 days are skipped (cooldown), and up to GOLDEN_MAX_EVALUATIONS candidates are scored per tick until one passes.
  // Every gate below is the original one, applied per candidate; a scoring failure still fails OPEN as before.
  const ranked = rankGoldenOpportunities(withDigitalCandidates(data), { exclude: recentlyRejectedGoldenNiches() });
  if (!ranked.length) {
    const rec = appendGoldenHunterEvent({ action: 'skipped', reason: 'all_candidates_in_cooldown', niche: '*pool*',
      detail: `كل مرشحي الصياد رُفضوا خلال آخر ${GOLDEN_REJECTION_COOLDOWN_DAYS} أيام (فترة التبريد) — لا مرشح جديد للتقييم حتى تنتهي الفترة أو يتجدد الحوض` });
    return { action: 'skipped', detail: rec.detail };
  }
  let top = null;
  let opportunityScore = null;
  const evaluated = [];
  for (const cand of ranked.slice(0, GOLDEN_MAX_EVALUATIONS)) {
    if (goldenNicheAlreadyAttempted(cand.niche)) {
      appendGoldenHunterEvent({ action: 'skipped', reason: 'already_attempted', niche: cand.niche, detail: `النيتش "${cand.niche}" جُرِّب فعلياً سابقاً` });
      continue;
    }
    if (isNicheRejected(cand.niche)) {
      appendGoldenHunterEvent({ action: 'skipped', reason: 'circuit_breaker', niche: cand.niche, detail: `تخطّي نيتش مرفوض سابقاً (${cand.niche}) — قاطع الدائرة` });
      continue;
    }
    const variantOf = findVariantOfAttempted(cand.niche, readGoldenHunterEvents());
    if (variantOf) {
      appendGoldenHunterEvent({ action: 'skipped', reason: 'variant_of_attempted', niche: cand.niche, detail: `"${cand.niche}" نسخة من نيش جُرِّب سابقاً ("${variantOf}")` });
      continue;
    }
    // ADR-026 Opportunity Score gate (ADR-070: ladder-aware score for ladder-tagged candidates), unchanged, per candidate.
    // Digital candidates already passed the buyer-relevance tag and the live-duplicate check; the oracle's keyword score clusters at 46-50 for
    // every one of them (measured 2026-11-06) and cannot tell them apart, so it is not a gate for this source: the agent chain's QA is.
    const sc = cand.digital ? { ok: true, accepted: true, overridden: true, score: null, reason: 'مرشح رقمي: درجة المُقيِّم الكلماتية لا تُطبَّق (انظر T96)' } : applyGoldenScoreFloor(cand.ladder
      ? await getLadderOpportunityScore(cand.niche, cand.ladder)
      : await getOpportunityScore(cand.niche, { tier: 'tier4' }), goldenScoreFloorOverride());
    if (sc.ok && !sc.accepted) {
      appendGoldenHunterEvent({
        action: 'skipped', reason: 'opportunity_score_below_floor', niche: cand.niche,
        opportunity_score: sc.score, detail: `تخطّي "${cand.niche}" — Opportunity Score ${sc.score}/100 (${sc.reason})`,
      });
      evaluated.push({ niche: cand.niche, score: sc.score });
      continue;
    }
    top = cand;
    opportunityScore = sc;
    break;
  }
  if (!top) {
    const best = evaluated.reduce((m, e) => (m && m.score >= e.score ? m : e), null);
    return { action: 'skipped', detail: `قُيِّم ${evaluated.length} مرشحاً هذه الدورة ولم يجتز أحد عتبة Opportunity Score`
      + (best ? ` — الأفضل "${best.niche}" (${best.score}/100)` : '') + `; المتبقي في الحوض: ${Math.max(0, ranked.length - evaluated.length)}` };
  }

  if (shouldNotifyGoldenHunter(top.niche, opportunityScore)) {
    notifyGoldenHunterAccepted(top.niche, opportunityScore).catch(() => {});
  }

  if (autoProduceEnabled()) {
    const evs = readGoldenHunterEvents();
    const capHit = goldenProductionsToday(evs) >= goldenDailyCap() ? { reason: 'daily_production_cap', n: goldenDailyCap(), what: 'الإنتاج الناجح' }
      : (goldenAttemptsToday(evs) >= goldenDailyAttemptCap() ? { reason: 'daily_attempt_cap', n: goldenDailyAttemptCap(), what: 'المحاولات' } : null);
    if (capHit) {
      const rec = appendGoldenHunterEvent({ action: 'skipped', reason: capHit.reason, niche: '*pool*',
        detail: `سقف ${capHit.what} اليومي للصياد (${capHit.n}) بُلغ — "${top.niche}" يمرّ لاحقاً` });
      return { action: 'skipped', detail: rec.detail };
    }
  }

  const brief = await briefFromGoldenOpportunity(top);

  if (!autoProduceEnabled()) {
    // dry_run: record exactly what WOULD have been produced — zero Groq
    // calls, zero side effects beyond this one log line.
    const rec = appendGoldenHunterEvent({
      action: 'attempted', dry_run: true, niche: top.niche, profit_score: top.profit_score,
      verdict: top.verdict, brief,
      detail: `[dry-run] كان سيُنتَج: "${top.niche}" (score ${top.profit_score}, ${top.verdict}) — FACTORY_AUTO_PRODUCE غير مفعَّل`,
    });
    return { action: 'skipped', detail: rec.detail };
  }

  // Strategic Phase (2026-07-19): a ladder-tagged opportunity routes
  // through the modern pipeline (Product Definition Registry +
  // Commercial Execution Layer) instead of the legacy book_generator.py-
  // only path — market_hunter.py's own daily run already recorded a real
  // ACCEPTED decision for this exact niche (decision_path=
  // "ladder_fast_gate"); runLadderOpportunityPipeline() reuses it
  // (existing_decision=) rather than re-evaluating, so this can never
  // record a second decision/production_id for the same real opportunity.
  // A non-ladder opportunity (every pre-ladder golden candidate) keeps
  // using triggerGenerateBook(), byte-for-byte unchanged.
  if (top.ladder) {
    // Autonomous Digital Company v1 follow-up (2026-07-19): real production-
    // engine health gate — see checkProductionEngineHealth()'s own comment.
    const healthGate = await checkProductionEngineHealth();
    if (!healthGate.ok) {
      const rec = appendGoldenHunterEvent({
        action: 'skipped', reason: 'production_engine_unhealthy', niche: top.niche,
        detail: `تخطّي الإنتاج — ${healthGate.reason}`,
      });
      return { action: 'skipped', detail: rec.detail };
    }

    const result = await runLadderOpportunityPipeline(top.niche, top.ladder);
    const rec = appendGoldenHunterEvent({
      action: 'attempted', dry_run: false, niche: top.niche, profit_score: top.profit_score,
      verdict: top.verdict, brief, ladder: top.ladder, pipeline: 'orchestrator',
      ok: result.ok, detail: result.detail, production_id: result.production_id,
    });
    return {
      action: result.ok ? 'produced' : 'failed',
      detail: `[Golden Hunter → المحرك الحديث] ${rec.detail}`,
    };
  }

  if (top.digital || goldenRoute() === 'chain') {
    const viaChain = await runGoldenNicheThroughChain(top.niche, top.digital ? { input: digitalChainInput(top) } : {});
    if (viaChain.rateLimited) {
      const recBudget = appendGoldenHunterEvent({ action: 'skipped', reason: 'model_budget_exhausted', niche: '*pool*',
        detail: `ميزانية النموذج (${goldenHunterModel()}) نفدت أو حدّ المعدل — "${top.niche}" يؤجَّل ولا يُحسب محاولة` });
      return { action: 'skipped', detail: recBudget.detail };
    }
    const recChain = appendGoldenHunterEvent({
      action: 'attempted', dry_run: false, niche: top.niche, profit_score: top.profit_score, verdict: top.verdict, brief,
      pipeline: 'agent_chain', ok: viaChain.ok, rejected: viaChain.rejected, detail: viaChain.detail, package_path: viaChain.package_path, task_id: viaChain.task_id,
    });
    return {
      action: viaChain.ok ? 'produced' : (viaChain.rejected ? 'rejected' : 'failed'),
      detail: `[Golden Hunter → سلسلة الوكلاء] ${recChain.detail}`,
    };
  }

  const result = await triggerGenerateBook(brief);
  const rec = appendGoldenHunterEvent({
    action: 'attempted', dry_run: false, niche: top.niche, profit_score: top.profit_score,
    verdict: top.verdict, brief,
    ok: result.ok, rejected: !!result.rejected, detail: result.detail,
    distribution: result.distribution
      ? { ok: result.distribution.ok, dry_run: result.distribution.dry_run, detail: result.distribution.detail }
      : null,
  });
  return {
    action: result.ok ? 'produced' : (result.rejected ? 'rejected' : 'failed'),
    detail: `[Golden Hunter → إنتاج] ${rec.detail}`,
    distribution: result.distribution,
  };
}

// ── MINIMAL ATTENTION ALERTING ──
// AUTOMATION_GAPS_REPORT.md §3 flagged zero notification channel (inspectors.py
// itself: "no live notification channel wired"). NEEDS_ATTENTION.md is the
// simplest possible fix: no email/Slack, just a file at the repo root that
// this same function creates AND removes — its entire lifecycle is
// self-owned, the same pattern as .factory_loop.lock. It exists only while a
// real problem condition holds; a human doesn't have to remember to check
// logs every day during the FACTORY_AUTO_PRODUCE dry-run review window
// (AUTO_PRODUCE_ACTIVATION_CHECKLIST.md) — but is still expected to
// investigate via data/golden_hunter_events.jsonl / factory_loop.log, this
// file only says "look", never why in full detail.
//
// Three trigger conditions, all confirmed with real data before wiring in:
//   1. This tick's actions include action:"failed" for golden_hunter_bridge
//      or distribute — an immediate, single-tick signal.
//   2. The last ATTENTION_STREAK_THRESHOLD raw events in
//      golden_hunter_events.jsonl are ALL skipped for reason
//      stale/missing_or_unreadable — Golden Hunter itself looks stuck.
//   3. The last ATTENTION_STREAK_THRESHOLD "attempted" events all used
//      _price_source "fallback_floor_clamped" — profit_oracle.py
//      --butter-price (ADR-010) is failing repeatedly, not just once.
//   4. The same top niche (STRUCTURAL_DIAGNOSIS.md disease #1): each
//      dry-run "attempted" entry is individually honest, but
//      golden_opportunities.json's top pick can go unchanged for days while
//      huntGolden() keeps logging a "fresh" attempt every tick — which
//      *reads* like ongoing search activity when it is really the same
//      static candidate being re-scored. See checkGoldenStagnation() below.
const GOLDEN_STAGNATION_MS = 24 * 60 * 60 * 1000; // same top niche re-attempted, unchanged, for this long

// Walks the "attempted" events backwards from the most recent one and finds
// how long the exact same (niche, profit_score) pick has been repeating.
// Returns a human reason string once that streak exceeds GOLDEN_STAGNATION_MS,
// or null if the pick is new/changing/there isn't enough history yet.
function checkGoldenStagnation(logPath = GOLDEN_HUNTER_EVENTS_FILE, nowMs = Date.now()) {
  const attempted = readGoldenHunterEvents(logPath).filter(e => e.action === 'attempted' && e.niche);
  if (!attempted.length) return null;

  const last = attempted[attempted.length - 1];
  const lastNiche = normalizeNiche(last.niche);

  let streakStart = last;
  for (let i = attempted.length - 1; i >= 0; i--) {
    const e = attempted[i];
    if (normalizeNiche(e.niche) !== lastNiche || e.profit_score !== last.profit_score) break;
    streakStart = e;
  }

  const startMs = Date.parse(streakStart.timestamp);
  if (!Number.isFinite(startMs)) return null;
  const spanMs = nowMs - startMs;
  if (spanMs < GOLDEN_STAGNATION_MS) return null;

  const spanHours = Math.round(spanMs / (60 * 60 * 1000));
  // Cycle 76 correction: this message used to blame "SEED_CATEGORIES
  // الثابتة... ADR-028 لم يُبنَ بعد" — false as of this fix. A real,
  // free, keyless discovery source (golden_hunter/pioneer.py, wired into
  // market_hunter.py's hunt_market() since 2026-07-19/2026-08-14) runs
  // automatically every real day via factory_loop.js's own
  // maybeRunMarketHunter() and genuinely contributes dozens of fresh
  // real HN/GitHub candidates daily (confirmed live against
  // market_hunter_runs.log: pioneer+pioneer_all linked counts of ~30-40
  // on every real daily run in the weeks before this fix) — none of
  // them have yet cleared profit_oracle.py's real Proof-of-Payment
  // evidence gate (ADR-121), which is the real, honest reason the top
  // pick hasn't changed, not an absent discovery source.
  return (
    `النيتش "${last.niche}" (profit_score ${last.profit_score}) هو نفسه أعلى فرصة في golden_opportunities.json ` +
    `منذ ${spanHours} ساعة بلا تغيير — الجسر يعمل ويسجّل بصدق كل تِكّة، ومصدر اكتشاف حقيقي (golden_hunter/pioneer.py) ` +
    'يولِّد عشرات المرشّحين الحقيقيين الجدد يومياً فعلاً (راجع market_hunter_runs.log)، لكن لا أحد منهم اجتاز بعد ' +
    'بوابة إثبات الدفع الحقيقي (profit_oracle.py، ADR-121) — هذا هو السبب الحقيقي، لا غياب مصدر اكتشاف.'
  );
}

// ADR-044: the one real integration point between market_intelligence_engine.py
// (run manually/deliberately — network calls stay out of this live loop,
// same boundary ADR-041/042/043 already established) and the actual
// automation loop. Pure file read — no new network call, no new
// subprocess. Surfaces the CURRENT state (an actionable AI CEO decision
// still sitting unaddressed), not a one-time notification — same
// semantics as every other NEEDS_ATTENTION.md reason: it stays flagged
// as long as it's still true, clears when it's not.
const MARKET_INTELLIGENCE_ANALYSES_FILE = path.join(FACTORY_DIR, 'data', 'market_intelligence_analyses.jsonl');
const AI_CEO_ACTIONABLE_DECISIONS = ['BUILD', 'PIVOT'];

function checkPendingAiCeoDecision(logPath = MARKET_INTELLIGENCE_ANALYSES_FILE) {
  if (!fs.existsSync(logPath)) return null;
  let lines;
  try {
    lines = fs.readFileSync(logPath, 'utf8').split('\n').filter(Boolean);
  } catch (_) {
    return null;
  }
  if (!lines.length) return null;

  let last;
  try {
    last = JSON.parse(lines[lines.length - 1]);
  } catch (_) {
    return null;
  }

  const decision = last && last.ai_ceo && last.ai_ceo.decision;
  if (!AI_CEO_ACTIONABLE_DECISIONS.includes(decision)) return null;

  const evidence = (last.ai_ceo.evidence || []).join('؛ ');
  return (
    `محرك الاستخبارات السوقية أصدر قراراً فعلياً غير مُعالَج بعد: "${decision}" لنيتش "${last.niche}" ` +
    `— ${evidence}. راجعه عبر: python market_intelligence_engine.py --analyze "${last.niche}"`
  );
}

// 2026-10-29: a failing health check of severity "critical" (e.g. disk at 1.4%
// free) was logged every tick but never reached NEEDS_ATTENTION.md or the
// desktop notification -- the only alert paths that work while Telegram is not
// configured. Pure, so it is unit-tested without a live /health.
function criticalHealthReasons(checks) {
  const out = [];
  for (const [name, c] of Object.entries(checks || {})) {
    if (c && c.ok === false && c.severity === 'critical') {
      out.push(`فحص صحة حرج فاشل: ${name} — ${c.detail || 'بلا تفاصيل'}`);
    }
  }
  return out;
}

// B39 (2026-10-29): the sensing_engine check carries per-workflow verdicts from
// scripts/n8n_workflow_health.py. A scheduled workflow that is STALE or FAILING
// means sales polls or sensing runs are being lost even if n8n answers; it was
// only a "degraded" line in the log for four days. UNKNOWN (no evidence yet,
// e.g. right after a restart) is not raised.
function workflowHealthReasons(checks) {
  const wf = checks && checks.sensing_engine && checks.sensing_engine.workflows;
  if (!wf || typeof wf !== 'object') return [];
  const bad = Object.entries(wf).filter(([, v]) => v === 'STALE' || v === 'FAILING');
  if (!bad.length) return [];
  return [`سير عمل n8n مجدول لا ينجح: ${bad.map(([k, v]) => `${k}=${v}`).join('، ')} — راجع python scripts/n8n_workflow_health.py`];
}

function checkNeedsAttention(tickActions, logPath = GOLDEN_HUNTER_EVENTS_FILE, healthChecks = null) {
  const reasons = criticalHealthReasons(healthChecks).concat(workflowHealthReasons(healthChecks));

  for (const a of tickActions || []) {
    if ((a.step === 'golden_hunter_bridge' || a.step === 'distribute' || a.step === 'n8n_watchdog') && a.action === 'failed') {
      reasons.push(`فشل حقيقي في خطوة "${a.step}" هذه الدورة: ${a.detail}`);
    }
  }

  const events = readGoldenHunterEvents(logPath);

  const recentRaw = events.slice(-ATTENTION_STREAK_THRESHOLD);
  if (
    recentRaw.length === ATTENTION_STREAK_THRESHOLD &&
    recentRaw.every(e => e.action === 'skipped' && (e.reason === 'stale' || e.reason === 'missing_or_unreadable'))
  ) {
    reasons.push(
      `آخر ${ATTENTION_STREAK_THRESHOLD} محاولات لجسر Golden Hunter كانت كلها "${recentRaw[recentRaw.length - 1].reason}" — ` +
      'يبدو Golden Hunter نفسه متوقفاً، أو golden_opportunities.json لا يتحدَّث.'
    );
  }

  const recentAttempted = events.filter(e => e.action === 'attempted').slice(-ATTENTION_STREAK_THRESHOLD);
  if (
    recentAttempted.length === ATTENTION_STREAK_THRESHOLD &&
    recentAttempted.every(e => e.brief && e.brief._price_source === 'fallback_floor_clamped')
  ) {
    reasons.push(
      `آخر ${ATTENTION_STREAK_THRESHOLD} محاولات تسعير استخدمت السقوط الآمن (fallback_floor_clamped) بدل ` +
      'butter_price() الحقيقية — استدعاء profit_oracle.py --butter-price يفشل بانتظام، لا مرة واحدة عابرة.'
    );
  }

  const stagnation = checkGoldenStagnation(logPath);
  if (stagnation) reasons.push(stagnation);

  const pendingAiCeo = checkPendingAiCeoDecision();
  if (pendingAiCeo) reasons.push(pendingAiCeo);

  return reasons;
}

// Prove-the-Company follow-up (Master Roadmap "Important" item M4): before
// this, NEEDS_ATTENTION.md/NEEDS_REVIEW.md were written correctly but
// nothing pushed them to a human — a real, verified gap between "the
// system correctly detects a problem" and "a human finds out" without
// remembering to check a file. Zero new dependencies, zero cloud service
// (CLAUDE.md's own architecture): a real Windows toast notification via
// PowerShell's System.Windows.Forms.NotifyIcon, already present on this
// machine. Fails completely silently on any error (missing PowerShell,
// no desktop session, non-Windows) — a notification must never be able
// to break a tick, exactly like every other best-effort side effect in
// this file. A hard 5s timeout guarantees this can never hang the loop.
// Security Mission Tracker finding 2.9 (2026-07-23), real fix: the
// previous implementation only escaped single quotes for the INNER
// PowerShell single-quoted string, then concatenated the whole script
// into an OUTER double-quoted `-Command "..."` shell argument -- a real
// double-quote character in title/message (both carry externally-
// influenced text, e.g. this same file's own Scout/Hacker-News-sourced
// niche titles) would terminate that outer double-quoted argument
// early, letting the remainder be parsed as additional PowerShell/shell
// tokens.
//
// Fixed by removing string interpolation of untrusted data from the
// script text entirely: the PowerShell script is now a fixed, static
// file written to a real temp path (never containing title/message),
// with a `param([string]$title, [string]$message)` block. Real,
// unescaped title/message are passed as separate, literal `-File`
// script arguments via execFileSync -- PowerShell's own documented
// contract for `-File` is that everything after the script path is the
// script's own literal parameters, never re-parsed as PowerShell/shell
// syntax (unlike `-Command`/`-EncodedCommand`'s trailing arguments,
// which real testing while building this fix found PowerShell.exe
// itself sometimes still misinterprets around embedded quotes). Proven
// directly: a title/message containing `"`, `` ` ``, `$(...)`, `;`, and
// `|` together reaches the script as inert literal text with zero
// execution -- see tests/test_factory_loop_notification.js.
function sendDesktopNotification(title, message) {
  // The only desktop-notification mechanism this factory actually ships is a
  // Windows toast (System.Windows.Forms.NotifyIcon driven by powershell.exe).
  // Stated explicitly rather than left to fail on a missing powershell.exe:
  // on any other platform there is no session to notify, so the honest answer
  // is "not sent", and the caller must never treat that as an error. Caught by
  // the Linux CI, where this silently returned false from the catch block and
  // the tests -- which asserted the Windows contract -- failed there.
  if (process.platform !== 'win32') return false;
  let scriptPath;
  try {
    scriptPath = path.join(os.tmpdir(), `galaxy_forge_notify_${process.pid}_${Date.now()}.ps1`);
    fs.writeFileSync(scriptPath, [
      'param([string]$title, [string]$message)',
      'Add-Type -AssemblyName System.Windows.Forms',
      '$n = New-Object System.Windows.Forms.NotifyIcon',
      '$n.Icon = [System.Drawing.SystemIcons]::Warning; $n.Visible = $true',
      '$n.ShowBalloonTip(10000, $title, $message, [System.Windows.Forms.ToolTipIcon]::Warning)',
      'Start-Sleep -Seconds 1; $n.Dispose()',
      '',
    ].join('\n'), 'utf8');
    execFileSync('powershell.exe', [
      '-NoProfile', '-NonInteractive', '-File', scriptPath, title, message,
    ], { timeout: 5000, stdio: 'ignore' });
    return true;
  } catch (_) {
    return false; // never let a notification failure affect the real tick
  } finally {
    if (scriptPath) {
      try { fs.unlinkSync(scriptPath); } catch (_) { /* best-effort cleanup only */ }
    }
  }
}

function writeNeedsAttention(reasons, filePath = NEEDS_ATTENTION_FILE) {
  const content = [
    '# ⚠️ NEEDS_ATTENTION.md — يحتاج مراجعة بشرية',
    '',
    `آخر تحديث: ${new Date().toISOString()}`,
    '',
    'هذا الملف يُكتَب ويُحذَف تلقائياً بواسطة factory_loop.js فقط — وجوده يعني أن أحد الشروط التالية تحقّق الآن:',
    '',
    ...reasons.map(r => `- ${r}`),
    '',
    'راجع `data/golden_hunter_events.jsonl` و`factory_loop.log` للتفاصيل الكاملة. سيُحذَف هذا الملف تلقائياً بمجرد أن تعود الدورات القادمة لحالتها الطبيعية — لا حاجة لحذفه يدوياً.',
    '',
  ].join('\n');
  try {
    fs.writeFileSync(filePath, content, 'utf8');
  } catch (err) {
    console.error('[factory_loop] failed to write NEEDS_ATTENTION.md:', err.message);
  }
}

function clearNeedsAttention(filePath = NEEDS_ATTENTION_FILE) {
  try {
    if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
  } catch (err) {
    console.error('[factory_loop] failed to clear NEEDS_ATTENTION.md:', err.message);
  }
}

// ── PENDING REVIEW NOTIFICATION (Human-in-the-Loop, HIGH_VALUE_EXECUTION_PLAN.md) ──
// Same self-owned create/delete lifecycle as NEEDS_ATTENTION.md above —
// NEEDS_REVIEW.md exists only while pending_review/queue/ actually has
// drafts waiting, so the president doesn't have to remember to check an
// empty folder. This step only counts files; it never reads/writes/moves
// any draft itself (that stays a manual+Claude review action, then
// scripts/process_approved_drafts.py — see pending_review/README.md).
const PENDING_REVIEW_QUEUE_DIR = path.join(FACTORY_DIR, 'pending_review', 'queue');
const NEEDS_REVIEW_FILE = path.join(FACTORY_DIR, 'NEEDS_REVIEW.md');

function countPendingReviewDrafts(queueDir = PENDING_REVIEW_QUEUE_DIR) {
  if (!fs.existsSync(queueDir)) return 0;
  try {
    return fs.readdirSync(queueDir).filter(f => f.toLowerCase().endsWith('.json')).length;
  } catch (err) {
    return 0;
  }
}

function writeNeedsReview(count, filePath = NEEDS_REVIEW_FILE) {
  const content = [
    '# 📝 NEEDS_REVIEW.md — مسودات بانتظار المراجعة',
    '',
    `آخر تحديث: ${new Date().toISOString()}`,
    '',
    `يوجد ${count} مسودة في \`pending_review/queue/\` بانتظار مراجعة بشرية-Claude (نموذج المراجعة المعلَّقة، HIGH_VALUE_EXECUTION_PLAN.md).`,
    '',
    'الخطوة التالية: افتح Claude Code وقل "راجع المسودات المعلقة" — راجع `pending_review/README.md` لخطوات المراجعة الكاملة.',
    '',
    'هذا الملف يُكتَب ويُحذَف تلقائياً بواسطة factory_loop.js فقط — سيُحذَف تلقائياً بمجرد أن يُفرَّغ `queue/` (بعد نقل كل مسودة إلى `approved/`).',
    '',
  ].join('\n');
  try {
    fs.writeFileSync(filePath, content, 'utf8');
  } catch (err) {
    console.error('[factory_loop] failed to write NEEDS_REVIEW.md:', err.message);
  }
}

function clearNeedsReview(filePath = NEEDS_REVIEW_FILE) {
  try {
    if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
  } catch (err) {
    console.error('[factory_loop] failed to clear NEEDS_REVIEW.md:', err.message);
  }
}

function checkPendingReview(queueDir = PENDING_REVIEW_QUEUE_DIR, notifyFilePath = NEEDS_REVIEW_FILE) {
  const count = countPendingReviewDrafts(queueDir);
  if (count > 0) {
    writeNeedsReview(count, notifyFilePath);
  } else {
    clearNeedsReview(notifyFilePath);
  }
  return { action: count > 0 ? 'needs_review' : 'none', detail: count > 0 ? `${count} مسودة بانتظار المراجعة` : '\`pending_review/queue/\` فارغ' };
}

// ── HEAL ──

// NOTE on this check: the task asked to "rebuild finance.json from
// scout_runs.log". scout_runs.log records Scout niche-picks and book
// generations — it holds no sales/revenue data at all, so there is nothing
// in it to reconstruct financial totals from. The honest, safe repair
// (mirroring server.js's own loadFin() self-heal from the Finance fix task)
// is: quarantine the corrupt file and reset to clean empty finance data —
// exactly what already happens automatically on the next /finance request.
// This just does it proactively instead of waiting for that request.
function healFinance(health, { financeFile = FINANCE_FILE } = {}) {
  const financeOk = health && health.checks && health.checks.finance && health.checks.finance.ok;
  if (financeOk !== false) {
    return { action: 'none', detail: 'finance_data.json سليم' };
  }
  // Cycle 99: /health reports ok:false on ANY read error -- a transient
  // Windows lock (EBUSY/EPERM), not only real corruption. Re-check here,
  // immediately before the destructive reset, and reset only a file that
  // reads fine but genuinely fails to parse (or does not exist).
  if (fs.existsSync(financeFile)) {
    let raw;
    try {
      raw = fs.readFileSync(financeFile, 'utf8');
    } catch (err) {
      return { action: 'skipped', detail: `تعذّرت قراءة finance_data.json (${err.code || err.message}) — لم يُستبدل، ستُعاد المحاولة في الدورة التالية` };
    }
    try {
      JSON.parse(raw);
      return { action: 'none', detail: 'finance_data.json صالح عند إعادة الفحص — لم يُستبدل' };
    } catch (_) { /* genuinely corrupt: quarantine below */ }
  }
  try {
    if (fs.existsSync(financeFile)) {
      fs.copyFileSync(financeFile, `${financeFile}.loop-corrupt-${Date.now()}.bak`);
    }
    const clean = { sales: [], totalKDP: 0, totalEtsy: 0, totalGumroad: 0, totalSales: 0, lastUpdated: new Date().toISOString() };
    const tmpFile = `${financeFile}.tmp-${process.pid}-${Date.now()}`;
    fs.writeFileSync(tmpFile, JSON.stringify(clean, null, 2));
    fs.renameSync(tmpFile, financeFile);
    return {
      action: 'healed',
      detail: 'finance_data.json كان فاسداً — عُزل واستُبدل ببيانات فارغة نظيفة (وليس من scout_runs.log، فهو لا يحوي بيانات مالية — انظر التعليق أعلى الدالة)',
    };
  } catch (err) {
    return { action: 'failed', detail: `تعذّر إصلاح finance_data.json: ${err.message}` };
  }
}

async function healEmptyBooks(reachable) {
  if (countBooks() > 0) return { action: 'none', detail: 'books/ غير فارغ' };
  if (!reachable) return { action: 'skipped', detail: 'books/ فارغ لكن السيرفر غير متاح الآن لإعادة التوليد' };

  const entries = readScoutLog();
  const lastSuccess = [...entries].reverse().find(e => e.context === 'success' && e.brief);
  if (!lastSuccess) {
    return { action: 'skipped', detail: 'books/ فارغ ولا يوجد نيتش Scout سابق في scout_runs.log لإعادة توليده' };
  }
  const result = await triggerGenerateBook(lastSuccess.brief);
  return {
    action: result.ok ? 'healed' : (result.frozen ? 'skipped' : 'failed'),
    detail: `books/ كان فارغاً — أُعيد توليد آخر نيتش Scout (${lastSuccess.brief.title}): ${result.detail}`,
    distribution: result.distribution,
  };
}

function healN8n(health) {
  const n8nOk = health && health.checks && health.checks.sensing_engine && health.checks.sensing_engine.ok;
  if (n8nOk) return { action: 'none', detail: 'n8n يعمل' };
  return {
    action: 'warning',
    detail: 'n8n غير متاح — يُتابَع الإنتاج بدونه (Scout يعتمد على تحليل Groq الاحتياطي مؤقتاً، كما صُمِّم في مسار Scout)',
  };
}

// ── n8n watchdog (2026-10-29) ──
// n8n was not running from 2026-10-25 to 2026-10-29: zero executions of every
// scheduled workflow (sales poll, sensing) while healN8n above only logged a
// warning each tick. The watchdog checks port 5678 directly (healthz), not the
// sensing_engine flag -- that flag is also false when n8n runs but a workflow is
// merely stale, and restarting a running n8n would be wrong. After
// N8N_WATCHDOG_FAILURES consecutive unreachable ticks it starts n8n through its
// existing scheduled task (GalaxyForge-N8N-Autostart, which refuses to start a
// second copy if the port is taken), at most once per N8N_WATCHDOG_COOLDOWN_MS.
// It never edits n8n configuration or workflows.
const N8N_WATCHDOG_STATE = path.join(FACTORY_DIR, 'data', 'n8n_watchdog.json');
const N8N_WATCHDOG_FAILURES = 3;
const N8N_WATCHDOG_COOLDOWN_MS = 60 * 60 * 1000;
const N8N_HEALTHZ_URL = 'http://localhost:5678/healthz';
const N8N_AUTOSTART_TASK = 'GalaxyForge-N8N-Autostart';

function n8nWatchdogDecision(state, reachable, nowMs) {
  const prev = state || {};
  if (reachable) {
    return { decision: 'none', state: { failures: 0, last_restart_at: prev.last_restart_at || null } };
  }
  const failures = (prev.failures || 0) + 1;
  const last = prev.last_restart_at ? Date.parse(prev.last_restart_at) : null;
  const cooled = last == null || isNaN(last) || nowMs - last >= N8N_WATCHDOG_COOLDOWN_MS;
  if (failures >= N8N_WATCHDOG_FAILURES && cooled) {
    return { decision: 'restart', state: { failures, last_restart_at: new Date(nowMs).toISOString() } };
  }
  return { decision: 'wait', state: { failures, last_restart_at: prev.last_restart_at || null } };
}

async function n8nReachable(fetchImpl = fetch) {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), 5000);
  try {
    const r = await fetchImpl(N8N_HEALTHZ_URL, { signal: ac.signal });
    return r.ok;
  } catch (_) {
    return false;
  } finally {
    clearTimeout(t);
  }
}

async function runN8nWatchdog({ statePath = N8N_WATCHDOG_STATE, now = Date.now(), fetchImpl = fetch,
  startTask = (name) => execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
    `Start-ScheduledTask -TaskName '${name}'`], { timeout: 30000, stdio: 'ignore' }) } = {}) {
  let state = null;
  try { state = JSON.parse(fs.readFileSync(statePath, 'utf8')); } catch (_) { state = null; }
  const reachable = await n8nReachable(fetchImpl);
  const { decision, state: next } = n8nWatchdogDecision(state, reachable, now);
  let result;
  if (decision === 'none') {
    result = { action: 'none', detail: 'n8n يجيب على المنفذ 5678' };
  } else if (decision === 'wait') {
    result = { action: 'waiting', detail: `n8n لا يجيب (${next.failures} دورة متتالية)؛ إعادة التشغيل بعد ${N8N_WATCHDOG_FAILURES} دورات وبحد مرة في الساعة` };
  } else if (process.platform !== 'win32') {
    result = { action: 'failed', detail: 'n8n متوقف ولا توجد مهمة تشغيل لهذا النظام' };
  } else {
    try {
      startTask(N8N_AUTOSTART_TASK);
      result = { action: 'restarted', detail: `n8n لم يجب ${next.failures} دورات متتالية؛ شُغِّل عبر المهمة المجدولة ${N8N_AUTOSTART_TASK}` };
    } catch (err) {
      result = { action: 'failed', detail: `n8n متوقف وتعذّر تشغيله: ${String(err.message || err).slice(0, 160)}` };
    }
  }
  try {
    fs.writeFileSync(statePath + '.tmp', JSON.stringify(next));
    fs.renameSync(statePath + '.tmp', statePath);
  } catch (_) { /* state is best effort; the decision above already happened */ }
  return result;
}

// ── HUNT ──
// "Highest traffic niche": today's Scout pipeline (see [4]) has no real
// trend-volume number from n8n yet (n8n only acks that it started, it
// doesn't return real Google Trends data — a documented, known gap). With no
// real traffic metric to rank by, the most-recent quality-gate-passed niche
// among the last 3 successful runs is used as an honest stand-in, rather than
// inventing a fake traffic score.
async function hunt(reachable) {
  if (!reachable) return { action: 'skipped', detail: 'السيرفر غير متاح — تخطي HUNT' };

  // Literal reading of the spec: look at the last 3 raw log entries (whatever
  // they are — successes, errors, anything), THEN filter those specifically
  // for one that passed the Quality Gate. This intentionally does NOT reach
  // further back into history to find an older gate-passed niche if the most
  // recent 3 entries happen to be failures — that would be "last N successes"
  // instead of "last 3 entries", a different (looser) query than what was
  // asked for.
  const entries = readScoutLog();
  const lastThree = entries.slice(-3);
  const eligible = lastThree.filter(e => e.context === 'success' && e.brief && e.book && e.book.quality_gate && e.book.quality_gate.passed);
  if (!eligible.length) {
    return { action: 'none', detail: `لا يوجد بين آخر ${lastThree.length} سجل في scout_runs.log أي نيتش اجتاز Quality Gate` };
  }

  const chosen = eligible[eligible.length - 1]; // most recent eligible — see "highest traffic" note above

  // Circuit breaker: don't waste a Groq call retrying a niche that Dual
  // Inspection already rejected within the last 7 days — see REJECTED_NICHES.md.
  const rejection = isNicheRejected(chosen.brief.topic);
  if (rejection) {
    const detail = `تخطي نيتش مرفوض (${chosen.brief.title}) — قاطع الدائرة نشط حتى ${rejection.retryAfter}: ${rejection.reason}`;
    return { action: 'skipped', detail };
  }

  const expectedFile = chosen.book && chosen.book.file;
  const stillExists = expectedFile && fs.existsSync(path.join(BOOKS_DIR, expectedFile));
  if (stillExists) {
    return { action: 'none', detail: `أحدث نيتش مؤهَّل (${chosen.brief.title}) له كتاب موجود بالفعل` };
  }

  const result = await triggerGenerateBook(chosen.brief);
  return {
    action: result.ok ? 'healed' : (result.frozen ? 'skipped' : (result.rejected ? 'rejected' : 'failed')),
    detail: `كتاب مفقود لنيتش مؤهَّل من آخر ${lastThree.length} سجلات (${chosen.brief.title}): ${result.detail}`,
    distribution: result.distribution,
  };
}

// ── GOLDEN HUNTER ──
// CONSTITUTION.md §19: market_hunter.py scans for new golden opportunities,
// consulting the Knowledge Brain (REJECTED_NICHES.md included) before
// proposing anything. It's a standalone Python script, spawned locally —
// unlike HUNT/HEAL it needs no dashboard reachability, so it runs
// regardless. Gated to once per calendar day (not every 10-minute tick):
// scanning the same curated candidate list more than once a day would just
// re-discover the same niches for no new information.
function detectPythonForHunter() {
  const candidates = ['python3', 'python', 'py'];
  for (const cmd of candidates) {
    try {
      execSync(`${cmd} --version`, { stdio: 'ignore' });
      return cmd;
    } catch (_) { /* try next candidate */ }
  }
  return 'python';
}

function lastHuntDate() {
  if (!fs.existsSync(MARKET_HUNTER_LOG)) return null;
  const lines = fs.readFileSync(MARKET_HUNTER_LOG, 'utf8').split('\n').filter(Boolean);
  if (!lines.length) return null;
  try {
    const last = JSON.parse(lines[lines.length - 1]);
    const t = Date.parse(last.timestamp);
    return Number.isFinite(t) ? isoDate(new Date(t)) : null;
  } catch (_) {
    return null;
  }
}

function runMarketHunter() {
  return new Promise((resolve) => {
    const pythonPath = detectPythonForHunter();
    const child = spawn(pythonPath, [path.join(FACTORY_DIR, 'market_hunter.py'), '--run'], { cwd: FACTORY_DIR });
    let output = '', errOut = '';
    // Commercial-ops fix (2026-09-24): real measured cost is ~4.6s/candidate
    // (live Groq scoring per candidate) — a default limit=10 hunt scans
    // ~50 candidates across seed/sensing/pioneer/pioneer_all, i.e. 4-8 real
    // minutes. The old 60s budget killed every real hunt mid-flight (wasting
    // the Groq spend already made) and left golden_opportunities.json stale
    // forever, which in turn starved golden_hunter_bridge. 600s covers the
    // measured cost with margin; the once-per-day gate + tickRunning overlap
    // guard above already bound total cost to one hunt per day, no duplication.
    const timer = setTimeout(() => {
      child.kill();
      resolve({ ok: false, detail: 'انتهت مهلة market_hunter.py (10 دقائق)' });
    }, 600000);
    child.stdout.on('data', d => { output += d.toString(); });
    child.stderr.on('data', d => { errOut += d.toString(); });
    child.on('close', () => {
      clearTimeout(timer);
      try {
        const result = JSON.parse(output.trim());
        resolve({
          ok: !!result.success,
          detail: `مسح ${result.scanned} نيتش، ${result.skipped} تخطّي، ${result.golden} ذهبي`,
        });
      } catch (e) {
        resolve({ ok: false, detail: `فشل تحليل ناتج market_hunter.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunMarketHunter(now = new Date()) {
  const today = isoDate(now);
  if (lastHuntDate() === today) {
    return { action: 'none', detail: `تم تشغيل Golden Hunter اليوم بالفعل (${today})` };
  }
  const result = await runMarketHunter();
  return { action: result.ok ? 'hunted' : 'failed', detail: result.detail };
}

// GSC ownership-verification auto-deploy (2026-09-25): the founder's only
// job is dropping Google's official HTML file into gsc_inbox/ (see its
// README). This step runs every tick (cheap readdir; spawns Python only
// when a genuine candidate exists) and delegates all validation,
// secret-scanning, git gating, push, and live-URL verification to the
// tested scripts/deploy_gsc_verification.py -- never inventing or editing
// a token. Ambiguity rule: 2+ distinct google*.html files deploy NEITHER
// (founder picks the right one); an already-deployed identical file is a
// no-op via the script's own already_deployed path. Never touches
// products, prices, checkouts, or ledgers beyond the tick's own action
// record (evidence states stay derived from real outcomes, never assumed).
function listGscInboxCandidates() {
  let files = [];
  try {
    files = fs.readdirSync(GSC_INBOX_DIR);
  } catch (_) {
    return [];
  }
  return files.filter((f) => GSC_FILENAME_RE.test(f)).sort();
}

function runGscDeployScript() {
  return new Promise((resolve) => {
    const pythonPath = detectPythonForHunter();
    const child = spawn(pythonPath, [path.join(FACTORY_DIR, 'scripts', 'deploy_gsc_verification.py'), '--inbox', GSC_INBOX_DIR], { cwd: FACTORY_DIR });
    let output = '', errOut = '';
    const timer = setTimeout(() => {
      child.kill();
      resolve({ ok: false, detail: 'deploy_gsc_verification.py timeout (300s)' });
    }, 300000);
    child.stdout.on('data', d => { output += d.toString(); });
    child.stderr.on('data', d => { errOut += d.toString(); });
    child.on('close', () => {
      clearTimeout(timer);
      try {
        resolve({ ok: true, result: JSON.parse(output.trim().split('\n').pop()) });
      } catch (e) {
        resolve({ ok: false, detail: `gsc deploy output unparseable: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeDeployGscVerification() {
  const candidates = listGscInboxCandidates();
  if (!candidates.length) {
    return { action: 'none', detail: 'gsc_inbox فارغ — بانتظار ملف Google الرسمي' };
  }
  const distinct = [...new Set(candidates)];
  if (distinct.length > 1) {
    return { action: 'held', detail: `ملفان مختلفان في gsc_inbox (${distinct.join(', ')}) — لن يُنشر أي منهما حتى يحدد المؤسس الصحيح` };
  }
  const deployed = path.join(FACTORY_DIR, distinct[0]);
  if (fs.existsSync(deployed)) {
    try {
      const a = fs.readFileSync(path.join(GSC_INBOX_DIR, distinct[0]));
      const b = fs.readFileSync(deployed);
      if (a.equals(b)) {
        return { action: 'none', detail: `${distinct[0]} منشور بالفعل ومطابق — لا إجراء` };
      }
      return { action: 'held', detail: `${distinct[0]} موجود في الجذر بمحتوى مختلف — قرار المؤسس مطلوب، لن يُستبدل تلقائياً` };
    } catch (e) {
      return { action: 'failed', detail: `تعذر مقارنة ملف GSC: ${e.message}` };
    }
  }
  const run = await runGscDeployScript();
  if (!run.ok) {
    return { action: 'failed', detail: run.detail };
  }
  const r = run.result || {};
  if (r.success) {
    // Architecture correction (2026-09-25): the founder lives on Telegram,
    // never in the repo -- the one human action left (the Google Verify
    // click) must arrive as ONE plain-language notification, never as
    // technical instructions. Best-effort only, never blocks the tick.
    if (!r.already_deployed && r.url) {
      try {
        await telegramDirect.sendTelegramMessage(
          '✅ Google verification file deployed successfully.\nOpen Google Search Console and press Verify.'
        ).catch(() => {});
      } catch (_) { /* notification must never break the tick */ }
    }
    return { action: r.already_deployed ? 'none' : 'deployed', detail: `GSC: ${distinct[0]} -> ${r.url || 'repo root'} (http=${r.http || 'n/a'}) — الملكية عند Google ما زالت UNKNOWN حتى نقرة Verify` };
  }
  return { action: 'failed', detail: `GSC deploy rejected: ${r.error || 'unknown'}` };
}

// ── STRATEGIC PHASE (2026-07-19): the modern Product Definition
// Registry + Commercial Execution Layer pipeline, for ladder-tagged
// golden opportunities only. Reuses the SAME FACTORY_AUTO_PRODUCE gate
// AUTO_PRODUCE_ACTIVATION_CHECKLIST.md already documents (no new env
// var, no new review process) — this function is only ever called from
// huntGolden() when that gate is already on. Spawns
// `python -m orchestrator.orchestrator` (NOT the raw script path — see
// orchestrator/orchestrator.py's own docstring: the raw-path form
// shadows Python's stdlib `types` module via orchestrator/types.py).
function runLadderOpportunityPipeline(niche, ladder, { timeoutMs = 150000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), ['-m', 'orchestrator.orchestrator', '--run-ladder-opportunity'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل orchestrator.orchestrator: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة orchestrator.orchestrator --run-ladder-opportunity (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من orchestrator.orchestrator' });
          return;
        }
        finish({
          ok: result.production_success === true && result.publishing_status === 'SUCCESS',
          detail: `production=${result.production_status} (${result.production_id || 'no id'}), publishing=${result.publishing_status}`,
          production_id: result.production_id,
          publish_record: result.publish_record,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج orchestrator.orchestrator: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.write(JSON.stringify({ niche, ladder, tier: 'tier4' }));
    python.stdin.end();
  });
}

// Autonomous Digital Company v1, Track A (2026-07-19): the same joined
// executive_intelligence + strategic_intelligence + validation_layer +
// revenue_pipeline report Mission Control's "Export Executive Report"
// button produces (mission_control_api.py::_export_executive_report()),
// reused here rather than re-derived, so the weekly report and the
// on-demand button can never disagree. ~13s on real data (4 real report
// generators reading real files) — timeoutMs gives ample margin.
function runExportExecutiveReport({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'export_executive_report'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة export_executive_report (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من export_executive_report' });
          return;
        }
        finish({ ok: true, path: result.path, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج export_executive_report: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

// EOS Phase 2, Autonomous Recommendations (2026-07-19): same subprocess
// pattern as runExportExecutiveReport() above, calling
// mission_control_api.py's evolution_report section (evolution_engine.
// build_evolution_report(), real bottleneck/tech-debt/ROI/capability-gap
// signals -- no new business logic here).
function runEvolutionReport({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'evolution_report'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة evolution_report (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من evolution_report' });
          return;
        }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج evolution_report: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function evolutionReportPath(now) {
  return path.join(REPORTS_DIR, `EVOLUTION_${isoDate(now)}.md`);
}

// Company Evolution Protocol V1 (ADR-173, 2026-08-05): same subprocess
// pattern as runEvolutionReport() above, calling mission_control_api.py's
// galaxy_evolution_report section (evolution_engine.build_galaxy_
// evolution_report(), a real relabel/extension of build_evolution_report()
// -- no new business logic here).
function runGalaxyEvolutionReport({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'galaxy_evolution_report'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة galaxy_evolution_report (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من galaxy_evolution_report' });
          return;
        }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج galaxy_evolution_report: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function galaxyEvolutionReportPath(now) {
  return path.join(REPORTS_DIR, `GALAXY_EVOLUTION_${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, '0')}.md`);
}

// The directive's own "monthly" cadence, genuinely new (every other real
// report in this factory is daily or weekly-on-Sunday) -- same file-
// existence gate technique, one real file per real calendar month instead
// of per day. First tick of a new real month generates it; every other
// tick that real month is a real no-op.
async function maybeGenerateMonthlyGalaxyEvolutionReport(now = new Date()) {
  const datedPath = galaxyEvolutionReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `تقرير التطوّر الشهري لهذا الشهر موجود بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runGalaxyEvolutionReport();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf-8');
    return { action: 'generated', detail: `تقرير تطوّر شهري جديد: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `تعذّر كتابة تقرير التطوّر الشهري: ${err.message}` };
  }
}

// Galaxy Forge Executive Constitution (ADR-177, 2026-08-06): the real
// quarterly Architecture Review + annual Strategic Review cadences --
// this factory's first quarterly/annual gates, alongside its existing
// daily/weekly/monthly ones. Same subprocess pattern as every report
// function above, calling mission_control_api.py's real endpoints
// (enterprise_validation.py/strategic_planning.py, both already real,
// never a second computation).
// Real cost, measured 2026-10-28: the wrapped endpoint re-runs reality_audit.py
// live over 162 endpoints, and one real attempt blew through the old 1000s
// ceiling (the tick logged 'انتهت مهلة ... (1000 ثانية)' after burning 16.7
// minutes of a full core). The sweep's own docstring already estimates
// ~270-920s, so a ceiling below the real cost guaranteed a permanent
// failure -- this step had never once succeeded. 2400s gives real headroom
// for the one quarterly run it is meant to perform.
function runEnterpriseValidationReportQuarterly({ timeoutMs = 2400000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'enterprise_validation_report_quarterly'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }
    let output = '', errOut = '', settled = false;
    const finish = (result) => { if (settled) return; settled = true; clearTimeout(timer); resolve(result); };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة enterprise_validation_report_quarterly (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);
    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) { finish({ ok: false, detail: result.error || 'فشل غير محدَّد' }); return; }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل الناتج: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function runStrategicPlanningReportAnnual({ timeoutMs = 200000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'strategic_planning_report_annual'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }
    let output = '', errOut = '', settled = false;
    const finish = (result) => { if (settled) return; settled = true; clearTimeout(timer); resolve(result); };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة strategic_planning_report_annual (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);
    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) { finish({ ok: false, detail: result.error || 'فشل غير محدَّد' }); return; }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل الناتج: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function architectureReviewReportPath(now, reportsDir = REPORTS_DIR) {
  const quarter = Math.floor(now.getUTCMonth() / 3) + 1;
  return path.join(reportsDir, `ARCHITECTURE_REVIEW_${now.getUTCFullYear()}-Q${quarter}.md`);
}

function annualStrategicReviewReportPath(now) {
  return path.join(REPORTS_DIR, `ANNUAL_STRATEGIC_REVIEW_${now.getUTCFullYear()}.md`);
}

// Once-per-calendar-quarter gate, same file-existence technique as the
// monthly/weekly/daily gates above, just widened to 3 real months.
async function maybeGenerateQuarterlyArchitectureReview(now = new Date(), { reportsDir = REPORTS_DIR, runner = runEnterpriseValidationReportQuarterly } = {}) {
  const datedPath = architectureReviewReportPath(now, reportsDir);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `مراجعة العمارة الفصلية لهذا الفصل موجودة بالفعل: ${path.basename(datedPath)}` };
  }
  // Loop-health guard, 2026-10-28: this review re-runs the live 162-endpoint
  // audit, so a failed attempt costs many minutes. Without a marker a
  // permanently failing generator is retried on EVERY tick and the overlap
  // guard then skips every other step -- the whole loop degrades to one
  // failing quarterly review. One real attempt per calendar day instead, and
  // the failure stays visible in that tick's log line.
  const day = now.toISOString().slice(0, 10);
  const failureMarker = path.join(reportsDir, `.architecture_review_failed_${day}`);
  if (fs.existsSync(failureMarker)) {
    return { action: 'none', detail: `فشل توليد مراجعة العمارة اليوم (${day})؛ تُعاد المحاولة غداً بدل كل دورة` };
  }
  const result = await runner();
  if (!result.ok) {
    try {
      fs.mkdirSync(reportsDir, { recursive: true });
      fs.writeFileSync(failureMarker, JSON.stringify({ at: new Date().toISOString(), detail: result.detail }), 'utf-8');
    } catch (err) {
      // A marker that cannot be written must never hide the real failure.
    }
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(reportsDir, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf-8');
    try { fs.unlinkSync(failureMarker); } catch (err) { /* no earlier failure today */ }
    return { action: 'generated', detail: `مراجعة عمارة فصلية جديدة: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `تعذّر كتابة مراجعة العمارة الفصلية: ${err.message}` };
  }
}

// Once-per-calendar-year gate.
async function maybeGenerateAnnualStrategicReview(now = new Date()) {
  const datedPath = annualStrategicReviewReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `المراجعة الاستراتيجية السنوية لهذا العام موجودة بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runStrategicPlanningReportAnnual();
  if (!result.ok) return { action: 'failed', detail: result.detail };
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf-8');
    return { action: 'generated', detail: `مراجعة استراتيجية سنوية جديدة: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `تعذّر كتابة المراجعة الاستراتيجية السنوية: ${err.message}` };
  }
}

// Same once-per-calendar-day gating pattern as maybeGenerateWeeklyReport()
// (file-existence check for today's dated report) -- no new scheduler,
// reuses the exact existing daily-gate shape already proven for Golden
// Hunter's own maybeRunMarketHunter()/lastHuntDate().
async function maybeGenerateDailyEvolutionReport(now = new Date()) {
  const datedPath = evolutionReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `تقرير التطوّر اليومي موجود بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runEvolutionReport();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf8');
    return { action: 'generated', detail: `تم إنشاء تقرير التطوّر اليومي: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ تقرير التطوّر: ${err.message}` };
  }
}

// Executive Intelligence Core, Round 1 (2026-07-29): ai_doctor.py and
// department_health.py already had the exact real report shape
// (render_markdown() + a mission_control_api.py dispatch command) that
// evolution_report/self_awareness above already run daily -- they were
// just never wired into the tick. Same subprocess pattern verbatim,
// nothing new invented.
function runAiDoctorReport({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'ai_doctor'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة ai_doctor (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من ai_doctor' });
          return;
        }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج ai_doctor: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function aiDoctorReportPath(now) {
  return path.join(REPORTS_DIR, `AI_DOCTOR_${isoDate(now)}.md`);
}

async function maybeGenerateDailyAiDoctorReport(now = new Date()) {
  const datedPath = aiDoctorReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `تقرير AI Doctor اليومي موجود بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runAiDoctorReport();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf8');
    return { action: 'generated', detail: `تم إنشاء تقرير AI Doctor اليومي: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ تقرير AI Doctor: ${err.message}` };
  }
}

function runDepartmentHealthReport({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'department_health'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة department_health (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من department_health' });
          return;
        }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج department_health: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function departmentHealthReportPath(now) {
  return path.join(REPORTS_DIR, `DEPARTMENT_HEALTH_${isoDate(now)}.md`);
}

async function maybeGenerateDailyDepartmentHealthReport(now = new Date()) {
  const datedPath = departmentHealthReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `تقرير صحة الأقسام اليومي موجود بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runDepartmentHealthReport();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf8');
    return { action: 'generated', detail: `تم إنشاء تقرير صحة الأقسام اليومي: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ تقرير صحة الأقسام: ${err.message}` };
  }
}

// Strategic Intelligence Core (2026-07-29): same subprocess + daily-gate
// pattern as runDepartmentHealthReport() immediately above, calling
// mission_control_api.py's executive_brief section
// (strategic_intelligence_core.build_executive_brief() + its own
// render_markdown() -- no new business logic here, this is a report
// generator only).
function runExecutiveBrief({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'executive_brief'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة executive_brief (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من executive_brief' });
          return;
        }
        finish({ ok: true, markdown: result.markdown });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج executive_brief: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function executiveBriefReportPath(now) {
  return path.join(REPORTS_DIR, `EXECUTIVE_BRIEF_${isoDate(now)}.md`);
}

async function maybeGenerateDailyExecutiveBrief(now = new Date()) {
  const datedPath = executiveBriefReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `الموجَز التنفيذي اليومي موجود بالفعل: ${path.basename(datedPath)}` };
  }
  const result = await runExecutiveBrief();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(REPORTS_DIR, { recursive: true });
    fs.writeFileSync(datedPath, result.markdown, 'utf8');
    return { action: 'generated', detail: `تم إنشاء الموجَز التنفيذي اليومي: ${path.basename(datedPath)}` };
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ الموجَز التنفيذي: ${err.message}` };
  }
}

// ── EXECUTIVE BRAIN — DAILY DIRECTIVE (ADR-144, 2026-07-30) ──
// The one real path that grows the permanent data/executive_directives.
// jsonl ledger — a live Mission Control view (the 'executive-brain'
// SERVICE_REGISTRY entry) deliberately never records, to avoid a page
// refresh silently duplicating "permanent" knowledge. Chains 3 real
// full-portfolio scans (measured live ~55-60s), so this is gated to once
// per calendar day like every other daily report — never approves,
// rejects, publishes, or reallocates anything; the returned directive is
// a recommendation only, requires_founder_approval is always true.
const EXECUTIVE_DIRECTIVE_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.executive_directive_daily_marker');

function runGenerateDailyExecutiveDirective({ timeoutMs = 120000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'generate_daily_executive_directive'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة generate_daily_executive_directive (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من generate_daily_executive_directive' });
          return;
        }
        finish({ ok: true, status: result.directive && result.directive.status, action: result.current_mission });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج generate_daily_executive_directive: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

const MARKET_EVIDENCE_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.market_evidence_daily_marker');

// ── REAL MARKET EVIDENCE LOOP (2026-09-25, market-evidence-gate
// directive): one idempotent daily observation cycle over the live
// catalog -- reachability sweep + funnel-state reconcile + payment scan.
// Telegram fires ONLY on material changes (stage advancement, checkout
// failure, transaction, revenue); silence otherwise. Never products,
// never prices, never traffic, never sales inference.
function runMarketEvidenceCycle({ timeoutMs = 300000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'market_evidence_cycle'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `تعذّر تشغيل market_evidence_cycle: ${err.message}` });
      return;
    }
    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `انتهت مهلة market_evidence_cycle (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);
    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ action: 'failed', detail: result.error || 'فشل غير محدَّد من market_evidence_cycle' });
          return;
        }
        finish({ action: 'observed', detail: result, ok: true });
      } catch (e) {
        finish({ action: 'failed', detail: `فشل تحليل ناتج market_evidence_cycle: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyMarketEvidence(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(MARKET_EVIDENCE_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم فحص أدلة السوق اليوم بالفعل (${today})` };
  }
  const result = await runMarketEvidenceCycle();
  if (result.action === 'failed') {
    return result;
  }
  try {
    fs.mkdirSync(path.dirname(MARKET_EVIDENCE_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(MARKET_EVIDENCE_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة أدلة السوق: ${err.message}` };
  }
  const changes = (result.detail && result.detail.material_changes) || [];
  if (changes.length > 0) {
    const lines = changes.slice(0, 5).map((c) => `• ${c.product || '؟'}: ${c.previous_state || '?'} → ${c.new_state || c.event_type}`);
    try {
      await telegramDirect.sendTelegramMessage(
        `🔔 Market evidence change (${changes.length}):\n${lines.join('\n')}`
      ).catch(() => {});
    } catch (_) { /* notification must never break the tick */ }
    return { action: 'material', detail: `تغيّرات مادية: ${changes.length} — ${lines.join('؛ ')}` };
  }
  const summary = result.detail && result.detail.summary;
  return { action: 'observed', detail: `لا تغيّر مادي (${summary ? summary.products : '?'} منتجًا، ${summary ? summary.payments : '?'} مدفوعات)` };
}

async function maybeGenerateDailyExecutiveDirective(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EXECUTIVE_DIRECTIVE_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم إنشاء التوجيه التنفيذي اليومي بالفعل (${today})` };
  }
  const result = await runGenerateDailyExecutiveDirective();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(EXECUTIVE_DIRECTIVE_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EXECUTIVE_DIRECTIVE_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة التوجيه التنفيذي: ${err.message}` };
  }
  return { action: 'generated', detail: `تم إنشاء توجيه تنفيذي حقيقي (${result.status}): ${result.action || 'لا إجراء معلَّق'}` };
}

// ── GOLDEN HUNTER — DAILY COMMISSION OPPORTUNITY SCAN (ADR-234, 2026-08-08) ──
// Phase 38b ("Chief Commercial Engineer" directive), Section 12: Golden
// Hunter must periodically discover/verify/score/compare/recommend
// commission opportunities. Reuses commission_engine.py::
// rank_commission_shortlist() directly (no new scoring engine) via the
// same spawn+marker-file daily-gate pattern as every other daily report
// in this file. Read-only: never contacts a prospect, never fabricates
// revenue, never bypasses CEO approval -- the dispatch it calls has no
// side effect beyond this marker write.
const COMMISSION_OPPORTUNITY_SCAN_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.commission_opportunity_scan_daily_marker');

function runCommissionOpportunityScan({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'commission_opportunity_scan'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة commission_opportunity_scan (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من commission_opportunity_scan' });
          return;
        }
        finish({ ok: true, best: result.BEST_FIRST_COMMERCIAL_EXPERIMENT, total: result.total_portfolio_size });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج commission_opportunity_scan: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyCommissionOpportunityScan(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(COMMISSION_OPPORTUNITY_SCAN_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم مسح فرص العمولة اليومي بالفعل (${today})` };
  }
  const result = await runCommissionOpportunityScan();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(COMMISSION_OPPORTUNITY_SCAN_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(COMMISSION_OPPORTUNITY_SCAN_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة مسح فرص العمولة: ${err.message}` };
  }
  return { action: 'generated', detail: `مسح فرص عمولة حقيقي (${result.total} فرصة) — الأفضل: ${result.best || 'لا يوجد مرشَّح مؤهَّل'}` };
}

// ── AFFILIATE ARM — DAILY HEALTH + MATERIAL-EVENT NOTIFY (activation, 2026-09-26) ──
// Same once-per-calendar-day marker pattern as the commission scan above.
// mission_control_api.py's affiliate_daily_tick is read-only plus notify-
// dedupe-state; the ONLY write-adjacent effect here is one batched Telegram
// message when genuinely new material events exist (batched = no spam).
// Never applies/publishes/pays/contacts a network.
const AFFILIATE_DAILY_TICK_MARKER = path.join(FACTORY_DIR, 'data', '.affiliate_daily_tick_marker');

function runAffiliateDailyTick({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'affiliate_daily_tick'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة affiliate_daily_tick (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من affiliate_daily_tick' });
          return;
        }
        finish({ ok: true, health: result.health, notifications: result.notifications || [] });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج affiliate_daily_tick: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function formatAffiliateNotificationBatch(notifications) {
  const items = (notifications || []).filter(n => n && n.text);
  if (!items.length) return null;
  const lines = items.slice(0, 10).map(n => `• [${n.kind || 'EVENT'}] ${n.text}`);
  if (items.length > 10) lines.push(`• …و${items.length - 10} تنبيهات أخرى`);
  return `تنبيهات ذراع التسويق بالعمولة (${items.length}):\n${lines.join('\n')}`;
}

async function maybeRunDailyAffiliateTick(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(AFFILIATE_DAILY_TICK_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم فحص صحة التسويق بالعمولة اليومي بالفعل (${today})` };
  }
  const result = await runAffiliateDailyTick();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  const batch = formatAffiliateNotificationBatch(result.notifications);
  if (batch) {
    try {
      await telegramDirect.sendTelegramMessage(batch);
    } catch (_) { /* best effort — a Telegram failure never fails the tick */ }
  }
  try {
    fs.mkdirSync(path.dirname(AFFILIATE_DAILY_TICK_MARKER), { recursive: true });
    fs.writeFileSync(AFFILIATE_DAILY_TICK_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة فحص التسويق بالعمولة: ${err.message}` };
  }
  const h = result.health || {};
  return { action: batch ? 'notified' : 'generated', detail: `فحص صحة تسويق بالعمولة حقيقي (${(h.registry || {}).total || '?'} برنامج)${batch ? ' — تنبيه مجمّع واحد مرسَل' : ' — لا أحداث جوهرية'}` };
}

// ── ENTERPRISE GROWTH ENGINE — DAILY GROWTH STAGE SNAPSHOT (ADR-159, 2026-07-31) ──
// The ONE real write path for Growth Stage history: appends the current
// real Growth Stage to data/growth_stage_snapshots.jsonl. growth_stages.
// py's own classifier (current_growth_stage()) stays exactly as stateless
// as ADR-158 left it — never calls this itself. Same once-per-calendar-
// day pattern as every other daily report above; cheap (a single real
// growth_stages.build_growth_dashboard() call, not the ~70s Strategic
// Planning Dashboard chain).
// Enterprise Evidence Engine (ADR-163) closed a real, disclosed gap
// (ADR-166, ADR-169): reality_audit.audit_all_endpoints()'s own
// record_evidence=True default had never actually been exercised --
// both real callers (enterprise_validation.py, truth_registry.py)
// deliberately pass record_evidence=False to avoid growing the ledger
// on every routine report view. This is the one deliberate real caller
// that DOES record, gated to once per calendar day (a full sequential
// audit is real, measured minutes of work -- no value running it every
// ~10-minute tick), dispatched via a special case in
// mission_control_api.py's main() that is kept OUT of _ENDPOINTS on
// purpose so no other audit pass can ever discover and live-invoke it
// as a side effect (the exact class of bug ADR-162 already taught this
// factory to avoid).
const EVIDENCE_RECORDING_AUDIT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.evidence_recording_audit_daily_marker');

function runDailyEvidenceRecordingAudit({ timeoutMs = 600000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'run_daily_evidence_recording_audit'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة run_daily_evidence_recording_audit (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من run_daily_evidence_recording_audit' });
          return;
        }
        finish({ ok: true, recorded: result.recorded, reality_score: result.reality_score });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج run_daily_evidence_recording_audit: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyEvidenceRecordingAudit(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EVIDENCE_RECORDING_AUDIT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تسجيل تدقيق الأدلة اليومي بالفعل (${today})` };
  }
  // Production-readiness audit (2026-08-15): advance the marker BEFORE the
  // real run, not only on success. The audit sweeps 150+ real endpoints and
  // routinely exceeds the 600s timeout, so a success-only marker stayed
  // stuck and the audit re-ran every tick, stalling the whole loop to a
  // ~20-minute cadence (evidence_ledger.jsonl showed real 100s per-endpoint
  // timings). Advancing on attempt restores the intended once-per-calendar-
  // day gate: the audit still runs and records partial evidence, but a
  // timeout can never degrade the loop's cadence again.
  try {
    fs.mkdirSync(path.dirname(EVIDENCE_RECORDING_AUDIT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EVIDENCE_RECORDING_AUDIT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only — never let a marker write failure block the audit.
  }
  // 2026-10-30: run in the background. Awaited, the audit (10+ minutes on
  // 160 endpoints) held the first tick of each day for ~20 minutes, so the
  // 00:10 and 00:20 ticks were skipped as overlaps, and it still hit the
  // 600 s limit before finishing. Now the tick goes on at once; the audit gets
  // 30 minutes and writes its own outcome to data/evidence_recording_audit_runs.jsonl.
  startBackgroundEvidenceAudit(today);
  return { action: 'started', detail: `تدقيق الأدلة اليومي بدأ في الخلفية (${today}); النتيجة في data/evidence_recording_audit_runs.jsonl` };
}

const EVIDENCE_AUDIT_RUNS_LOG = path.join(FACTORY_DIR, 'data', 'evidence_recording_audit_runs.jsonl');

function startBackgroundEvidenceAudit(day, run = runDailyEvidenceRecordingAudit, log = EVIDENCE_AUDIT_RUNS_LOG) {
  const started = Date.now();
  return run({ timeoutMs: 30 * 60 * 1000 }).then((result) => {
    const pct = result && result.reality_score && result.reality_score.percentages;
    const rec = { day, finished_at: new Date().toISOString(), elapsed_ms: Date.now() - started,
      ok: !!(result && result.ok), recorded: result && result.ok ? result.recorded : null,
      real_pct: pct ? pct.REAL : null, detail: result && !result.ok ? result.detail : null };
    try {
      fs.mkdirSync(path.dirname(log), { recursive: true });
      fs.appendFileSync(log, JSON.stringify(rec) + '\n', 'utf8');
    } catch (_) { /* best effort: the loop log still shows the start */ }
    return rec;
  }).catch(() => null);
}

// V5.6 Sec 18 — daily REALITY_INTEGRITY_CHECK writer. Same marker-file
// once-per-calendar-day gate and marker-advance-before-run discipline as
// maybeRunDailyEvidenceRecordingAudit above (the check routinely takes
// ~70s; a success-only marker would re-run it every tick on timeout and
// stall the loop). Dispatches through mission_control_api.py's special-cased
// run_daily_reality_integrity_check (deliberately NOT in _ENDPOINTS, same
// anti-side-effect reasoning that endpoint's own comment documents).
const REALITY_INTEGRITY_CHECK_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.reality_integrity_check_daily_marker');

function runDailyRealityIntegrityCheck({ timeoutMs = 600000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'run_daily_reality_integrity_check'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة run_daily_reality_integrity_check (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من run_daily_reality_integrity_check' });
          return;
        }
        finish({ ok: true, state: result.state, passed: result.passed, failed: result.failed, failed_checks: result.failed_checks });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج run_daily_reality_integrity_check: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyRealityIntegrityCheck(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(REALITY_INTEGRITY_CHECK_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم فحص سلامة الواقع اليومي بالفعل (${today})` };
  }
  try {
    fs.mkdirSync(path.dirname(REALITY_INTEGRITY_CHECK_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(REALITY_INTEGRITY_CHECK_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only — never let a marker write failure block the check.
  }
  const result = await runDailyRealityIntegrityCheck();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'generated', detail: `REALITY_INTEGRITY_CHECK: ${result.state} (${result.passed} passed, ${result.failed} failed${result.failed_checks && result.failed_checks.length ? ' — ' + result.failed_checks.join(', ') : ''})` };
}

// Pricing Review Trigger (ADR-182, 2026-08-07): founder directive after
// approving Premium-tier ($155) for the EU AI Act Compliance Toolkit --
// "after the first verified customer and testimonials, schedule an
// automatic pricing review" toward Elite tier ($310, already validated
// real). Real, mechanical, daily-gated: only ever notifies once real
// evidence (>=1 real paid customer + >=1 real review) exists, never on
// elapsed time.
const PRICING_REVIEW_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.eu_ai_act_pricing_review_daily_marker');

function runEuAiActPricingReview({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'eu_ai_act_pricing_review'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة eu_ai_act_pricing_review (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من eu_ai_act_pricing_review' });
          return;
        }
        finish({ ok: true, ready: result.ready_for_elite_tier_review, evidence: result.evidence, eliteEvaluation: result.elite_tier_evaluation });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج eu_ai_act_pricing_review: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeCheckEuAiActPricingReview(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(PRICING_REVIEW_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم فحص جاهزية مراجعة التسعير اليوم بالفعل (${today})` };
  }
  const result = await runEuAiActPricingReview();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(PRICING_REVIEW_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(PRICING_REVIEW_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة مراجعة التسعير: ${err.message}` };
  }
  if (result.ready) {
    telegramDirect.sendTelegramMessage(
      `\u{1F4B0} جاهز لمراجعة تسعير Elite tier\nEU AI Act Compliance Toolkit: ${result.evidence}\nتقييم Elite ($310): ${result.eliteEvaluation ? JSON.stringify(result.eliteEvaluation) : 'غير محسوب'}`
    ).catch(() => {});
    return { action: 'ready', detail: result.evidence };
  }
  return { action: 'not_ready', detail: result.evidence };
}

const GROWTH_STAGE_SNAPSHOT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.growth_stage_snapshot_daily_marker');

function runRecordDailyGrowthStageSnapshot({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'record_daily_growth_stage_snapshot'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة record_daily_growth_stage_snapshot (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من record_daily_growth_stage_snapshot' });
          return;
        }
        finish({ ok: true, stage: result.snapshot && result.snapshot.stage });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج record_daily_growth_stage_snapshot: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRecordDailyGrowthStageSnapshot(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(GROWTH_STAGE_SNAPSHOT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تسجيل لقطة مرحلة النمو اليومية بالفعل (${today})` };
  }
  const result = await runRecordDailyGrowthStageSnapshot();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(GROWTH_STAGE_SNAPSHOT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(GROWTH_STAGE_SNAPSHOT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة لقطة مرحلة النمو: ${err.message}` };
  }
  return { action: 'generated', detail: `تم تسجيل لقطة مرحلة نمو حقيقية: ${result.stage}` };
}

// Product Lifecycle daily snapshot (Production OS P1 gap-close, 2026-08-17;
// restored 2026-10-28): production_os.record_product_lifecycle_snapshot()
// appends the same real view the Mission Control panel already shows, so the
// real lifecycle history in data/product_lifecycle_snapshots.jsonl keeps
// growing. That ledger had stalled at 2026-08-31 because no caller was ever
// wired -- only the (failing) test for this wiring survived. Same
// once-per-calendar-day marker pattern as the growth-stage/commercial-
// readiness snapshots around it.
const PRODUCT_LIFECYCLE_SNAPSHOT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.product_lifecycle_snapshot_daily_marker');

function runRecordDailyProductLifecycleSnapshot({ timeoutMs = 180000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'record_daily_product_lifecycle_snapshot'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة record_daily_product_lifecycle_snapshot (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من record_daily_product_lifecycle_snapshot' });
          return;
        }
        const snap = result.snapshot || {};
        finish({ ok: true, shown: snap.shown_products, total: snap.total_real_production_ids_in_log });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج record_daily_product_lifecycle_snapshot: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRecordDailyProductLifecycleSnapshot(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(PRODUCT_LIFECYCLE_SNAPSHOT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تسجيل لقطة دورة حياة المنتجات اليومية بالفعل (${today})` };
  }
  const result = await runRecordDailyProductLifecycleSnapshot();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(PRODUCT_LIFECYCLE_SNAPSHOT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(PRODUCT_LIFECYCLE_SNAPSHOT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة لقطة دورة حياة المنتجات: ${err.message}` };
  }
  return { action: 'generated', detail: `تم تسجيل لقطة دورة حياة حقيقية: ${result.shown} من ${result.total} منتجاً` };
}

const COMMERCIAL_READINESS_SNAPSHOT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.commercial_readiness_snapshot_daily_marker');

function runRecordDailyCommercialReadinessSnapshot({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'record_daily_commercial_readiness_snapshot'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة record_daily_commercial_readiness_snapshot (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من record_daily_commercial_readiness_snapshot' });
          return;
        }
        finish({ ok: true, overall: result.snapshot && result.snapshot.overall });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج record_daily_commercial_readiness_snapshot: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRecordDailyCommercialReadinessSnapshot(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(COMMERCIAL_READINESS_SNAPSHOT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تسجيل لقطة الجاهزية التجارية اليومية بالفعل (${today})` };
  }
  const result = await runRecordDailyCommercialReadinessSnapshot();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(COMMERCIAL_READINESS_SNAPSHOT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(COMMERCIAL_READINESS_SNAPSHOT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة لقطة الجاهزية التجارية: ${err.message}` };
  }
  return { action: 'generated', detail: `تم تسجيل لقطة جاهزية تجارية حقيقية: ${result.overall}` };
}

// ── CEO LOOP — DAILY FIRST-DOLLAR DECISION CYCLE (2026-08-15) ──
// Final production-readiness audit closure: the CEO loop
// (run_daily_ceo_loop, revenue_os.py) was only ever reachable on demand
// via /api/v1/first-dollar-engine -- factory_loop.js contained ZERO
// references to it, so the company's "central authority" decision cycle
// never ran automatically. Same once-per-calendar-day marker pattern as
// every other daily step here. The subprocess runs mission_control_api.py
// first_dollar_engine → run_first_dollar_cycle() → run_daily_ceo_loop();
// both callers were verified 100% read-only (rank/snapshot only, zero
// write calls, no revenue mutation, no spending, no publish).
const CEO_LOOP_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.ceo_loop_daily_marker');

function runDailyCeoLoop({ timeoutMs = 120000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'first_dollar_engine'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة CEO loop (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من first_dollar_engine' });
          return;
        }
        finish({
          ok: true,
          decision: result.CEO_LOOP && result.CEO_LOOP.FIRST_DOLLAR && result.CEO_LOOP.FIRST_DOLLAR.BEST_FIRST_DOLLAR,
          count: result.CEO_LOOP && result.CEO_LOOP.DISCOVER && result.CEO_LOOP.DISCOVER.opportunities_scanned,
          revenue: result.REAL_VERIFIED_REVENUE_USD,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج first_dollar_engine: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyCeoLoop(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(CEO_LOOP_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تشغيل دورة CEO اليومية بالفعل (${today})` };
  }
  // Production-readiness audit follow-up (2026-08-15): same protection as
  // the evidence-recording audit -- advance the marker BEFORE the run so a
  // timeout (120s) can never re-trigger the cycle every tick and degrade
  // the loop's cadence.
  try {
    fs.mkdirSync(path.dirname(CEO_LOOP_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(CEO_LOOP_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only — never let a marker write failure block the cycle.
  }
  const result = await runDailyCeoLoop();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'generated', detail: `تم تشغيل دورة CEO حقيقية (${result.count} فرصة): ${result.decision}` };
}

// ── FIRST-SALE ORCHESTRATOR (Cycle 118, 2026-10-18) ──
// The commercial / first-sale path previously had no orchestrator: each cycle
// re-derived state by hand and stopped at the first blocked step, handing the
// rest of the pipeline to the founder. This runs the owned
// scripts/first_sale_orchestrator.py once per calendar day. It is local and
// read-only by default; the one external task (create_draft) stays blocked
// unless a live-verified capability AND explicit authorization both exist.
// It never publishes, never creates a live product, and never spends.
const FIRST_SALE_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.first_sale_daily_marker');

function runFirstSaleOrchestrator({ timeoutMs = 180000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(),
        [path.join(FACTORY_DIR, 'scripts', 'first_sale_orchestrator.py'), '--run', '--json'],
        { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل first_sale_orchestrator.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة first_sale_orchestrator (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        const counts = result.counts || {};
        const next = result.next_action || {};
        finish({
          ok: true,
          counts,
          next_action: next.kind || null,
          next_task: next.action || null,
          blocked_by: next.blocked_by || null,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج first_sale_orchestrator: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyFirstSaleOrchestrator(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try { lastRun = fs.readFileSync(FIRST_SALE_DAILY_MARKER, 'utf8').trim(); } catch (_) { /* first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تشغيل منسّق البيع الأول اليوم بالفعل (${today})` };
  }
  // Advance the marker BEFORE the run so a timeout can never re-trigger the
  // step every tick (same protection as ceo_loop / evidence recording).
  try {
    fs.mkdirSync(path.dirname(FIRST_SALE_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(FIRST_SALE_DAILY_MARKER, today, 'utf8');
  } catch (err) { /* best effort only */ }

  const result = await runFirstSaleOrchestrator();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  const done = (result.counts && result.counts.COMPLETED) || 0;
  const blocked = (result.counts && result.counts.BLOCKED) || 0;
  return {
    action: 'generated',
    detail: `منسّق البيع الأول: ${done} مكتمل, ${blocked} محجوب — الخطوة التالية: ${result.next_action || 'UNKNOWN'}${result.next_task ? ' (' + result.next_task + ')' : ''}`,
    counts: result.counts,
    next_action: result.next_action,
    next_task: result.next_task,
  };
}

// ── EXPERIMENT AUTO LOOP (Autonomous Enterprise Directive gap #3, 2026-08-15) ──
// Closes LEARN->SCALE/ITERATE/KILL: records real page-view observations,
// auto-evaluates due RUNNING experiments, retires stale ones. Same
// once-per-calendar-day marker pattern as the other daily steps.
const EXPERIMENT_CYCLE_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.experiment_cycle_daily_marker');

function runExperimentCycle({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'experiment_cycle'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل experiment_cycle: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة experiment_cycle (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        finish({
          ok: true,
          running: (result.observations && result.observations.running_experiments) || 0,
          recorded: (result.observations && result.observations.recorded_observations) || 0,
          evaluated: (result.evaluations && result.evaluations.evaluated) || 0,
          retired: (result.retirements && result.retirements.count) || 0,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج experiment_cycle: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyExperimentCycle(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EXPERIMENT_CYCLE_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تشغيل دورة التجارب اليومية بالفعل (${today})` };
  }
  try {
    fs.mkdirSync(path.dirname(EXPERIMENT_CYCLE_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EXPERIMENT_CYCLE_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only.
  }
  const result = await runExperimentCycle();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'cycled', detail: `تجارب قيد التشغيل ${result.running}, ملاحظات ${result.recorded}, قرارات ${result.evaluated}, متقاعدة ${result.retired}` };
}

// ── EXECUTIVE ORCHESTRATOR (Autonomous Executive Orchestrator directive,
// 2026-08-15) ──
// ONE company state + ONE priority system + auditable decision state machine
// + deduped work queue + executive memory. Composition-only (reuses revenue_os,
// first_dollar_engine, founder_next_action, experiment loop, retry queue).
// Runs AFTER ceo_loop + experiment_cycle so it consumes the freshest state.
// Same once-per-calendar-day marker pattern as every other daily step.
const EXEC_ORCHESTRATOR_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.executive_orchestrator_daily_marker');

function runExecutiveOrchestrator({ timeoutMs = 90000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      // The DAILY step records one executive cycle decision per day. The
      // Mission Control / server.js dashboard view is read-only (never
      // records) and is served by mission_control_api.py 'executive_orchestrator'.
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'executive_orchestrator.py')], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل executive_orchestrator: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة executive_orchestrator (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        const priorities = result.PRIORITIES || {};
        const machine = result.DECISION_STATE_MACHINE || {};
        const queue = result.WORK_QUEUE || {};
        finish({
          ok: true,
          top_opportunity: priorities.TOP_OPPORTUNITY,
          top_arm: priorities.TOP_REVENUE_ARM,
          top_human_gate: priorities.TOP_HUMAN_GATE ? (priorities.TOP_HUMAN_GATE.action || priorities.TOP_HUMAN_GATE.arm || '') : '',
          work_queue_total: queue.total || 0,
          transitions_recorded: machine.recorded_events || 0,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج executive_orchestrator: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailyExecutiveOrchestrator(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EXEC_ORCHESTRATOR_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تشغيل Executive Orchestrator اليومي بالفعل (${today})` };
  }
  try {
    fs.mkdirSync(path.dirname(EXEC_ORCHESTRATOR_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EXEC_ORCHESTRATOR_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only.
  }
  const result = await runExecutiveOrchestrator();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'orchestrated', detail: `TOP فرصة ${result.top_opportunity}, TOP ذراع ${result.top_arm}, قائمة عمل ${result.work_queue_total}` };
}

// ── GOLDEN HUNTER AUTO-REFRESH (Autonomous Enterprise Directive 2026-08-15,
// gap closure #1) ──
// DISCOVER->RE-RANK feed. golden_opportunities.json only refreshes on a new
// GOLDEN catch; when it passes the 24h freshness window huntGolden() skips
// forever and discovery stalls. This runs the real, safe
// force_refresh_golden_opportunities() (re-ranks the same real niches, fresh
// generated_at, never fabricates) once per calendar day so the bridge never
// starves. Same marker pattern as every other daily step.
const GOLDEN_REFRESH_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.golden_hunter_refresh_daily_marker');

function runGoldenHunterRefresh({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'golden_hunter_refresh'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل golden_hunter_refresh: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة golden_hunter_refresh (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        const after = result.after || {};
        finish({ ok: true, status: after.status, age_hours: after.age_hours, count: after.count, generated_at: after.generated_at });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج golden_hunter_refresh: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

// ── PERSISTENT TIER-1 TASK QUEUE (2026-12-16) ──
// factory_change_queue.py is a durable, append-only queue with idempotency
// keys, bounded retries/backoff and verified artifacts, and
// scripts/autonomy_loop_test.py proves restart recovery end to end. The gap was
// that nothing drained it. This step enqueues the day's safe evidence tasks
// (idempotent per UTC day) and executes at most two whitelisted TIER_1 actions.
// The whitelist is read-only/report only: this path cannot publish, spend,
// contact anyone or change any platform, whatever the env says.
const TIER1_QUEUE_SCRIPT = path.join(FACTORY_DIR, 'scripts', 'tier1_queue_tick.py');

function runTier1Queue({ timeoutMs = 2 * 60 * 1000, pythonPath, queuePath, limit = 2 } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      const env = queuePath
        ? { ...process.env, GF_FACTORY_CHANGE_QUEUE_PATH: queuePath }
        : process.env;
      python = spawn(pythonPath || detectPythonForHunter(),
        [TIER1_QUEUE_SCRIPT, '--once', '--limit', String(limit)], { cwd: FACTORY_DIR, env });
    } catch (err) {
      resolve({ ok: false, detail: `could not start tier1_queue_tick: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `tier1_queue_tick timed out (${timeoutMs / 1000}s)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const line = output.trim().split(/\r?\n/).filter(Boolean).pop();
        const result = JSON.parse(line);
        finish({
          ok: result.action !== 'failed',
          action: result.action || 'none',
          detail: result.detail || '',
          executed: result.executed || [],
          queue: result.queue || {},
        });
      } catch (e) {
        const tail = errOut.trim().split(/\r?\n/).map(l => l.trim()).filter(l => l.length).slice(-2).join(' ').slice(0, 200);
        finish({ ok: false, detail: `could not parse tier1_queue_tick output: ${e.message}${tail ? ` | stderr: ${tail}` : ''}` });
      }
    });
    python.stdin.end();
  });
}

async function maybeRunDailyGoldenRefresh(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(GOLDEN_REFRESH_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تحديث Golden Hunter اليومي بالفعل (${today})` };
  }
  // Advance marker BEFORE the run (same protection as the other daily steps).
  try {
    fs.mkdirSync(path.dirname(GOLDEN_REFRESH_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(GOLDEN_REFRESH_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only.
  }
  const result = await runGoldenHunterRefresh();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'refreshed', detail: `Golden Hunter أُعيد ترتيبه (الحالة ${result.status}, ${result.count} فرصة)` };
}

// ── SEO DISTRIBUTION (Autonomous Enterprise Master Plan Task 2, 2026-08-15) ──
// The only distribution channel READY today (zero-cost, no external approval).
// Publishes honest, problem-first SEO pages to the customer site from real
// portfolio opportunities. Idempotent; read-only for real ledgers; never
// contacts a platform. Same once-per-calendar-day marker pattern as every
// other daily step here.
const SEO_DISTRIBUTION_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.seo_distribution_daily_marker');

function runSeoDistribution({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'seo_distribution.py')], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل seo_distribution.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة seo_distribution (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (typeof result.published_count !== 'number') {
          finish({ ok: false, detail: 'استجابة غير متوقعة من seo_distribution' });
          return;
        }
        finish({ ok: true, count: result.published_count, pages: result.published_count });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج seo_distribution: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeRunDailySeoDistribution(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(SEO_DISTRIBUTION_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم نشر صفحات SEO اليومية بالفعل (${today})` };
  }
  // Advance marker BEFORE the run (same protection as evidence audit / CEO
  // loop): a timeout must never re-trigger the step every tick.
  try {
    fs.mkdirSync(path.dirname(SEO_DISTRIBUTION_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(SEO_DISTRIBUTION_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    // Best effort only.
  }
  const result = await runSeoDistribution();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  return { action: 'generated', detail: `تم تحديث ${result.count} صفحة SEO حقيقية من بيانات الفرص الفعلية` };
}

// ── AUTONOMOUS COMPANY EVOLUTION ENGINE — DAILY INTAKE/SIMULATE/DECIDE ──
// Runs mission_control_api.py's evolution_queue_daily_cycle: real
// proposals get pulled into the Evolution Queue, simulated, and decided
// (routed to AWAITING_FOUNDER_APPROVAL) — never approved, rejected, or
// marked implemented automatically. This is the one concrete code
// enforcement of the founder's explicit "human-gated always" choice for
// Execute, not just a policy note — approve/reject/mark-implemented stay
// exclusively founder-triggered Mission Control actions. Gated to once
// per calendar day via a plain marker file: run_daily_cycle() is
// naturally idempotent (it only ever touches newly-intake proposals,
// per evolution_queue.py's own contract), but there's no real value in
// spawning a Python subprocess every ~10-minute tick when nothing new
// can exist that fast.
const EVOLUTION_QUEUE_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.evolution_queue_daily_marker');

function runEvolutionQueueDailyCycle({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'evolution_queue_daily_cycle'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة evolution_queue_daily_cycle (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من evolution_queue_daily_cycle' });
          return;
        }
        finish({ ok: true, added_count: result.added_count, processed: result.processed });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج evolution_queue_daily_cycle: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeGenerateDailyEvolutionQueueIntake(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EVOLUTION_QUEUE_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet -- first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تحديث طابور التطوّر اليوم بالفعل (${today})` };
  }
  const result = await runEvolutionQueueDailyCycle();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(EVOLUTION_QUEUE_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EVOLUTION_QUEUE_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة طابور التطوّر: ${err.message}` };
  }
  return { action: 'processed', detail: `تمت معالجة ${result.added_count} اقتراح جديد في طابور التطوّر (${result.processed.join(', ') || 'لا شيء'})` };
}

// Autonomous Evolution Engine directive, Round 2 (2026-07-30): "continuously
// measures whether every implemented evolution actually improved" X — the
// real automatic Measure path. Read-only against every decision field
// (approve/reject/mark-implemented stay exclusively founder-triggered);
// only ever appends a dated entry to an IMPLEMENTED record's own
// outcome_measurements. Same once-per-calendar-day gate as the intake
// cycle above — nothing here can produce a meaningfully different real
// reading faster than that.
const EVOLUTION_OUTCOME_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.evolution_outcome_daily_marker');

function runEvolutionOutcomeMeasurementCycle({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'evolution_outcome_daily_cycle'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة evolution_outcome_daily_cycle (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من evolution_outcome_daily_cycle' });
          return;
        }
        finish({ ok: true, measured_count: result.measured_count, measured: result.measured, skipped: result.skipped });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج evolution_outcome_daily_cycle: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeMeasureEvolutionOutcomes(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(EVOLUTION_OUTCOME_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم قياس نتائج التطوّر اليوم بالفعل (${today})` };
  }
  const result = await runEvolutionOutcomeMeasurementCycle();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(EVOLUTION_OUTCOME_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(EVOLUTION_OUTCOME_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة قياس نتائج التطوّر: ${err.message}` };
  }
  return { action: 'processed', detail: `تم قياس ${result.measured_count} مقترح مُنفَّذ (${result.measured.join(', ') || 'لا شيء'})` };
}

// Final Executive Directive (2026-07-29): "maintain institutional
// knowledge" — knowledge_graph.build_graph() has zero prior callers in
// this tick (confirmed via direct grep before adding this). Pure,
// read-only rebuild from already-real data (decisions.jsonl/market_
// intelligence_analyses.jsonl/sales_ledger.jsonl/ai_cost_log.jsonl),
// persisted via knowledge_graph.build.save_snapshot() (already existed,
// never called until now) — no side effects on any decision, production,
// or publish state. Same once-per-calendar-day gate as the report
// engines above.
const KNOWLEDGE_GRAPH_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.knowledge_graph_daily_marker');

function runKnowledgeGraphDailySnapshot({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'knowledge_graph_daily_snapshot'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة knowledge_graph_daily_snapshot (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من knowledge_graph_daily_snapshot' });
          return;
        }
        finish({ ok: true, node_count: result.node_count, edge_count: result.edge_count });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج knowledge_graph_daily_snapshot: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeGenerateDailyKnowledgeGraph(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(KNOWLEDGE_GRAPH_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم تحديث خريطة المعرفة اليوم بالفعل (${today})` };
  }
  const result = await runKnowledgeGraphDailySnapshot();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(KNOWLEDGE_GRAPH_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(KNOWLEDGE_GRAPH_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة خريطة المعرفة: ${err.message}` };
  }
  return { action: 'generated', detail: `تم بناء خريطة المعرفة (${result.node_count} عقدة، ${result.edge_count} رابط)` };
}

// Final Executive Directive (2026-07-29): "create business blueprints" —
// autonomous_business_builder.generate_pending_business_blueprints() was
// built earlier the same day with zero automatic wiring (ACTION_REGISTRY-
// only until now). Read-only/no-execution (a blueprint is pure analysis,
// never a publish or spend) — safe to add to the tick without touching
// any of the 4 Founder-protected gates. Capped at a small real batch per
// call (each blueprint costs ~16s real compute) and diffed against
// data/generated_business_blueprints.jsonl inside the Python call itself
// — this wrapper only needs its own once-per-calendar-day gate so a
// ~10-minute tick doesn't re-spawn Python for a cheap, already-empty diff.
const BUSINESS_BLUEPRINT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.business_blueprint_daily_marker');

function runGeneratePendingBusinessBlueprints({ timeoutMs = 120000, pythonPath, limit = 2 } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'generate_pending_business_blueprints', JSON.stringify({ limit })], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة generate_pending_business_blueprints (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من generate_pending_business_blueprints' });
          return;
        }
        finish({ ok: true, generated: result.generated, remaining_pending: result.remaining_pending });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج generate_pending_business_blueprints: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeGenerateBusinessBlueprintsForNewAcceptedDecisions(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(BUSINESS_BLUEPRINT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم توليد مخططات الأعمال اليوم بالفعل (${today})` };
  }
  const result = await runGeneratePendingBusinessBlueprints();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(BUSINESS_BLUEPRINT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(BUSINESS_BLUEPRINT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة مخططات الأعمال: ${err.message}` };
  }
  const generatedNiches = (result.generated || []).map(g => g.niche).join(', ') || 'لا شيء';
  return { action: 'generated', detail: `تم توليد ${(result.generated || []).length} مخطط أعمال جديد (${generatedNiches}) — المتبقي: ${result.remaining_pending}` };
}

// ── COMMERCIAL EXECUTION ENGINE v1 (ADR-180, 2026-08-06) ──
// Exact mirror of the Business Blueprint auto-generation pattern above:
// every real ACCEPTED decision without an already-recorded real
// commercial launch kit gets one, up to a small real batch per call
// (each kit costs one real Groq call, generate_pending_commercial_kits()
// itself dedups against data/generated_commercial_kits.jsonl) — this
// wrapper only needs its own once-per-calendar-day gate so a
// ~10-minute tick doesn't re-spawn Python for a cheap, already-empty diff.
const COMMERCIAL_KIT_DAILY_MARKER = path.join(FACTORY_DIR, 'data', '.commercial_kit_daily_marker');

function runGeneratePendingCommercialKits({ timeoutMs = 120000, pythonPath, limit = 2 } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'generate_pending_commercial_kits', JSON.stringify({ limit })], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة generate_pending_commercial_kits (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من generate_pending_commercial_kits' });
          return;
        }
        finish({ ok: true, generated: result.generated, remaining_pending: result.remaining_pending });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج generate_pending_commercial_kits: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

async function maybeGenerateCommercialKitsForNewAcceptedDecisions(now = new Date()) {
  const today = isoDate(now);
  let lastRun = null;
  try {
    lastRun = fs.readFileSync(COMMERCIAL_KIT_DAILY_MARKER, 'utf8').trim();
  } catch (_) { /* no marker yet — first run */ }
  if (lastRun === today) {
    return { action: 'none', detail: `تم توليد حزم تسويق تجارية اليوم بالفعل (${today})` };
  }
  const result = await runGeneratePendingCommercialKits();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  try {
    fs.mkdirSync(path.dirname(COMMERCIAL_KIT_DAILY_MARKER), { recursive: true });
    fs.writeFileSync(COMMERCIAL_KIT_DAILY_MARKER, today, 'utf8');
  } catch (err) {
    return { action: 'failed', detail: `فشل حفظ علامة حزم التسويق: ${err.message}` };
  }
  const generatedNiches = (result.generated || []).map(g => g.niche).join(', ') || 'لا شيء';
  return { action: 'generated', detail: `تم توليد ${(result.generated || []).length} حزمة تسويق تجارية جديدة (${generatedNiches}) — المتبقي: ${result.remaining_pending}` };
}

// ── PADDLE CHECKOUT READINESS NOTIFICATION (CEO Directive, 2026-08-06) ──
// A real, already-built, already-tested function
// (scripts/check_paddle_checkout_status.py::check_and_notify_all()) that
// re-checks Paddle's real account-onboarding status live and sends a
// real Telegram message the moment checkout_ready flips true — existed
// since ADR-085/086 but was never wired into the automatic tick, so
// nobody was actually notified without someone remembering to re-run it
// by hand. Runs every tick (not daily-gated), same "closest thing to
// real-time a scheduler-less factory can offer" reasoning as the
// resilience monitor immediately below: this is the one real external
// gate blocking first revenue, so minimizing detection latency directly
// serves time-to-first-dollar. Safe to run every ~10 minutes — the
// underlying function is a lightweight read + is already idempotent
// (already_notified guards against ever re-sending).
function runCheckPaddleCheckoutStatus({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'scripts', 'check_paddle_checkout_status.py'), '--json'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل check_paddle_checkout_status.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة check_paddle_checkout_status.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ ok: false, detail: result.error || 'فشل غير محدَّد من check_paddle_checkout_status.py' });
          return;
        }
        finish({
          ok: true,
          totalProducts: result.total_products,
          newlyReady: result.newly_ready,
          liveProbeDisabled: result.live_probe_disabled === true,
        });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج check_paddle_checkout_status.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.write('{}');
    python.stdin.end();
  });
}

async function maybeNotifyPaddleCheckoutReady() {
  const result = await runCheckPaddleCheckoutStatus();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  if (result.newlyReady > 0) {
    return { action: 'notified', detail: `Paddle checkout أصبح جاهزاً فعلاً لـ ${result.newlyReady} منتج حقيقي — تم إرسال تنبيه Telegram حقيقي` };
  }
  if (result.liveProbeDisabled) {
    // 2026-10-22: the probe creates a real Paddle transaction, so it is off
    // unless PADDLE_CHECKOUT_LIVE_PROBE=1. Do not report "still blocked".
    return { action: 'none', detail: 'فحص Paddle الحي معطَّل (لا إنشاء معاملات) — حالة checkout غير مفحوصة' };
  }
  return { action: 'none', detail: `لا يزال Paddle checkout غير مفعَّل (${result.totalProducts} منتج حقيقي مفحوص) — لا تنبيه جديد` };
}

// ── FREELANCER GRANT RESUME (Founder Order, 2026-10-01) ──
// Runs every tick, not daily-gated: the single remaining Founder exception
// (one-time Freelancer OAuth grant) should resume in one tick, not "whenever
// someone next looks." Spawns freelancer_resume.py --once, which is a clean
// no-op (exit 0, {"token_present": false}) until the grant exists, and only
// then walks validate → verify → idempotency → submit → verify → record.
// This step never sees the token (only TOKEN_PRESENT true/false in output),
// never spends, never bypasses platform security.
function runFreelancerGrantResume({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'freelancer_resume.py'), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل freelancer_resume.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة freelancer_resume.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        finish({ ok: true, token_present: !!result.token_present, action: result.action || 'none' });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج freelancer_resume.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.end();
  });
}

async function maybeResumeFreelancerGrant() {
  const result = await runFreelancerGrantResume();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  if (!result.token_present) {
    return { action: 'none', detail: 'منحة Freelancer OAuth غير موجودة بعد — الاستثناء الوحيد المتبقي (فحص نظيف، بلا فشل)' };
  }
  return { action: result.action, detail: `تم رصد منحة Freelancer — إجراء الاستئناف: ${result.action}` };
}

function runFreelancerStateMonitor({ timeoutMs = 150000, // 2026-11-05: measured ~62s (network bound, 0.4s CPU); 60s killed it twice a day
   pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'freelancer_monitor.py'), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل freelancer_monitor.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة freelancer_monitor.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        finish({ ok: true, checked: result.checked, changes: result.changes || [], action: result.action || 'silent' });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج freelancer_monitor.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.end();
  });
}

// ── DEMAND SENSING (2026-10-23) ──
// Once a day: real questions from Stack Exchange and Ask HN, delivered to
// POST /api/trends so they pass the same quality, safety and commercial-intent
// gates as a Google Trends item (lib/demand_sensing.js). Read-only sources,
// no account, no key. Runs before the product chain so it has today's input.
async function runDemandSensingStep({ timeoutMs = 4 * 60 * 1000 } = {}) {
  try {
    const { runDemandSensing } = require('./lib/demand_sensing');
    const post = async (items) => {
      const ac = new AbortController();
      const t = setTimeout(() => ac.abort(), timeoutMs);
      try {
        const r = await fetch(`${DASHBOARD_URL}/api/trends`, { method: 'POST', signal: ac.signal,
          headers: { 'Content-Type': 'application/json', ...internalAuthHeaders() }, body: JSON.stringify(items) });
        if (!r.ok) throw new Error(`/api/trends HTTP ${r.status}`);
        return await r.json();
      } finally {
        clearTimeout(t);
      }
    };
    const r = await runDemandSensing({ post });
    return { action: r.action, detail: r.detail };
  } catch (err) {
    return { action: 'failed', detail: `demand sensing error: ${String(err && err.message || err).slice(0, 200)}` };
  }
}

// ── SITE PUBLISHING + INDEXNOW (2026-10-23, founder authorization) ──
// scripts/auto_publish_site.py pushes to origin/main only when every pending
// commit touches site pages alone and the site tests pass (code still needs a
// reviewed manual push); scripts/indexnow_auto.py then tells search engines
// about published pages that changed, gated by GF_ALLOW_SEARCH_PING, which
// allows search pings and nothing else. Both print one JSON line.
function runOnceScript(script, { timeoutMs = 6 * 60 * 1000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'scripts', script), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `could not start ${script}: ${err.message}` });
      return;
    }
    let output = '', errOutput = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `${script} timed out (${timeoutMs / 1000}s)` });
    }, timeoutMs);
    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOutput += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const r = JSON.parse(output.trim().split(/\r?\n/).pop());
        finish({ action: r.action || 'none', detail: r.detail || '' });
      } catch (e) {
        const tail = errOutput.trim().split('\n').filter(Boolean).slice(-2).join(' ').slice(0, 200);
        finish({ action: 'failed', detail: `could not parse ${script} output: ${e.message}${tail ? ` | stderr: ${tail}` : ''}` });
      }
    });
    python.stdin.end();
  });
}

// Same contract as runOnceScript, for the repo's Node-side maintenance
// scripts: they print one JSON line and take no --once flag. Nothing about
// them may throw into the tick -- a failure is reported like any other step.
function runNodeScript(script, { timeoutMs = 2 * 60 * 1000, scriptPath } = {}) {
  return new Promise((resolve) => {
    let child;
    try {
      child = spawn(process.execPath, [scriptPath || path.join(FACTORY_DIR, 'scripts', script)], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `could not start ${script}: ${err.message}` });
      return;
    }
    let output = '', errOutput = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { child.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `${script} timed out (${timeoutMs / 1000}s)` });
    }, timeoutMs);
    child.stdout.on('data', d => { output += d.toString(); });
    child.stderr.on('data', d => { errOutput += d.toString(); });
    child.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    child.on('close', () => {
      try {
        const r = JSON.parse(output.trim().split(/\r?\n/).filter(Boolean).pop());
        const c = r.counts || {};
        const gap = c.missing_media ? ` -- ${c.missing_media} published product(s) have no storefront cover (run scripts/backfill_public_media.py)` : '';
        finish({ action: 'ok', detail: `${c.returned} of ${c.published_total} published products in customer_site/catalog.json${gap}` });
      } catch (e) {
        const tail = errOutput.trim().split('\n').filter(Boolean).slice(-2).join(' ').slice(0, 200);
        finish({ action: 'failed', detail: `could not parse ${script} output: ${e.message}${tail ? ` | stderr: ${tail}` : ''}` });
      }
    });
    child.stdin.end();
  });
}

// ── AGENT PRODUCT CHAIN (2026-10-23) ──// Once a day, after Sensing: today's commercial trends -> scout -> qa ->
// finance -> design -> builder -> publisher -> a proposal in
// drafts/agent_packages/ for founder review (lib/daily_product_chain.js).
// The distribute step is protected and stays blocked without live-publish
// authorization. Bounded: one finished run per day, at most 3 failed tries,
// a 5-minute cap per tick; any error is reported, never thrown into the tick.
let agentChainGroq = null;
async function runAgentProductChain({ timeoutMs = 5 * 60 * 1000 } = {}) {
  if (isProductFrozen()) {
    return { action: 'skipped', detail: 'new products frozen (GF_FREEZE_NEW_PRODUCTS=true)' };
  }
  try {
    const { runDailyProductChain } = require('./lib/daily_product_chain');
    const key = process.env.GROQ_KEY || process.env.GROQ_API_KEY;
    if (key && !agentChainGroq) {
      const Groq = require('groq-sdk');
      agentChainGroq = new Groq({ apiKey: key });
    }
    let timer;
    const timeout = new Promise((resolve) => {
      timer = setTimeout(() => resolve({ action: 'failed', detail: `agent product chain exceeded ${timeoutMs / 1000}s` }), timeoutMs);
    });
    const r = await Promise.race([runDailyProductChain({ client: agentChainGroq }), timeout]);
    clearTimeout(timer);
    return { action: r.action, detail: r.detail };
  } catch (err) {
    return { action: 'failed', detail: `agent product chain error: ${String(err && err.message || err).slice(0, 200)}` };
  }
}

// ── SENSING CATCH-UP (2026-10-23) ──
// Openclaw_Sensing_Engine runs once a day (07:00 UTC) and the host loses its
// network most mornings; a run that fails with a network error loses that
// day's trends. scripts/n8n_sensing_catchup.py --once re-runs it through the
// workflow's own authenticated webhook only after a network-class failure
// today, once the network is back, at most twice a day. No n8n config change.
function runSensingCatchup({ timeoutMs = 90000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'scripts', 'n8n_sensing_catchup.py'), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `تعذّر تشغيل n8n_sensing_catchup.py: ${err.message}` });
      return;
    }
    let output = '', errOutput = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `انتهت مهلة n8n_sensing_catchup.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);
    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOutput += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const r = JSON.parse(output.trim());
        finish({ action: r.action || 'none', detail: r.detail || '' });
      } catch (e) {
        const tail = errOutput.trim().split('\n').filter(Boolean).slice(-2).join(' ').slice(0, 200);
        finish({ action: 'failed', detail: `فشل تحليل ناتج n8n_sensing_catchup.py: ${e.message}${tail ? ` | stderr: ${tail}` : ''}` });
      }
    });
    python.stdin.end();
  });
}

async function maybeMonitorFreelancerStates() {
  const result = await runFreelancerStateMonitor();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  if (!result.changes || result.changes.length === 0) {
    return { action: 'none', detail: `حالات Freelancer مستقرة (${result.checked} مشاريع مفحوصة) — صمت` };
  }
  return { action: 'changed', detail: `تغيّرات حالة: ${JSON.stringify(result.changes).slice(0, 300)}` };
}

function runArmStatusWatch({ timeoutMs = 60000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'arm_status_watch.py'), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل arm_status_watch.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة arm_status_watch.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        finish({ ok: true, checked: result.checked, changes: result.changes || {}, action: result.action || 'silent' });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج arm_status_watch.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.end();
  });
}

async function maybeWatchArmStatus() {
  const result = await runArmStatusWatch();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  if (!result.changes || Object.keys(result.changes).length === 0) {
    return { action: 'none', detail: `حالات الأذرع مستقرة (${result.checked} مفحوصة) — صمت` };
  }
  return { action: 'changed', detail: `تغيّر جاهزية الأذرع: ${JSON.stringify(result.changes).slice(0, 300)}` };
}

function runQueuedXPost({ timeoutMs = 90000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'x_queue.py'), '--once'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ ok: false, detail: `تعذّر تشغيل x_queue.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ ok: false, detail: `انتهت مهلة x_queue.py (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ ok: false, detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        finish({ ok: true, checked: result.checked, action: result.action || 'silent' });
      } catch (e) {
        finish({ ok: false, detail: `فشل تحليل ناتج x_queue.py: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });

    python.stdin.end();
  });
}

async function maybeSendQueuedXPost() {
  const result = await runQueuedXPost();
  if (!result.ok) {
    return { action: 'failed', detail: result.detail };
  }
  if (result.action === 'sent') {
    return { action: 'sent', detail: 'تم نشر منشور X المُعدّ عبر الموزع (حماية + دفتر enforced)' };
  }
  return { action: 'none', detail: `منشور X: ${result.action} — صمت/انتظار` };
}

// ── CONTINUOUS TRUST & RESILIENCE MONITORING ──
// resilience_monitor.py's assess_resilience() + record_incidents_for_
// findings() in one call (mission_control_api.py's resilience_monitor_
// tick). Runs every tick, unlike the daily-gated reports above — see
// the call site's own comment for why "every tick" is the honest
// definition of "real-time" here.

// Enterprise Operations Center (ADR-155, 2026-07-31): pure, side-effect-
// free extraction of "which of this tick's real recorded incidents are
// actually new, high-value alerts worth a Telegram push" -- filters to
// event:'opened' only (a 'resolved' event is good news, not an alert)
// and formats each into buildCriticalErrorMessage()'s expected string
// shape. Extracted as its own function so this real filtering logic is
// unit-testable without spawning a real Python subprocess.
function newIncidentTelegramReasons(recordedIncidents) {
  return (recordedIncidents || [])
    .filter(inc => inc && inc.event === 'opened')
    .map(inc => `${inc.area}: ${inc.detail}`);
}

function runResilienceMonitorTick({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'resilience_monitor_tick'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `انتهت مهلة resilience_monitor_tick (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ action: 'failed', detail: result.error || 'فشل غير محدَّد من resilience_monitor_tick' });
          return;
        }
        // Enterprise Operations Center (ADR-155, 2026-07-31): "executive
        // notifications, only high-value alerts, no spam." Reuses two
        // already-real pieces verbatim -- resilience_monitor.py's own
        // real severity gate (only critical/emergency ever reaches
        // recorded_incidents) and dedup (an already-open incident is
        // never re-recorded, so this fires once per real new incident,
        // not once per tick) -- and telegramDirect's existing send path
        // + buildCriticalErrorMessage() convention. No new notification
        // infrastructure.
        const reasons = newIncidentTelegramReasons(result.recorded_incidents);
        if (reasons.length > 0) {
          telegramDirect.sendTelegramMessage(telegramDirect.buildCriticalErrorMessage(reasons)).catch(() => {});
        }
        finish({
          action: 'assessed',
          detail: `resilience_score=${result.resilience_score}, تنبيهات نشطة=${result.active_alert_count}, حوادث جديدة مُسجَّلة=${result.recorded_incidents.length}`,
        });
      } catch (e) {
        finish({ action: 'failed', detail: `فشل تحليل ناتج resilience_monitor_tick: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

// ── GF-OPS DAILY OPERATIONS CONTROL ──
// Cycle 97 (2026-10-17): the founder chose factory_loop.js -- not n8n -- as
// the host for the GF-OPS read-only ops checks. Direct verification found
// n8n 2.x disables the Execute Command node by default (NODES_EXCLUDE
// defaults to ['n8n-nodes-base.executeCommand','n8n-nodes-base.localFileTrigger']
// in @n8n/config/dist/configs/nodes.config.js), so a shell-executing n8n
// workflow cannot run without a global security relaxation -- which the
// directive explicitly forbids taking as a shortcut. This step spawns the
// real read-only Python probe bundle instead, using the same subprocess +
// once-per-calendar-day pattern as every other daily report above. gf_ops
// performs zero marketplace writes, zero publishes and zero purchases; it
// only reads public/own state and writes its own dated record.
function runOpsDailyControl({ timeoutMs = 120000, pythonPath, args, notify } = {}) {
  const spawnArgs = args || ['-m', 'gf_ops.ops_daily_control'];
  const sendAlert = notify || ((msg) => telegramDirect.sendTelegramMessage(msg));
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), spawnArgs, { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `تعذّر تشغيل gf_ops.ops_daily_control: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `انتهت مهلة ops_daily_control (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        const overall = result.overall || 'UNKNOWN';
        if (overall === 'FAIL' || overall === 'BLOCKED') {
          const reasons = (result.findings || []).map(f => `${f.area}: ${f.detail}`);
          if (reasons.length > 0) {
            try { Promise.resolve(sendAlert(telegramDirect.buildCriticalErrorMessage(reasons))).catch(() => {}); } catch (_) { /* notification must never break the tick */ }
          }
        }
        finish({ action: 'assessed', detail: `overall=${overall}, labels=${JSON.stringify(result.labels || {})}` });
      } catch (e) {
        finish({ action: 'failed', detail: `فشل تحليل ناتج ops_daily_control: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

function opsDailyRecordPath(now) {
  return path.join(FACTORY_DIR, 'data', 'ops_daily', `${isoDate(now)}.json`);
}

async function maybeRunDailyOpsControl(now = new Date()) {
  const datedPath = opsDailyRecordPath(now);
  if (fs.existsSync(datedPath)) {
    // 2026-11-06: a record written while the host's network was down (website/gumroad "unreachable") is refreshed,
    // up to 3 times, 2h apart. Real findings never trigger this. See lib/ops_retry.js.
    try {
      const { shouldRerunOpsRecord } = require('./lib/ops_retry');
      const counterPath = `${datedPath}.reruns`;
      let rerunsDone = 0;
      try { rerunsDone = parseInt(fs.readFileSync(counterPath, 'utf8'), 10) || 0; } catch (_) { /* none yet */ }
      const record = JSON.parse(fs.readFileSync(datedPath, 'utf8'));
      const decision = shouldRerunOpsRecord(record, { recordMtimeMs: fs.statSync(datedPath).mtimeMs, nowMs: now.getTime(), rerunsDone });
      if (decision.rerun) {
        fs.writeFileSync(counterPath, String(rerunsDone + 1));
        const r = await runOpsDailyControl();
        return { ...r, detail: `إعادة فحص ${rerunsDone + 1}/3 (فشل شبكي عابر): ${r.detail || ''}` };
      }
    } catch (_) { /* a broken record must not break the tick: fall through to the normal skip */ }
    return { action: 'none', detail: `سجل عمليات اليوم موجود بالفعل: ${path.basename(datedPath)}` };
  }
  return runOpsDailyControl();
}

// ── CUSTOMER PAYMENT STATUS CHECK ──
// Revenue Mode directive (2026-07-31): "check-customer-payments" (Customer
// Platform Round 3, 2026-07-29) has existed as a real, tested, ACTION_
// REGISTRY-only manual trigger since it shipped -- "the one-click-away
// manual trigger until real payment completion is wired to a webhook" per
// its own server.js comment. No webhook exists yet (would need a public
// endpoint + Paddle-side configuration, out of scope here), but wiring the
// existing real function into the tick removes the *human* step: the
// instant a real customer's Paddle transaction completes, the next tick
// (not the next time someone remembers to click a button) confirms it,
// generates the real invoice, and fires the founder Telegram notification
// that already lives inside check_payment_status() itself -- zero new
// notification code needed here. Runs every tick, not daily-gated, same
// as resilience_monitor above: payment confirmation latency directly
// affects real customer experience once real revenue exists, unlike the
// daily reports where a once-a-day cadence is genuinely sufficient.
function runPaymentStatusCheckTick({ timeoutMs = 30000, pythonPath } = {}) {
  return new Promise((resolve) => {
    let python;
    try {
      python = spawn(pythonPath || detectPythonForHunter(), [path.join(FACTORY_DIR, 'mission_control_api.py'), 'check_customer_payments'], { cwd: FACTORY_DIR });
    } catch (err) {
      resolve({ action: 'failed', detail: `تعذّر تشغيل mission_control_api.py: ${err.message}` });
      return;
    }

    let output = '', errOut = '', settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      try { python.kill(); } catch (_) { /* best effort */ }
      finish({ action: 'failed', detail: `انتهت مهلة check_customer_payments (${timeoutMs / 1000} ثانية)` });
    }, timeoutMs);

    python.stdout.on('data', d => { output += d.toString(); });
    python.stderr.on('data', d => { errOut += d.toString(); });
    python.on('error', (err) => finish({ action: 'failed', detail: err.message }));
    python.on('close', () => {
      try {
        const result = JSON.parse(output.trim());
        if (!result.success) {
          finish({ action: 'failed', detail: result.error || 'فشل غير محدَّد من check_customer_payments' });
          return;
        }
        const paidCount = (result.checked || []).filter(c => c.already_paid).length;
        finish({
          action: 'checked',
          detail: `تم فحص ${result.checked_count || 0} طلب بانتظار الدفع، ${paidCount} دفعة حقيقية مؤكَّدة الآن`,
        });
      } catch (e) {
        finish({ action: 'failed', detail: `فشل تحليل ناتج check_customer_payments: ${e.message}${errOut ? ' — ' + errOut.slice(0, 200) : ''}` });
      }
    });
  });
}

// ── SELF-AWARENESS ──
// CONSTITUTION.md §20. self_awareness.js is a plain Node module — required
// directly (no subprocess needed, unlike market_hunter.py). Gated to once
// per calendar day: the growth comparison itself is day-over-day, so
// running it more often than daily produces the same "same as an hour ago"
// result and just wastes a health round-trip.
async function maybeRunSelfAwareness(now = new Date()) {
  const today = isoDate(now);
  const history = selfAwareness.readGrowthLog();
  const lastDate = history.length ? history[history.length - 1].date : null;
  if (lastDate === today) {
    return { action: 'none', detail: `تم تقييم الوعي الذاتي اليوم بالفعل (${today})` };
  }
  try {
    const assessment = await selfAwareness.runDailyAwareness(now);
    return { action: 'assessed', detail: assessment.verdict };
  } catch (err) {
    return { action: 'failed', detail: `فشل تقييم الوعي الذاتي: ${err.message}` };
  }
}

// ── WEEKLY REPORT ──
// "Every Sunday at 00:00" is the nominal trigger, but a 10-minute-tick loop
// can't guarantee it's alive at that exact instant (restarts, maintenance).
// So the actual rule implemented is: "on any tick that falls on a Sunday, if
// this week's report file doesn't exist yet, generate it" — this covers the
// literal Sunday-at-midnight case (the first tick after 00:00 will do it)
// while also self-healing if the process happened to be down exactly then,
// rather than silently skipping that week's report forever.
function isoDate(d) { return d.toISOString().slice(0, 10); }

function weekReportPath(now) {
  return path.join(REPORTS_DIR, `WEEK_${isoDate(now)}.md`);
}

function booksProducedSince(sinceMs) {
  if (!fs.existsSync(BOOKS_DIR)) return [];
  // Recover real titles for Scout-generated books from scout_runs.log where
  // possible; anything else (manually generated books) falls back to a
  // title derived from its filename — the only identifier guaranteed to
  // exist for every book regardless of how it was produced.
  const titleByFile = {};
  for (const e of readScoutLog()) {
    if (e.context === 'success' && e.brief && e.book && e.book.file) {
      titleByFile[e.book.file] = e.brief.title;
    }
  }
  const files = fs.readdirSync(BOOKS_DIR).filter(f => f.toLowerCase().endsWith('.pdf'));
  const recent = [];
  for (const f of files) {
    let mtimeMs;
    try { mtimeMs = fs.statSync(path.join(BOOKS_DIR, f)).mtimeMs; } catch (_) { continue; }
    if (mtimeMs >= sinceMs) {
      const title = titleByFile[f] || f.replace(/\.pdf$/i, '').replace(/_/g, ' ');
      recent.push({ file: f, title });
    }
  }
  return recent;
}

function revenueSince(sinceMs) {
  const empty = { totalKDP: 0, totalEtsy: 0, totalGumroad: 0, total: 0, count: 0 };
  if (!fs.existsSync(FINANCE_FILE)) return empty;
  let data;
  try {
    data = JSON.parse(fs.readFileSync(FINANCE_FILE, 'utf8'));
  } catch (err) {
    return { ...empty, note: `finance_data.json فاسد وقت إعداد التقرير: ${err.message}` };
  }
  const sales = Array.isArray(data.sales) ? data.sales : [];
  const recentSales = sales.filter(s => {
    const t = Date.parse(s.date);
    return Number.isFinite(t) && t >= sinceMs;
  });
  const sum = (platform) => recentSales.filter(s => s.platform === platform).reduce((a, s) => a + (Number(s.amount) || 0), 0);
  return {
    totalKDP: sum('KDP'),
    totalEtsy: sum('Etsy'),
    totalGumroad: sum('Gumroad'),
    total: recentSales.reduce((a, s) => a + (Number(s.amount) || 0), 0),
    count: recentSales.length,
  };
}

function healingActionsSince(sinceMs) {
  if (!fs.existsSync(LOOP_LOG)) return { totalTicks: 0, actions: [] };
  const lines = fs.readFileSync(LOOP_LOG, 'utf8').split('\n').filter(Boolean);
  const recentTicks = [];
  const actions = [];
  for (const line of lines) {
    let entry;
    try { entry = JSON.parse(line); } catch (_) { continue; }
    const t = Date.parse(entry.timestamp);
    if (!Number.isFinite(t) || t < sinceMs) continue;
    recentTicks.push(entry);
    for (const a of (entry.actions || [])) {
      if (a.action && a.action !== 'none') {
        actions.push({ timestamp: entry.timestamp, step: a.step, action: a.action, detail: a.detail });
      }
    }
  }
  return { totalTicks: recentTicks.length, actions };
}

function readOpportunities() {
  if (!fs.existsSync(OPPORTUNITIES_FILE)) return null; // honestly absent, not invented
  try {
    const text = fs.readFileSync(OPPORTUNITIES_FILE, 'utf8').trim();
    return text || null;
  } catch (_) {
    return null;
  }
}

function buildRecommendations({ health, books, revenue, healing }) {
  const recs = [];
  if (health.status && health.status !== 'healthy') {
    recs.push(`حالة المصنع الحالية "${health.status}" — راجع /health لمعرفة أي مكون متعطّل قبل الأسبوع القادم.`);
  }
  if (books.length === 0) {
    recs.push('لم يُنتَج أي كتاب هذا الأسبوع — تحقّق من عمل Scout ومن استجابة Groq (قد تكون هناك قيود معدّل/rate limit).');
  } else if (books.length < 3) {
    recs.push(`إنتاج منخفض هذا الأسبوع (${books.length} كتاب فقط) — فكّر بزيادة وتيرة تشغيل Scout.`);
  }
  if (revenue.total === 0) {
    recs.push('لا إيرادات مسجَّلة هذا الأسبوع — تذكَّر تسجيل المبيعات عبر Dashboard، أو راجع استراتيجية النشر/التسعير.');
  }
  const healedCount = healing.actions.filter(a => a.action === 'healed').length;
  const failedCount = healing.actions.filter(a => a.action === 'failed').length;
  const warningCount = healing.actions.filter(a => a.action === 'warning').length;
  if (failedCount > 0) {
    recs.push(`فشلت ${failedCount} محاولة إصلاح ذاتي هذا الأسبوع — راجع factory_loop.log لمعرفة التفاصيل.`);
  }
  if (warningCount > 2) {
    recs.push(`n8n كان غير متاح بشكل متكرر (${warningCount} مرة) هذا الأسبوع — تحقّق من استقرار خدمة n8n.`);
  }
  if (healedCount > 0 && failedCount === 0) {
    recs.push(`نجحت كل محاولات الإصلاح الذاتي (${healedCount}) — النظام يعمل كما هو مصمَّم.`);
  }
  if (!recs.length) {
    recs.push('لا توصيات خاصة — الأسبوع كان مستقراً.');
  }
  return recs;
}

function updateFactoryStatusWithReport(dateStr, reportFilename, stats) {
  // FACTORY_STATUS.md belongs to the Knowledge Base task ([7]) — this only
  // appends a row to it and never creates or restructures the file, so a
  // missing FACTORY_STATUS.md is left alone rather than reinvented here.
  if (!fs.existsSync(FACTORY_STATUS_FILE)) return;
  try {
    let content = fs.readFileSync(FACTORY_STATUS_FILE, 'utf8');
    const row = `| ${dateStr} | ${stats.books} | $${stats.revenue.toFixed(2)} | ${stats.healed} | [${reportFilename}](./reports/${reportFilename}) |`;
    const sectionMarker = '## 5. Weekly Reports';
    // A row for this exact date may already exist (e.g. --force re-running
    // the same day's report) — replace it in place instead of duplicating.
    const existingRowRe = new RegExp(`^\\|\\s*${dateStr}\\s*\\|.*\\|\\s*$`, 'm');

    if (content.includes(sectionMarker)) {
      if (existingRowRe.test(content)) {
        content = content.replace(existingRowRe, row);
      } else {
        const headerRe = /(\|\s*التاريخ\s*\|[^\n]*\|\s*\n\|[-\s|]+\|\s*\n)/;
        content = headerRe.test(content)
          ? content.replace(headerRe, `$1${row}\n`)
          : content.trimEnd() + `\n${row}\n`;
      }
    } else {
      content = content.trimEnd() + `\n\n${sectionMarker}\n\n` +
        'تقارير أسبوعية تلقائية من `factory_loop.js` (Task [10]) — صف جديد يُضاف تلقائياً بعد كل تقرير.\n\n' +
        '| التاريخ | كتب | إيرادات | إصلاحات ذاتية | التقرير |\n' +
        '|---|---|---|---|---|\n' +
        `${row}\n`;
    }
    fs.writeFileSync(FACTORY_STATUS_FILE, content, 'utf8');
  } catch (err) {
    appendLoopLog({ diagnosis: { status: 'loop_error' }, actions: [{ step: 'update_factory_status', action: 'error', detail: err.message }] });
  }
}

async function generateWeeklyReport(diagnosis, now, { pythonPath } = {}) {
  const sinceMs = now.getTime() - WEEK_MS;
  const health = diagnosis.reachable ? diagnosis.health : { status: 'unreachable', error: diagnosis.error };

  const books = booksProducedSince(sinceMs);
  const revenue = revenueSince(sinceMs);
  const healing = healingActionsSince(sinceMs);
  const opportunities = readOpportunities();
  const recommendations = buildRecommendations({ health, books, revenue, healing });
  const executiveReport = await runExportExecutiveReport({ pythonPath });

  const dateStr = isoDate(now);
  const lines = [];
  lines.push('# تقرير Galaxy Forge الأسبوعي');
  lines.push('');
  lines.push(`**تاريخ التقرير:** ${dateStr}`);
  lines.push(`**الفترة المشمولة:** آخر 7 أيام (منذ ${isoDate(new Date(sinceMs))})`);
  lines.push('');
  lines.push('## 1. حالة المصنع');
  lines.push(`**الحالة العامة:** ${health.status}`);
  if (health.checks) {
    for (const [name, c] of Object.entries(health.checks)) {
      lines.push(`- **${name}**: ${c.ok ? '✅' : '❌'} ${c.detail}`);
    }
  } else if (health.error) {
    lines.push(`- تعذّر الوصول للسيرفر وقت إعداد التقرير: ${health.error}`);
  }
  lines.push('');
  lines.push('## 2. الكتب المُنتَجة هذا الأسبوع');
  lines.push(`**العدد:** ${books.length}`);
  if (books.length) {
    for (const b of books) lines.push(`- ${b.title} (\`${b.file}\`)`);
  } else {
    lines.push('- لا يوجد كتب جديدة هذا الأسبوع.');
  }
  lines.push('');
  lines.push('## 3. الفرص المكتشَفة');
  lines.push(opportunities || 'لا يوجد ملف `OPPORTUNITIES.md` بعد — لا فرص مسجَّلة للعرض.');
  lines.push('');
  lines.push('## 4. الإيرادات هذا الأسبوع');
  lines.push(`- **KDP:** $${revenue.totalKDP.toFixed(2)}`);
  lines.push(`- **Etsy:** $${revenue.totalEtsy.toFixed(2)}`);
  lines.push(`- **Gumroad:** $${revenue.totalGumroad.toFixed(2)}`);
  lines.push(`- **الإجمالي:** $${revenue.total.toFixed(2)} (${revenue.count} عملية بيع)`);
  if (revenue.note) lines.push(`- ⚠️ ${revenue.note}`);
  lines.push('');
  lines.push('## 5. إجراءات الإصلاح الذاتي');
  lines.push(`- عدد دورات factory_loop المسجَّلة هذا الأسبوع: ${healing.totalTicks}`);
  if (healing.actions.length) {
    for (const a of healing.actions) {
      lines.push(`- [${a.timestamp}] ${a.step}: **${a.action}** — ${a.detail}`);
    }
  } else {
    lines.push('- لا إجراءات إصلاح ذاتي مسجَّلة هذا الأسبوع (كل شيء كان سليماً أو الحلقة لم تعمل).');
  }
  lines.push('');
  lines.push('## 6. توصيات الأسبوع القادم');
  for (const r of recommendations) lines.push(`- ${r}`);
  lines.push('');
  lines.push('## 7. التقرير التنفيذي الموحّد (Executive / Strategic / Validation / Revenue)');
  if (executiveReport.ok) {
    lines.push(executiveReport.markdown);
  } else {
    lines.push(`- ⚠️ تعذّر إنشاء التقرير التنفيذي الموحّد هذا الأسبوع: ${executiveReport.detail}`);
  }
  lines.push('');

  const content = lines.join('\n');

  fs.mkdirSync(REPORTS_DIR, { recursive: true });
  const datedPath = weekReportPath(now);
  fs.writeFileSync(datedPath, content, 'utf8');
  fs.writeFileSync(WEEKLY_REPORT_STABLE, content, 'utf8'); // stable "latest" pointer

  updateFactoryStatusWithReport(dateStr, path.basename(datedPath), {
    books: books.length,
    revenue: revenue.total,
    healed: healing.actions.filter(a => a.action === 'healed').length,
  });

  return { datedPath, stablePath: WEEKLY_REPORT_STABLE };
}

async function maybeGenerateWeeklyReport(diagnosis, now = new Date()) {
  if (now.getDay() !== 0) {
    return { action: 'none', detail: 'ليس يوم الأحد — لا تقرير أسبوعي في هذه الدورة' };
  }
  const datedPath = weekReportPath(now);
  if (fs.existsSync(datedPath)) {
    return { action: 'none', detail: `تقرير هذا الأسبوع موجود بالفعل: ${path.basename(datedPath)}` };
  }
  try {
    const { datedPath: p } = await generateWeeklyReport(diagnosis, now);
    return { action: 'generated', detail: `تم إنشاء التقرير الأسبوعي: ${path.basename(p)}` };
  } catch (err) {
    return { action: 'failed', detail: `فشل إنشاء التقرير الأسبوعي: ${err.message}` };
  }
}

// ── ONE TICK ──
// Operational Resilience Architecture §3/§4 (Phase A, 2026-07-18): marks
// the named step as in-flight in data/factory_state.json before it runs.
// This is the missing persisted "how far did the tick get" signal —
// tickRunning (safeTick, below) is in-memory only and loses this on a
// crash. Best-effort (factory_state's own functions never throw) — a
// disk error here must never affect the real tick.
function markStep(step) {
  factoryState.setCurrentTask('golden_hunter_tick', step);
}

// 2026-10-30: ticks overlapped around 00:10-00:45 UTC (the daily steps run
// together) but no step recorded how long it took. Each actions.push() in
// runTick() follows its own step, so stamping every pushed action with the
// time since the previous push (or since the list was created) gives that
// step's duration without touching the 65 call sites. elapsed_ms is added
// only when the action does not carry its own.
function timedActions(now = Date.now) {
  const list = [];
  let last = now();
  list.push = function push(...items) {
    const t = now();
    for (const it of items) {
      if (it && typeof it === 'object' && it.elapsed_ms === undefined) it.elapsed_ms = t - last;
    }
    last = t;
    return Array.prototype.push.apply(this, items);
  };
  return list;
}

// Unified Recovery System §3 (2026-07-18): replays every currently-due
// retry. `telegram_notify:*` entries carry enough stored context
// (payload/webhookUrl/envVarName) to be genuinely resent — a failed
// replay re-enqueues itself with an incremented attempt via
// notifyN8nProductionEvent()'s own existing enqueueRetry call, so the
// backoff schedule keeps escalating rather than resetting.
//
// `arm_publish:*`/`groq_generation` entries have no stored replay
// context yet in this pass — genuinely replaying a specific publish or
// regeneration needs the original product/request captured too, a
// real, separate follow-up (documented in DISASTER_RECOVERY_PLAN.md's
// Unified Recovery System section) rather than something guessed at
// here. They are still counted and reported via retry_queue_status —
// never silently dropped from view, just not auto-replayed yet.
// Renders a queued n8n event payload as compact plain text for the
// direct-Bot-API fallback below. Generic over payload shape (event +
// optional reason/task/timestamp) — no per-event builders, no invented
// fields; only keys actually present are rendered.
function formatRetryPayloadForDirectSend(payload) {
  const p = payload || {};
  const lines = ['🏭 حدث مصنع (إعادة محاولة تلقائية):', '', `الحدث: ${p.event || 'unknown'}`];
  if (p.reason) lines.push(`السبب: ${p.reason}`);
  if (p.current_task) lines.push(`المهمة الحالية: ${p.current_task}`);
  if (p.generated_at) lines.push(`الوقت: ${p.generated_at}`);
  return lines.join('\n');
}

function isRetryableNotificationPayload(payload) {
  if (!payload || typeof payload !== 'object') return false;
  if (payload.event === 'golden_opportunity_accepted') {
    return Number.isFinite(payload.opportunity_score);
  }
  return true;
}

async function processPendingRetries({ sentPath = GOLDEN_ALERTS_SENT_FILE } = {}) {
  // Audit closure (2026-08-15): dedupe the live queue BEFORE processing. The
  // enqueueRetry() dedup prevents new duplicates, but entries enqueued before
  // that fix (the real 4x arm_publish:gumroad:PROD-20260806T230644 dupes) must
  // be collapsed on sight too. Keep the newest entry per task key.
  dedupePendingRetries();

  const beforeCount = factoryState.loadState().pending_retries.length;
  const due = factoryState.dueRetries();
  let replayed = 0;

  for (const retry of due) {
    if (retry.task.startsWith('telegram_notify:') && retry.context && retry.context.payload
        && !isRetryableNotificationPayload(retry.context.payload)) {
      factoryState.clearRetry(retry.task);
      appendRecoveryAction({
        event_type: 'invalid_retry_dropped',
        component: retry.task,
        error: 'non-numeric opportunity_score; a null/100 alert must not be replayed',
        retry: retry.attempt || 1,
        fallback: 'dropped',
        recoverable: false,
        status: 'DROPPED',
        queued_at: retry.queued_at,
        timestamp: new Date().toISOString(),
      });
      continue;
    }
    // Never replay a golden alert that already reached the founder: the
    // persistent ledger is authoritative across days and restarts. This
    // closes the loop where a queued retry re-sends an old "null/100" or a
    // duplicate opportunity after the live gate was fixed.
    if (retry.task.startsWith('telegram_notify:') && retry.context && retry.context.payload
        && retry.context.payload.event === 'golden_opportunity_accepted'
        && goldenAlertAlreadySent(retry.context.payload.niche, {
          score: retry.context.payload.opportunity_score,
          opportunity_id: retry.context.payload.opportunity_id,
        }, sentPath)) {
      factoryState.clearRetry(retry.task);
      appendRecoveryAction({
        event_type: 'duplicate_retry_dropped',
        component: retry.task,
        error: 'opportunity already alerted (persistent ledger)',
        retry: retry.attempt || 1,
        fallback: 'dropped',
        recoverable: false,
        status: 'DROPPED',
        queued_at: retry.queued_at,
        timestamp: new Date().toISOString(),
      });
      continue;
    }
    if (retry.task.startsWith('telegram_notify:') && retry.context && retry.context.payload) {
      factoryState.clearRetry(retry.task);
      // Called via the module object (not the destructured const above)
      // so a test can mock it directly -- see tests/test_process_pending_retries.js.
      const result = await n8nNotify.notifyN8nProductionEvent(retry.context.payload, {
        webhookUrl: retry.context.webhookUrl,
        envVarName: retry.context.envVarName,
        attempt: (retry.attempt || 1) + 1,
      }).catch(() => null);
      if (result && result.success) {
        if (retry.context.payload.event === 'golden_opportunity_accepted') {
          recordGoldenAlertSent(retry.context.payload.niche,
            { score: retry.context.payload.opportunity_score, opportunity_id: retry.context.payload.opportunity_id }, sentPath);
        }
        replayed++;
        continue;
      }
      // Direct-Bot-API fallback (existing telegramDirect module, no new
      // infra): n8n is frequently down while the Bot API is reachable, and
      // the entry above only ever replays via the n8n webhook. Fall back
      // ONLY on transport failure (unreachable/DNS/timeout — n8n provably
      // received nothing, so no duplicate is possible). An HTTP error
      // status means n8n is alive and may have processed the event, so it
      // is left queued exactly as before. A failed n8n attempt already
      // re-enqueued a fresh entry inside notifyN8nProductionEvent, so a
      // successful direct send clears again to leave the queue clean.
      const transportFailed = !result || (result.success === false && result.error && !result.status);
      if (transportFailed && retry.context.payload) {
        const direct = await telegramDirect.sendTelegramMessage(
          formatRetryPayloadForDirectSend(retry.context.payload)).catch(() => null);
        if (direct && direct.sent) {
          factoryState.clearRetry(retry.task);
          if (retry.context.payload.event === 'golden_opportunity_accepted') {
            recordGoldenAlertSent(retry.context.payload.niche,
              { score: retry.context.payload.opportunity_score, opportunity_id: retry.context.payload.opportunity_id }, sentPath);
          }
          replayed++;
        }
      }
    }
  }

  const stillPending = factoryState.loadState().pending_retries;
  // Only notify when the queue's size actually changed since before this
  // pass — a queue that stays at a constant size across many ticks (e.g.
  // one entry with no replay context yet) must never spam the founder
  // every ~10 minutes.
  if (stillPending.length !== beforeCount) {
    notifyFactoryRecoveryEvent(buildRetryQueueStatusPayload(stillPending)).catch(() => {});
  }
  return { processed: due.length, replayed, still_pending: stillPending.length };
}

// Queue hygiene (Audit closure 2026-08-15): the enqueueRetry() dedup prevents
// new duplicates, but entries enqueued before that fix (the real 4x
// arm_publish:gumroad:PROD-20260806T230644 dupes) must be collapsed on sight
// too. Keep the newest entry per task key.
function dedupePendingRetries() {
  try {
    const state = factoryState.loadState();
    const pending = state.pending_retries || [];
    if (pending.length < 2) return 0;
    const newestByTask = new Map();
    for (const retry of pending) {
      const existing = newestByTask.get(retry.task);
      const newerQueued = Date.parse(retry.queued_at || '');
      const existingQueued = existing ? Date.parse(existing.queued_at || '') : -Infinity;
      if (!existing || Number.isNaN(newerQueued) || newerQueued >= existingQueued) {
        newestByTask.set(retry.task, retry);
      }
    }
    const deduped = Array.from(newestByTask.values());
    const removed = pending.length - deduped.length;
    if (removed > 0) {
      state.pending_retries = deduped;
      factoryState.saveState(state);
    }
    return removed;
  } catch (err) {
    console.error('[factory_loop] dedupePendingRetries failed:', err.message);
    return 0;
  }
}

// Stale-job recovery (CTO+COO audit closure 2026-08-15, Phase 11): arm_publish
// and groq_generation retries carry no replay context and are never replayed
// (dangerous publish = human gate, by design). That meant they accumulated in
// pending_retries forever, silently filling the queue. This expires entries
// past RETRY_STALE_TTL_MS that the processor cannot and must not replay, and
// archives each to data/recovery_actions.jsonl so the decision is auditable.
const RETRY_STALE_TTL_MS = 7 * 24 * 60 * 60 * 1000; // 7 days

function isUnreplayableRetry(task) {
  return task.startsWith('arm_publish:') || task.startsWith('groq_generation');
}

async function expireStaleRetries() {
  const state = factoryState.loadState();
  const pending = state.pending_retries || [];
  const now = Date.now();
  let expired = 0;
  for (const retry of pending) {
    if (!isUnreplayableRetry(retry.task)) continue;
    const queued = Date.parse(retry.queued_at || '');
    if (Number.isNaN(queued)) continue;
    if (now - queued >= RETRY_STALE_TTL_MS) {
      factoryState.clearRetry(retry.task);
      appendRecoveryAction({
        event_type: 'stale_retry_expired',
        component: retry.task,
        error: retry.last_error || 'no replay context; unreplayable by design',
        retry: retry.attempt || 1,
        fallback: 'expired',
        recoverable: false,
        status: 'EXPIRED',
        queued_at: retry.queued_at,
        timestamp: new Date(now).toISOString(),
      });
      expired++;
    }
  }
  return { expired };
}

function appendRecoveryAction(record) {
  try {
    const dir = path.join(FACTORY_DIR, 'data');
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(path.join(dir, 'recovery_actions.jsonl'), JSON.stringify(record) + '\n', 'utf8');
  } catch (err) {
    console.error('[factory_loop] appendRecoveryAction failed:', err.message);
  }
}

async function runTick() {
  markStep('process_retries');
  await processPendingRetries();
  await expireStaleRetries();

  markStep('diagnose');
  const diagnosis = await diagnose();
  const actions = timedActions();
  setLowDiskState(lowDiskState(diagnosis.reachable && diagnosis.health ? diagnosis.health.checks : null));
  if (lowDisk.active) {
    actions.push({ step: 'low_disk_mode', action: 'active',
      detail: `${lowDisk.free_gb}GB حرة — توليد الكتب/الأغلفة موقوف، السجلات والمراقبة مستمرة` });
  }

  if (diagnosis.reachable) {
    // Global Trust & Resilience Layer, Round 1 (2026-07-29): a real
    // health snapshot every tick (cheap append, unlike the daily-gated
    // reports below) -- this factory's own health-trend history, so
    // detectHealthDegradation() (lib/health_trend.js) has real readings
    // to compare instead of only ever seeing the current instant.
    markStep('health_snapshot');
    healthTrend.recordHealthSnapshot(diagnosis.health.status);

    markStep('heal_finance');
    actions.push({ step: 'heal_finance', ...healFinance(diagnosis.health) });

    markStep('heal_books_empty');
    const healBooksResult = await healEmptyBooks(true);
    const { distribution: healBooksDistribution, ...healBooksAction } = healBooksResult;
    actions.push({ step: 'heal_books_empty', ...healBooksAction });
    if (healBooksDistribution) {
      actions.push({ step: 'distribute', ...formatDistributionAction(healBooksDistribution) });
    }

    actions.push({ step: 'heal_n8n', ...healN8n(diagnosis.health) });
    markStep('n8n_watchdog');
    actions.push({ step: 'n8n_watchdog', ...(await runN8nWatchdog()) });
    markStep('sensing_catchup');
    actions.push({ step: 'sensing_catchup', ...(await runSensingCatchup()) });

    markStep('demand_sensing');
    actions.push({ step: 'demand_sensing', ...(await runDemandSensingStep()) });
    markStep('agent_product_chain');
    actions.push({ step: 'agent_product_chain', ...(await runAgentProductChain()) });
    // 2026-11-06: research-only Scout->QA run once a day while production is frozen (keeps the agents' KPIs alive; publishes nothing).
    markStep('research_chain_daily');
    actions.push({ step: 'research_chain_daily', ...(await runOnceScript('research_chain_daily.py', { timeoutMs: 6 * 60 * 1000 })) });

    markStep('site_publish');
    actions.push({ step: 'site_publish', ...(await runOnceScript('auto_publish_site.py', { timeoutMs: 20 * 60 * 1000 })) });
    markStep('indexnow');
    actions.push({ step: 'indexnow', ...(await runOnceScript('indexnow_auto.py')) });
    // 2026-11-06: nightly regression gate over the curated critical tests (gates, publishers, monitors, digest): a change
    // that breaks them shows up the same day. At most once a day, ~40 s. scripts/factory_regression.py
    // 2026-11-06: local-only snapshot of source files git does not track (never pushed). scripts/untracked_source_snapshot.py
    markStep('untracked_source_snapshot');
    actions.push({ step: 'untracked_source_snapshot', ...(await runOnceScript('untracked_source_snapshot.py', { timeoutMs: 4 * 60 * 1000 })) });
    markStep('factory_regression');
    actions.push({ step: 'factory_regression', ...(await runOnceScript('factory_regression.py', { timeoutMs: 8 * 60 * 1000 })) });
    // 2026-11-06: storefront health guard (corrupted text, price-0 listings, test titles, duplicates, missing covers):
    // one read-only list call a day, report in data/listing_health.json. See listing_health.py.
    markStep('listing_health');
    actions.push({ step: 'listing_health', ...(await runOnceScript('listing_health_daily.py', { timeoutMs: 4 * 60 * 1000 })) });
    // 2026-10-23: daily product-registry rebuild + listing page checks (read-only).
    markStep('product_registry');
    const registryResult = await runOnceScript('registry_daily.py', { timeoutMs: 15 * 60 * 1000 });
    actions.push({ step: 'product_registry', ...registryResult });
    // 2026-11-20: the two operational failures of this week -- 24 pins scheduled in
    // the past, and a Gumroad session 11 days old nobody noticed -- were invisible
    // until someone opened a file by hand. This step reads local state only (no
    // token, no .env, no listing write) and names the one command that clears each
    // blocker, so the human decision left is approve/reject, not diagnostics.
    markStep('publish_readiness');
    actions.push({ step: 'publish_readiness', ...(await runOnceScript('publish_readiness_daily.py', { timeoutMs: 3 * 60 * 1000 })) });
    // Same reasoning for the pin queue: it is now safe to run unattended. The start
    // date defaults to today (the fixed past default was what produced 24 rejections),
    // and a submitted pin is recognised by offer id, so a re-plan cannot post twice.
    // fetch stays on: without the board lookup every pin would be BLOCKED_NO_BOARD.
    markStep('pinterest_queue');
    actions.push({ step: 'pinterest_queue', ...(await runOnceScript('pinterest_queue.py', { timeoutMs: 8 * 60 * 1000 })) });
    // 2026-10-29: daily read-only exposure reading (Telegraph getViews, Gumroad
    // sales). Eight experiments were RUNNING with no reading for 20 days.
    markStep('distribution_metrics');
    actions.push({ step: 'distribution_metrics', ...(await runOnceScript('distribution_metrics_daily.py', { timeoutMs: 5 * 60 * 1000 })) });
    // 2026-10-30: research arm upkeep. One GET of the USPTO fee schedule per
    // day, compared code by code with the published dataset release; a
    // change is reported (action "changed"), never written into the release.
    markStep('uspto_fee_monitor');
    actions.push({ step: 'uspto_fee_monitor', ...(await runOnceScript('uspto_fee_monitor_daily.py', { timeoutMs: 2 * 60 * 1000 })) });
    // 2026-10-30: children's YouTube channel. Uploads an episode only when its
    // preflight passes (verification, subtitles, rights, metadata, a founder
    // approval bound to the exact file, credentials) and the write gate allows
    // it (GF_ALLOW_KIDS_VIDEO_UPLOAD or FACTORY_LIVE_PUBLISH); at most one per tick.
    // 2026-10-30: once a day, dry-run every command FOUNDER_ACTIONS.md asks the
    // founder to run (publish, listing repairs, kids preflight, accessibility
    // repair, analytics install, inquiry queue); failures reach the decision queue.
    markStep('founder_actions_selfcheck');
    actions.push({ step: 'founder_actions_selfcheck', ...(await runOnceScript('founder_actions_selfcheck.py', { timeoutMs: 10 * 60 * 1000 })) });
    // 2026-10-31: once a day, gzip copies of the git-ignored business records
    // (approvals, inquiries, interest, tickets, upload ledgers) into
    // data/_backups/local-<date>/, restore-checked; secrets never copied.
    markStep('local_data_backup');
    actions.push({ step: 'local_data_backup', ...(await runOnceScript('backup_local_data.py', { timeoutMs: 5 * 60 * 1000 })) });
    // 2026-10-31: once a day, read-only protection check (live-write switch,
    // secrets in tracked files, paid files in the public repo, backup restores,
    // disk space, withdrawn listings still live); failures reach the decision queue.
    markStep('company_protection_check');
    actions.push({ step: 'company_protection_check', ...(await runOnceScript('company_protection_check.py', { timeoutMs: 5 * 60 * 1000 })) });
    markStep('kids_youtube_publish');
    actions.push({ step: 'kids_youtube_publish', ...(await runOnceScript('kids_youtube_publish_daily.py', { timeoutMs: 20 * 60 * 1000 })) });
    // 2026-10-29: tool pages for newly published products (site_publish sends
    // them on the next tick). Batch-15 pages had waited five days for a hand run.
    markStep('tool_pages');
    actions.push({ step: 'tool_pages', ...(await runOnceScript('tool_pages_daily.py', { timeoutMs: 6 * 60 * 1000 })) });
    // 2026-10-29: publish founder-approved products when Gumroad's 24-hour window
    // has room. Off unless GF_AUTO_PUBLISH_APPROVED=true; the publisher's own
    // approval, revision, price and auth checks still decide every product.
    markStep('publish_approved');
    actions.push({ step: 'publish_approved', ...(await runOnceScript('publish_approved_daily.py', { timeoutMs: 30 * 60 * 1000 })) });
    // 2026-11-06: a listing created live whose cover step failed (the cover file was not on the public site yet) is repaired here,
    // cover only, with the standard safeguards. scripts/attach_pending_covers.py
    markStep('attach_pending_covers');
    actions.push({ step: 'attach_pending_covers', ...(await runOnceScript('attach_pending_covers.py', { timeoutMs: 5 * 60 * 1000 })) });
    // 2026-11-05: once a day, read-only check of every automatic stage
    // (scripts/autonomy_selfcheck.py); a stage that was OK and stopped raises an
    // alert (Telegram, or the local fallback ledger when no chat id is set).
    markStep('autonomy_daily');
    actions.push({ step: 'autonomy_daily', ...(await runOnceScript('autonomy_daily.py', { timeoutMs: 3 * 60 * 1000 })) });
    // 2026-11-06: one Arabic digest a day to the founder's Telegram (measured data only), from 07:00 UTC, retried when
    // the host's network is down, at most 4 times a day. scripts/founder_digest.py
    markStep('founder_digest');
    actions.push({ step: 'founder_digest', ...(await runOnceScript('founder_digest.py', { timeoutMs: 3 * 60 * 1000 })) });
    // 2026-12-09: drain alerts both paths rejected on an earlier tick (see
    // notifyFactoryRecoveryEvent). Fire-and-forget by design: a retry that throws
    // must not fail the tick, and an empty queue is a no-op.
    markStep('founder_alert_retry');
    try {
      const flushed = await pendingFounderAlerts.flush((p) => founderAlert.sendFounderAlert(p, {
        n8nOptions: { webhookUrl: N8N_TELEGRAM_WEBHOOK_URL, envVarName: 'N8N_TELEGRAM_WEBHOOK_URL' },
      }));
      if (flushed.tried) {
        appendLoopLog({
          diagnosis: { status: 'founder_alert' },
          actions: [{ step: 'founder_alert_retry', ...flushed }],
        });
      }
      actions.push({ step: 'founder_alert_retry', action: flushed.tried ? 'retried' : 'none', ...flushed });
    } catch (err) {
      actions.push({ step: 'founder_alert_retry', action: 'failed', detail: `${err && err.name ? err.name : 'Error'}: ${String(err && err.message ? err.message : err).slice(0, 200)}` });
    }
    // 2026-11-05: looks for the founder's one-time pairing code (scripts/telegram_bind.py --issue);
    // binds the chat that sent it. No code issued or already bound: a no-op.
    markStep('telegram_bind');
    actions.push({ step: 'telegram_bind', ...(await runOnceScript('telegram_bind.py', { timeoutMs: 60 * 1000 })) });
    // 2026-10-29: weekly GET-only audit of what each live listing delivers
    // (the dashboard's delivery truth went stale after 8 days of hand runs).
    markStep('delivery_audit');
    actions.push({ step: 'delivery_audit', ...(await runOnceScript('delivery_audit_weekly.py', { timeoutMs: 25 * 60 * 1000 })) });
    // customer_site/catalog.json is the only catalog GitHub Pages serves, and
    // nothing regenerated it after the registry it is derived from -- a product
    // published after the last manual export stayed invisible on the storefront
    // (real gap found 2026-10-28: no caller of scripts/export_public_catalog.js
    // existed anywhere in the repo). Rebuild it only on a tick that actually
    // rebuilt the registry, so a normal tick never rewrites the snapshot.
    if (registryResult.action !== 'none' && registryResult.action !== 'failed') {
      markStep('public_catalog');
      actions.push({ step: 'public_catalog', ...(await runNodeScript('export_public_catalog.js')) });
    }

    markStep('sales_poll');
    actions.push({ step: 'sales_poll', ...(await pollSales(true)) });

    markStep('hunt');
    const huntResult = await hunt(true);
    const { distribution: huntDistribution, ...huntAction } = huntResult;
    actions.push({ step: 'hunt', ...huntAction });
    if (huntDistribution) {
      actions.push({ step: 'distribute', ...formatDistributionAction(huntDistribution) });
    }

    // 2026-11-06: translate real signals (pool headlines, sensing trends, market evidence) into digital-product candidates for the hunter below;
    // at most every 4 h, ~1 model call per signal. golden_hunter/digital_discovery.py
    markStep('digital_discovery');
    actions.push({ step: 'digital_discovery', ...(await runOnceScript('digital_discovery_daily.py', { timeoutMs: 8 * 60 * 1000 })) });
    // 2026-11-07: hourly read-only snapshot of the visit counter (GoatCounter) for the Founder Dashboard; UNKNOWN until the founder
    // creates the counter and a read-only API token. Demand signals only, never added to verified revenue. galaxy_analytics.py
    markStep('analytics_snapshot');
    actions.push({ step: 'analytics_snapshot', ...(await runOnceScript('analytics_snapshot.py', { timeoutMs: 2 * 60 * 1000 })) });
    // 2026-11-08 (founder: the factory works periodically in the agent's absence): the local doctor round every 6 h, one Telegram message
    // only when the set of agent-owned problems changes. data/doctor_round_latest.json. scripts/doctor_round_periodic.py
    markStep('doctor_round_periodic');
    actions.push({ step: 'doctor_round_periodic', ...(await runOnceScript('doctor_round_periodic.py', { timeoutMs: 6 * 60 * 1000 })) });
    markStep('golden_hunter_bridge');
    const goldenResult = await huntGolden(true);
    const { distribution: goldenDistribution, ...goldenAction } = goldenResult;
    actions.push({ step: 'golden_hunter_bridge', ...goldenAction });
    if (goldenDistribution) {
      actions.push({ step: 'distribute', ...formatDistributionAction(goldenDistribution) });
    }
  } else {
    actions.push({
      step: 'diagnose',
      action: 'failed',
      detail: `تعذّر الوصول لـ ${DASHBOARD_URL}/health: ${diagnosis.error} — تخطي HEAL/HUNT هذه الدورة`,
    });
  }

  // Persistent Tier-1 task queue (2026-12-16): factory_change_queue.py is a
  // durable, append-only queue with idempotency keys, bounded retries/backoff
  // and verified artifacts, and scripts/autonomy_loop_test.py proves restart
  // recovery end to end. The gap was that nothing drained it. This step runs
  // once per tick, at most two whitelisted TIER_1 actions, and enqueues the
  // day's safe evidence tasks idempotently. The whitelist in
  // factory_change_queue.py is local read-only/report only: this path cannot
  // publish, spend, contact anyone or change any platform. Runs regardless of
  // dashboard reachability because every task is a local file read.
  markStep('tier1_queue');
  const tier1Queue = await runTier1Queue({ timeoutMs: 8 * 60 * 1000 });
  actions.push({ step: 'tier1_queue', ...(tier1Queue.ok ? tier1Queue : { action: 'failed', detail: tier1Queue.detail }) });

  // Runs regardless of reachability — every data source it needs (books/,
  // finance_data.json, factory_loop.log, OPPORTUNITIES.md) is a direct
  // filesystem read; only the health section degrades to "unreachable" if
  // the dashboard happened to be down at the time.
  markStep('weekly_report');
  actions.push({ step: 'weekly_report', ...(await maybeGenerateWeeklyReport(diagnosis)) });

  // EOS Phase 2, Autonomous Recommendations (2026-07-19): same
  // once-per-calendar-day pattern as Golden Hunter's own
  // maybeRunMarketHunter() below — a standalone local Python call, runs
  // regardless of dashboard reachability.
  markStep('evolution_report');
  actions.push({ step: 'evolution_report', ...(await maybeGenerateDailyEvolutionReport()) });

  // Company Evolution Protocol V1 (ADR-173, 2026-08-05): the directive's
  // own "monthly" cadence -- once-per-calendar-month gate, same file-
  // existence technique as every daily/weekly report above, just a wider
  // window. Runs regardless of dashboard reachability, same as
  // evolution_report immediately above.
  markStep('galaxy_evolution_report');
  actions.push({ step: 'galaxy_evolution_report', ...(await maybeGenerateMonthlyGalaxyEvolutionReport()) });

  // Galaxy Forge Executive Constitution (ADR-177, 2026-08-06): the
  // directive's own "quarterly architecture review" and "annual
  // strategic review" cadences -- genuinely new gates, same
  // once-per-calendar-window technique widened further.
  markStep('architecture_review_quarterly');
  actions.push({ step: 'architecture_review_quarterly', ...(await maybeGenerateQuarterlyArchitectureReview()) });
  markStep('annual_strategic_review');
  actions.push({ step: 'annual_strategic_review', ...(await maybeGenerateAnnualStrategicReview()) });

  // Executive Intelligence Core, Round 1 (2026-07-29): same once-per-
  // calendar-day pattern as evolution_report immediately above -- these
  // two report engines already had the real render_markdown()/dispatch
  // shape, just never had the daily tick wiring evolution_report/
  // self_awareness already do.
  markStep('ai_doctor_report');
  actions.push({ step: 'ai_doctor_report', ...(await maybeGenerateDailyAiDoctorReport()) });

  markStep('department_health_report');
  actions.push({ step: 'department_health_report', ...(await maybeGenerateDailyDepartmentHealthReport()) });

  // Strategic Intelligence Core (2026-07-29): same once-per-calendar-day
  // pattern as the two report engines immediately above — a strategic-
  // level report (Executive Brief), not a per-tick monitor like
  // resilience_monitor below.
  markStep('executive_brief');
  actions.push({ step: 'executive_brief', ...(await maybeGenerateDailyExecutiveBrief()) });

  // Golden Hunter — Daily Commission Opportunity Scan (ADR-234, 2026-08-08):
  // same once-per-calendar-day pattern as the report engines around it.
  // Read-only discover/verify/score/compare/recommend -- never contacts a
  // prospect, never bypasses CEO approval.
  markStep('commission_opportunity_scan');
  actions.push({ step: 'commission_opportunity_scan', ...(await maybeRunDailyCommissionOpportunityScan()) });

  // Affiliate Arm daily health + material-event notify (activation, 2026-09-26).
  markStep('affiliate_daily_tick');
  actions.push({ step: 'affiliate_daily_tick', ...(await maybeRunDailyAffiliateTick()) });

  // Autonomous Company Evolution Engine, Round 4 (2026-07-29): same
  // once-per-calendar-day pattern as the two report engines immediately
  // above — intake/simulate/decide only, never approve/reject/mark-
  // implemented (those stay exclusively founder-triggered).
  markStep('evolution_queue_intake');
  actions.push({ step: 'evolution_queue_intake', ...(await maybeGenerateDailyEvolutionQueueIntake()) });

  // Autonomous Evolution Engine directive, Round 2 (2026-07-30): the real
  // automatic Measure path — never approves/rejects/marks-implemented,
  // only appends a dated measurement to an already-IMPLEMENTED record.
  markStep('evolution_outcome_measurement');
  actions.push({ step: 'evolution_outcome_measurement', ...(await maybeMeasureEvolutionOutcomes()) });

  // Executive Brain (ADR-144, 2026-07-30): runs last among the daily
  // report/measurement steps above so it arbitrates over today's freshest
  // evolution-queue/outcome state. Same once-per-calendar-day pattern —
  // never approves/rejects/publishes/reallocates anything, only appends
  // a recommendation to the permanent ledger.
  markStep('executive_directive');
  actions.push({ step: 'executive_directive', ...(await maybeGenerateDailyExecutiveDirective()) });

  // Enterprise Growth Engine (ADR-159, 2026-07-31): runs after the
  // executive directive step so it records the freshest real Growth
  // Stage each day. Same once-per-calendar-day pattern — never called
  // from growth_stages.py's own stateless classifier.
  markStep('growth_stage_snapshot');
  actions.push({ step: 'growth_stage_snapshot', ...(await maybeRecordDailyGrowthStageSnapshot()) });

  // Commercial Readiness historical trend (ADR-200, 2026-08-07): closes
  // EVOLUTION_SCORE.md's disclosed gap ("no real per-company historical
  // readiness score exists") — same once-per-calendar-day snapshot
  // pattern as growth_stage_snapshot immediately above.
  markStep('commercial_readiness_snapshot');
  actions.push({ step: 'commercial_readiness_snapshot', ...(await maybeRecordDailyCommercialReadinessSnapshot()) });

  // Product Lifecycle history (restored 2026-10-28): the recorder existed as
  // a test-only contract with no implementation, so data/product_lifecycle_
  // snapshots.jsonl had been frozen since 2026-08-31. Same once-per-calendar-
  // day marker pattern as the two snapshot steps immediately above.
  markStep('product_lifecycle_snapshot');
  actions.push({ step: 'product_lifecycle_snapshot', ...(await maybeRecordDailyProductLifecycleSnapshot()) });

  // CEO Loop (final production-readiness audit closure, 2026-08-15): the
  // central decision authority (revenue_os.run_daily_ceo_loop via
  // first_dollar_engine) was never wired into the automatic tick — it only
  // ran on demand via /api/v1/first-dollar-engine. Same once-per-calendar-
  // day marker pattern as the steps above. Read-only by verified design
  // (zero spend, zero publish, zero ledger writes).
  markStep('ceo_loop');
  actions.push({ step: 'ceo_loop', ...(await maybeRunDailyCeoLoop()) });

  // First-Sale Orchestrator (Cycle 118, 2026-10-18): the commercial path had
  // no orchestrator at all -- see scripts/first_sale_orchestrator.py's own
  // docstring. Same once-per-calendar-day marker pattern. Local/read-only by
  // default; never publishes, never spends, and never creates a draft while
  // the capability is unverified or authorization is absent.
  markStep('first_sale_orchestrator');
  actions.push({ step: 'first_sale_orchestrator', ...(await maybeRunDailyFirstSaleOrchestrator()) });

  // SEO Distribution (Autonomous Enterprise Master Plan Task 2): the only
  // READY distribution channel. Same once-per-calendar-day marker pattern.
  markStep('seo_distribution');
  actions.push({ step: 'seo_distribution', ...(await maybeRunDailySeoDistribution()) });

  // Golden Hunter auto-refresh (Autonomous Enterprise Directive gap #1):
  // keeps the DISCOVER->RE-RANK feed fresh so huntGolden() never starves.
  markStep('golden_hunter_refresh');
  actions.push({ step: 'golden_hunter_refresh', ...(await maybeRunDailyGoldenRefresh()) });

  // Experiment auto loop (Autonomous Enterprise Directive gap #3): records
  // real observations, auto-evaluates due RUNNING experiments, retires stale.
  markStep('experiment_cycle');
  actions.push({ step: 'experiment_cycle', ...(await maybeRunDailyExperimentCycle()) });

  // Executive Orchestrator (Autonomous Executive Orchestrator directive): the
  // unified control layer. Consumes the freshest state (runs after ceo_loop
  // and experiment_cycle); composition-only, no new engines.
  markStep('executive_orchestrator');
  actions.push({ step: 'executive_orchestrator', ...(await maybeRunDailyExecutiveOrchestrator()) });

  // Enterprise Evidence Engine (ADR-163) daily recording pass (2026-08-07):
  // the only real caller of reality_audit.audit_all_endpoints(record_evidence=True),
  // gated once per calendar day. See runDailyEvidenceRecordingAudit's own
  // comment for why this is dispatched outside _ENDPOINTS.
  markStep('evidence_recording_audit');
  actions.push({ step: 'evidence_recording_audit', ...(await maybeRunDailyEvidenceRecordingAudit()) });

  // Pricing Review Trigger (ADR-182, 2026-08-07): once per calendar day,
  // checks whether the EU AI Act Compliance Toolkit has earned a real,
  // evidence-backed Elite-tier pricing review. Never fires on elapsed
  // time -- only ever notifies once a real paid customer AND a real
  // review both exist.
  markStep('eu_ai_act_pricing_review');
  actions.push({ step: 'eu_ai_act_pricing_review', ...(await maybeCheckEuAiActPricingReview()) });

  // Final Executive Directive (2026-07-29): same once-per-calendar-day
  // pattern as the report engines above — the 2 confirmed-safe, genuinely
  // new autonomy additions ("maintain institutional knowledge" +
  // "create business blueprints"), see the two functions' own docstrings
  // for why each is safe to run without founder gating.
  markStep('knowledge_graph_snapshot');
  actions.push({ step: 'knowledge_graph_snapshot', ...(await maybeGenerateDailyKnowledgeGraph()) });

  markStep('business_blueprint_generation');
  actions.push({ step: 'business_blueprint_generation', ...(await maybeGenerateBusinessBlueprintsForNewAcceptedDecisions()) });

  // Commercial Execution Engine v1 (ADR-180, 2026-08-06): same real,
  // capped, dedup'd auto-generation discipline as the business-blueprint
  // step immediately above -- every real ACCEPTED decision without a
  // commercial launch kit gets one automatically, never triggered from
  // inside executive_brain.py itself (that only cites the real pending
  // count, read-only).
  markStep('commercial_kit_generation');
  actions.push({ step: 'commercial_kit_generation', ...(await maybeGenerateCommercialKitsForNewAcceptedDecisions()) });

  // Paddle Checkout Readiness Notification (CEO Directive, 2026-08-06):
  // every tick, not daily-gated -- this is the one real external gate
  // blocking first revenue today, so minimizing detection latency
  // directly serves time-to-first-dollar. Never publishes, never
  // transacts -- a real, idempotent read + an already-approved
  // Telegram notification channel this factory already uses for dozens
  // of other real events.
  markStep('paddle_checkout_notification');
  actions.push({ step: 'paddle_checkout_notification', ...(await maybeNotifyPaddleCheckoutReady()) });

  // Freelancer Grant Resume (Founder Order, 2026-10-01): every tick — the
  // single remaining Founder exception resumes automatically the tick after
  // the one-time OAuth grant lands. Clean no-op until then.
  markStep('freelancer_grant_resume');
  actions.push({ step: 'freelancer_grant_resume', ...(await maybeResumeFreelancerGrant()) });

  // Freelancer Submission-State Monitor (S3 factory need, 2026-10-01):
  // every tick — award/close/freeze flips on pipeline projects surface in
  // one tick instead of waiting for a manual cycle. Silent unless the
  // monitor reports structured changes; never notifies routinely.
  markStep('freelancer_state_monitor');
  actions.push({ step: 'freelancer_state_monitor', ...(await maybeMonitorFreelancerStates()) });

  // Arm-Status Watch (S3 arm audit, 2026-10-01): every tick — a newly
  // present credential flips an arm READY, and this surfaces it in one
  // tick instead of waiting for a manual audit. Silent unless the READY
  // set actually changes; never touches credentials (status only).
  markStep('arm_status_watch');
  actions.push({ step: 'arm_status_watch', ...(await maybeWatchArmStatus()) });

  // Queued X-Post Executor (S3 fruitful cycle, 2026-10-01): every tick —
  // a queued, truthful, zero-cost post fires through distributor (publish
  // protection + ledger enforced, safe-mode respected). Silent unless a
  // post is due and allowed; protection-holds are expected states.
  markStep('x_queued_post');
  actions.push({ step: 'x_queued_post', ...(await maybeSendQueuedXPost()) });

  // Continuous Trust & Resilience Monitoring (2026-07-29): runs every
  // tick, not daily-gated — this is meant to be the closest thing to
  // "real-time" a scheduler-less factory can honestly offer, same
  // reasoning healthTrend.recordHealthSnapshot() above already uses.
  // Monitor + Classify + Learn only — never calls trigger_emergency_
  // stop()/mark_subsystem_unstable() itself; those stay exclusively
  // founder-triggered Mission Control actions.
  markStep('resilience_monitor');
  actions.push({ step: 'resilience_monitor', ...(await runResilienceMonitorTick()) });

  // GF-OPS daily operations control (Cycle 97, 2026-10-17): read-only
  // website/Gumroad/n8n probes + a dated ops record. Once per calendar day,
  // same marker-file pattern as the report steps above. Host chosen as
  // factory_loop.js (not n8n) -- see runOpsDailyControl's own comment.
  markStep('ops_daily_control');
  actions.push({ step: 'ops_daily_control', ...(await maybeRunDailyOpsControl()) });

  // Revenue Mode directive (2026-07-31): every tick, not daily-gated, same
  // reasoning as resilience_monitor above — a real customer's payment
  // confirmation latency should be one tick, not "whenever someone next
  // opens Mission Control." check_payment_status() already fires the real
  // founder Telegram notification itself; this step only removes the
  // human click that used to be required to trigger the check at all.
  markStep('payment_status_check');
  actions.push({ step: 'payment_status_check', ...(await runPaymentStatusCheckTick()) });

  // Real market evidence loop (2026-09-25, market-evidence-gate
  // directive): one idempotent daily observation cycle. Telegram fires
  // ONLY inside maybeRunDailyMarketEvidence on material changes;
  // silence otherwise. Never products/prices/traffic.
  markStep('market_evidence');
  actions.push({ step: 'market_evidence', ...(await maybeRunDailyMarketEvidence()) });

  // GSC ownership-verification auto-deploy (2026-09-25): every tick,
  // not daily-gated -- the step is a cheap inbox readdir that no-ops
  // until the founder drops Google's file. Zero commercial surface:
  // never products/prices/checkouts, only the validated verification
  // artifact via scripts/deploy_gsc_verification.py's own git gating.
  markStep('gsc_verification_deploy');
  actions.push({ step: 'gsc_verification_deploy', ...(await maybeDeployGscVerification()) });

  // Golden Hunter also runs regardless of dashboard reachability — it's a
  // standalone local Python process, not an HTTP call to the dashboard.
  markStep('golden_hunter');
  actions.push({ step: 'golden_hunter', ...(await maybeRunMarketHunter()) });

  // V5.6 Sec 18 — REALITY_INTEGRITY_CHECK, once per calendar day (same
  // marker-file gate as every other daily report). The check itself is
  // read-only over real ledgers; its one write is the small verdict file
  // data/reality_integrity_verdict.json, which the Founder Command Center
  // reads in milliseconds instead of re-running the ~70s check per view.
  // A BLOCKED verdict surfaces on the dashboard instead of PASS — wired at
  // the FCC layer, never auto-remediated here.
  markStep('reality_integrity_check');
  actions.push({ step: 'reality_integrity_check', ...(await maybeRunDailyRealityIntegrityCheck()) });

  // Self-Awareness also runs regardless of reachability — an unreachable
  // dashboard is itself an honest, reportable vital sign (see
  // self_awareness.js's own health.reachable field), not a reason to skip.
  markStep('self_awareness');
  actions.push({ step: 'self_awareness', ...(await maybeRunSelfAwareness()) });

  // Pending-review notification (Human-in-the-Loop, HIGH_VALUE_EXECUTION_
  // PLAN.md) — a plain filesystem count, runs regardless of reachability.
  // reviewWasActive captured BEFORE the call so a real desktop
  // notification only fires on the actual transition into "needs review"
  // (never repeated every ~10min tick while already flagged).
  markStep('pending_review');
  const reviewWasActive = fs.existsSync(NEEDS_REVIEW_FILE);
  const pendingReviewResult = checkPendingReview();
  actions.push({ step: 'pending_review', ...pendingReviewResult });
  if (!reviewWasActive && fs.existsSync(NEEDS_REVIEW_FILE)) {
    sendDesktopNotification('📝 Galaxy Forge needs review', 'New drafts are waiting in pending_review/queue/.');
    notifyFactoryRecoveryEvent(buildPendingReviewNeededPayload(countPendingReviewDrafts())).catch(() => {});
  }

  factoryState.clearCurrentTask();

  appendLoopLog({
    diagnosis: diagnosis.reachable
      ? { status: diagnosis.health.status, checks: diagnosis.health.checks }
      : { status: 'unreachable', error: diagnosis.error },
    actions,
  });

  const attentionWasActive = fs.existsSync(NEEDS_ATTENTION_FILE);
  const attentionReasons = checkNeedsAttention(actions, GOLDEN_HUNTER_EVENTS_FILE,
    diagnosis.reachable && diagnosis.health ? diagnosis.health.checks : null);
  if (attentionReasons.length) {
    writeNeedsAttention(attentionReasons);
    if (!attentionWasActive) {
      sendDesktopNotification('⚠️ Galaxy Forge needs attention', attentionReasons[0]);
      // ADR-085: "Errors" was ADR-073's third named-but-unwired Telegram
      // category (NEEDS_ATTENTION.md/sendDesktopNotification existed, but
      // neither reached Telegram). Direct send, only on the same
      // newly-active transition as the desktop toast above — never
      // re-sent every tick while the same condition stays flagged.
      telegramDirect.sendTelegramMessage(telegramDirect.buildCriticalErrorMessage(attentionReasons)).catch(() => {});
    }
  } else {
    clearNeedsAttention();
  }

  return { diagnosis, actions };
}

// Absolute safety net: whatever happens inside a tick, the loop itself must
// never die and must never let an exception escape to crash this process
// (let alone the dashboard, which is a separate process entirely).
//
// Zero-assumption audit follow-up — Medium-High finding, fixed: setInterval
// does not wait for an async callback to resolve before scheduling the
// next call. Summing this tick's own real per-step timeouts (health 5s +
// sales_poll ~45s + market_hunter.py 600s (hunt/golden_hunter share one
// once-per-day call; raised 2026-09-24 after measuring ~4.6s/candidate) +
// generate-book 180s + distribute 140s) shows a single real tick can
// plausibly approach or exceed the 10-minute INTERVAL_MS once real
// (non-dry-run) generation/distribution calls start firing — this has
// never been observed only because FACTORY_AUTO_PRODUCE has been off for
// this factory's entire history. Once it's turned on, two concurrent
// runTick() calls would each independently evaluate huntGolden()/
// goldenNicheAlreadyAttempted() — a real window for duplicate production/
// distribution and duplicate Groq spend. This in-process guard closes it.
let tickRunning = false;

// tickFn defaults to the real runTick — parameterized (same pattern as
// acquireLock's lockFile/exitFn) purely so a test can inject a slow fake
// tick and verify the overlap guard without ever running a real tick's
// actual Groq/network calls.
function stopRequested(stopPath = STOP_FILE) {
  try { return fs.existsSync(stopPath); } catch { return false; }
}

function writeHeartbeat(now = new Date(), extra = {}, file = HEARTBEAT_FILE) {
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify({
      at: now.toISOString(),
      pid: process.pid,
      interval_ms: INTERVAL_MS,
      ...extra,
    }) + '\n', 'utf8');
    return true;
  } catch (err) {
    console.error('[factory_loop] heartbeat write failed:', err.message);
    return false;
  }
}

async function safeTick(tickFn = runTick, { stopPath = STOP_FILE } = {}) {
  if (stopRequested(stopPath)) {
    appendLoopLog({
      diagnosis: { status: 'loop_stopped' },
      actions: [{ step: 'stop', action: 'requested', detail: 'STOP file present — no new tick started' }],
    });
    return { stopped: true };
  }
  if (tickRunning) {
    appendLoopLog({
      diagnosis: { status: 'tick_skipped_overlap' },
      actions: [{ step: 'tick', action: 'skipped', detail: 'previous tick still running — overlap guard' }],
    });
    return;
  }
  tickRunning = true;
  writeHeartbeat(new Date(), { phase: 'start' });
  try {
    await tickFn();
  } catch (err) {
    appendLoopLog({
      diagnosis: { status: 'loop_error' },
      actions: [{ step: 'tick', action: 'error', detail: err && err.message ? err.message : String(err) }],
    });
    return { ok: false, error: err && err.message ? err.message : String(err) };
  } finally {
    writeHeartbeat(new Date(), { phase: 'end' });
    tickRunning = false;
  }
  return { ok: true };
}

function haltForStop() {
  appendLoopLog({
    diagnosis: { status: 'loop_stopped' },
    actions: [{ step: 'stop', action: 'halted', detail: 'STOP file present — exiting cleanly (supervisor sees code 0)' }],
  });
  try { releaseLock(); } catch { /* lock already gone is fine */ }
  process.exit(0);
}

// Manual/testing entry point: force a weekly report right now regardless of
// day-of-week (the real schedule only fires it on Sunday — see
// maybeGenerateWeeklyReport). Still respects the existing-file idempotency
// check unless --force is also given, so it won't clobber a report already
// generated for the current calendar date.
async function forceWeeklyReport(force) {
  const now = new Date();
  const datedPath = weekReportPath(now);
  if (fs.existsSync(datedPath) && !force) {
    console.log(`[factory_loop] report for today already exists: ${datedPath} (use --force to overwrite)`);
    return;
  }
  const diagnosis = await diagnose();
  const { datedPath: p } = await generateWeeklyReport(diagnosis, now);
  console.log(`[factory_loop] weekly report generated: ${p}`);
}

function main() {
  const wasStaleLock = acquireLock();

  const once = process.argv.includes('--once');
  const forceReportIdx = process.argv.indexOf('--weekly-report');

  if (forceReportIdx !== -1) {
    forceWeeklyReport(process.argv.includes('--force')).catch(err => {
      console.error('[factory_loop] --weekly-report failed:', err.message);
      process.exitCode = 1;
    });
    return;
  }

  // Unified Recovery System §2 (2026-07-18): a stale reclaimed lock means
  // the previous instance died uncleanly — classify whether it's safe to
  // resume automatically before starting the tick loop at all.
  const startup = checkStartupSafety(wasStaleLock);

  // A RECOVERING start with a real task in flight leaves
  // recovery_info.interrupted=true. resolve_recovery()'s contract is that it
  // fires once that formerly in-flight task has actually finished — which is
  // the first clean post-recovery tick (it re-runs the whole sequence,
  // including the interrupted step). NEEDS_CONFIRMATION never reaches here:
  // it returns below and waits for Mission Control's confirm-safe-to-resume.
  let pendingRecoveryResolve = false;

  if (startup.classification === 'NEEDS_CONFIRMATION') {
    console.log(`[factory_loop] NEEDS_CONFIRMATION: ${startup.reason} — tick loop is NOT starting until confirmed via Mission Control (confirm-safe-to-resume action)`);
    writeNeedsAttention([`استرجاع يحتاج تأكيد: ${startup.reason}`]);
    notifyFactoryRecoveryEvent(buildFactoryStoppedUnexpectedlyPayload(startup.reason, startup.current_task)).catch(() => {});
    return;
  }

  if (startup.classification === 'RECOVERING') {
    console.log(`[factory_loop] RECOVERING: ${startup.reason}`);
    pendingRecoveryResolve = Boolean(startup.current_task);
    notifyFactoryRecoveryEvent(buildFactoryRecoveredPayload(startup.reason, startup.current_task)).catch(() => {});
  }

  console.log(`[factory_loop] starting — dashboard=${DASHBOARD_URL}, interval=${INTERVAL_MS / 60000}min${once ? ' (--once)' : ''}`);

  // One attempt per clean tick while still pending. resolveRecovery() never
  // throws, so a failed clear can never take the loop down: the flag stays
  // set, the failure is logged, and the next tick retries.
  const tryResolveRecovery = (result) => {
    if (!pendingRecoveryResolve || !result || !result.ok) return;
    const res = resolveRecovery();
    const cleared = Boolean(res.success && res.resolved);
    if (cleared) pendingRecoveryResolve = false;
    appendLoopLog({
      diagnosis: { status: 'recovery_notify' },
      actions: [{
        step: 'resolve_recovery',
        action: cleared ? 'resolved' : 'failed',
        detail: cleared
          ? 'first clean post-recovery tick completed — recovery_info.interrupted cleared'
          : `could not clear recovery_info.interrupted: ${res.error || 'resolve returned false'}`,
      }],
    });
  };

  safeTick().then((first) => {
    if (first && first.stopped) {
      haltForStop();
      return;
    }
    tryResolveRecovery(first);
    if (once) {
      console.log('[factory_loop] --once tick complete, exiting.');
      return;
    }
    const timer = setInterval(async () => {
      const result = await safeTick();
      if (result && result.stopped) {
        clearInterval(timer);
        haltForStop();
        return;
      }
      tryResolveRecovery(result);
    }, INTERVAL_MS);
    console.log('[factory_loop] running — a tick will fire every 10 minutes.');
  });
}

// Enterprise Upgrade Roadmap Phase 1.1 (2026-07-23) — real bug found
// live while testing server.js's own new SIGINT/SIGTERM handlers: these
// process.on() registrations below used to run unconditionally at
// require() time, not gated behind require.main === module the way
// main() already is. server.js requires this file only for two
// functions (readLastGenerationRecord, getButterPrice) — but requiring
// it also silently registered THIS module's SIGINT/SIGTERM/
// uncaughtException/unhandledRejection handlers inside server.js's own
// process. Because these were registered first (factory_loop is
// required near the top of server.js), Node ran this SIGINT/SIGTERM
// handler before server.js's own newer one ever got a chance to run,
// and — worse — releaseLock() released THIS module's PID lockfile
// (meant to detect a duplicate real `node factory_loop.js` process)
// from inside server.js's process, which is never actually the real
// factory_loop process. If a real, separate `node factory_loop.js` were
// running at the same time, stopping server.js could have silently
// released factory_loop's own lock out from under it. Gating this
// behind the same require.main === module check main() already uses
// fixes both: these handlers now only ever attach in factory_loop.js's
// own real, standalone process, never as a side effect of another
// module requiring it as a library.
if (require.main === module) {
  // Belt-and-suspenders: catch anything that somehow still escapes a
  // tick (e.g. an error thrown from inside a timer callback), so the
  // loop process itself stays alive indefinitely instead of needing a
  // human to restart it.
  process.on('unhandledRejection', (err) => {
    appendLoopLog({ diagnosis: { status: 'loop_error' }, actions: [{ step: 'unhandledRejection', action: 'error', detail: String(err) }] });
  });
  process.on('uncaughtException', (err) => {
    appendLoopLog({ diagnosis: { status: 'loop_error' }, actions: [{ step: 'uncaughtException', action: 'error', detail: String(err) }] });
  });

  // Release the PID lockfile on every exit path — normal exit, Ctrl+C,
  // or a kill signal — so a clean shutdown never leaves a stale lock
  // behind for the next startup to have to detect-and-reclaim.
  //
  // Unified Recovery System §2 (2026-07-18) — real bug found while
  // verifying the new startup-safety check: Node's 'exit' event passes
  // the process's exit CODE as its listener's first argument. Passing
  // releaseLock directly made every natural exit call releaseLock(0) —
  // colliding with releaseLock(lockFile = LOCK_FILE)'s own first
  // parameter, so fs.unlinkSync(0) silently failed (caught by its own
  // empty catch) and the lock was NEVER actually released on ANY exit
  // path, clean or not. This made Safe Startup Detection unusable —
  // every restart looked like a crash. Wrapped in a no-arg arrow so the
  // real default path is always used.
  process.on('SIGINT', () => { releaseLock(); process.exit(0); });
  process.on('SIGTERM', () => { releaseLock(); process.exit(0); });
  process.on('exit', () => releaseLock());

  main();
}

module.exports = {
  isProductFrozen, readDemandGate, takeDemandSlot, runTick, healFinance, healEmptyBooks, healN8n, n8nWatchdogDecision, runN8nWatchdog, lowDiskState, setLowDiskState, hunt, diagnose,
  generateWeeklyReport, maybeGenerateWeeklyReport, weekReportPath, runExportExecutiveReport,
  runEvolutionReport, evolutionReportPath, maybeGenerateDailyEvolutionReport,
  runGalaxyEvolutionReport, galaxyEvolutionReportPath, maybeGenerateMonthlyGalaxyEvolutionReport,
  runEnterpriseValidationReportQuarterly, architectureReviewReportPath, maybeGenerateQuarterlyArchitectureReview,
  runStrategicPlanningReportAnnual, annualStrategicReviewReportPath, maybeGenerateAnnualStrategicReview,
  runAiDoctorReport, aiDoctorReportPath, maybeGenerateDailyAiDoctorReport,
  runDepartmentHealthReport, departmentHealthReportPath, maybeGenerateDailyDepartmentHealthReport,
  runExecutiveBrief, executiveBriefReportPath, maybeGenerateDailyExecutiveBrief,
  runEvolutionQueueDailyCycle, maybeGenerateDailyEvolutionQueueIntake,
  runEvolutionOutcomeMeasurementCycle, maybeMeasureEvolutionOutcomes,
  runGenerateDailyExecutiveDirective, maybeGenerateDailyExecutiveDirective,
  runCommissionOpportunityScan, maybeRunDailyCommissionOpportunityScan,
  runAffiliateDailyTick, maybeRunDailyAffiliateTick, formatAffiliateNotificationBatch,
  runRecordDailyGrowthStageSnapshot, maybeRecordDailyGrowthStageSnapshot,
  runRecordDailyProductLifecycleSnapshot, maybeRecordDailyProductLifecycleSnapshot,
  runRecordDailyCommercialReadinessSnapshot, maybeRecordDailyCommercialReadinessSnapshot,
  runDailyEvidenceRecordingAudit, maybeRunDailyEvidenceRecordingAudit, startBackgroundEvidenceAudit,
  runDailyRealityIntegrityCheck, maybeRunDailyRealityIntegrityCheck,
  runSeoDistribution, maybeRunDailySeoDistribution,
  runGoldenHunterRefresh, maybeRunDailyGoldenRefresh,
  runTier1Queue,
  runExperimentCycle, maybeRunDailyExperimentCycle,
  runExecutiveOrchestrator, maybeRunDailyExecutiveOrchestrator,
  runEuAiActPricingReview, maybeCheckEuAiActPricingReview,
  runFirstSaleOrchestrator, maybeRunDailyFirstSaleOrchestrator, FIRST_SALE_DAILY_MARKER,
  runKnowledgeGraphDailySnapshot, maybeGenerateDailyKnowledgeGraph,
  runGeneratePendingBusinessBlueprints, maybeGenerateBusinessBlueprintsForNewAcceptedDecisions,
  runResilienceMonitorTick, newIncidentTelegramReasons, runPaymentStatusCheckTick,
  runOpsDailyControl, opsDailyRecordPath, maybeRunDailyOpsControl,
  runFreelancerGrantResume, maybeResumeFreelancerGrant,
  runFreelancerStateMonitor, maybeMonitorFreelancerStates,
  runArmStatusWatch, maybeWatchArmStatus,
  runQueuedXPost, maybeSendQueuedXPost,
  booksProducedSince, revenueSince, healingActionsSince,
  recordRejectedNiche, readRejectedNiches, isNicheRejected, summarizeInspectionFailure,
  maybeRunMarketHunter, maybeRunSelfAwareness,
  listGscInboxCandidates, maybeDeployGscVerification,
  runMarketEvidenceCycle, maybeRunDailyMarketEvidence,
  readLastGenerationRecord, triggerDistribute, triggerGenerateBook, formatDistributionAction, pollSales,
  huntGolden, readGoldenOpportunities, pickTopGoldenOpportunity, briefFromGoldenOpportunity,
  appendGoldenHunterEvent, readGoldenHunterEvents, goldenNicheAlreadyAttempted, goldenHunterAlertAlreadySentToday, shouldNotifyGoldenHunter, goldenAlertKey, readGoldenAlertsSent, goldenAlertAlreadySent, recordGoldenAlertSent, goldenAlertsEnabled, rankGoldenOpportunities, recentlyRejectedGoldenNiches, looksLikeHeadline, goldenScoreFloorOverride, applyGoldenScoreFloor, goldenDailyCap, goldenProductionsToday, goldenDailyAttemptCap, goldenAttemptsToday, goldenRoute, runGoldenNicheThroughChain, findLiveDuplicate, liveCatalogTitles, goldenHunterModel, isModelBudgetError, findVariantOfAttempted, readDigitalCandidates, withDigitalCandidates, digitalChainInput,
  evaluateGoldenOpportunities, getButterPrice, getOpportunityScore, getLadderOpportunityScore,
  checkProductionEngineHealth,
  checkNeedsAttention, criticalHealthReasons, workflowHealthReasons, writeNeedsAttention, clearNeedsAttention, checkGoldenStagnation,
  checkPendingAiCeoDecision,
  checkPendingReview, countPendingReviewDrafts, writeNeedsReview, clearNeedsReview,
  acquireLock, releaseLock, isPidAlive, isPidAliveWithIdentity, LOCK_FILE,
  rotateLoopLog, LOOP_LOG,
  stopRequested, writeHeartbeat, STOP_FILE, HEARTBEAT_FILE,
  safeTick,
  sendDesktopNotification,
  notifyGoldenHunterAccepted,
  notifyFactoryRecoveryEvent,
  processPendingRetries,
  isRetryableNotificationPayload,
  expireStaleRetries,
  dedupePendingRetries,
  formatRetryPayloadForDirectSend,
  runNodeScript,
  timedActions,
};
