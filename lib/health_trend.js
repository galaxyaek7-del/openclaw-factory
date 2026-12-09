// Galaxy Forge — Health Trend Tracking (Global Trust & Resilience Layer,
// Round 1, 2026-07-29): closes the one real gap found in this session's
// own research — lib/health_checks.js's buildHealthReport() (and every
// other health surface: ai_doctor.py, department_health.py) is real but
// purely point-in-time. Nothing anywhere stores health history or
// detects a real trend across readings.
//
// Every real GET /health status factory_loop.js's own tick already
// fetches (diagnose()) gets appended here as one more real, honest data
// point — same append-only JSONL convention as every other ledger in
// this repo (channels/ledger.py's data/sales_ledger.jsonl,
// data/decisions.jsonl). detectHealthDegradation() is a real, disclosed
// mechanical heuristic over real recorded history — never a fabricated
// ML-style prediction. This is NOT a substitute for the real-time
// checks themselves; it is the trend layer they never had.
const fs = require('fs');
const path = require('path');
const { readJsonlEntries } = require('./jsonl');

const DEFAULT_SNAPSHOTS_PATH = path.join(__dirname, '..', 'data', 'health_snapshots.jsonl');
// `warning` is a real GET /health status: server.js:6392-6394's Reality
// Scorecard override sets it when cells are green but outcomes are not
// (zero sales). It was missing from this table, so recordHealthSnapshot()
// rejected it with `{recorded:false}` on every single tick and the history
// froze at 2026-08-08 -- the exact day that override started emitting it.
// Rank: healthy < warning (reality only, cells green) < degraded (a cell
// check is actually failing) < critical.
const SEVERITY_RANK = { healthy: 0, warning: 1, degraded: 2, critical: 3 };
// A window whose newest reading is older than this is history, not a
// current trend. The loop ticks ~every 10 min, so 24h tolerates standby
// (modern standby genuinely stops ticks) while still refusing to present
// a months-old window as "the last three readings".
const DEFAULT_MAX_WINDOW_AGE_MS = 24 * 60 * 60 * 1000;

function recordHealthSnapshot(status, snapshotsPath = DEFAULT_SNAPSHOTS_PATH, now = new Date()) {
  if (!(status in SEVERITY_RANK)) {
    return { recorded: false, reason: `unrecognized status: ${status}` };
  }
  const entry = { at: now.toISOString(), status };
  fs.mkdirSync(path.dirname(snapshotsPath), { recursive: true });
  fs.appendFileSync(snapshotsPath, JSON.stringify(entry) + '\n');
  return { recorded: true, entry };
}

function readHealthSnapshots(snapshotsPath = DEFAULT_SNAPSHOTS_PATH, limit = 50) {
  // Shared primitive (lib/jsonl.js) -- same corrupt-line-skipping, tail-N
  // discipline every other JSONL reader in this repo already uses.
  return readJsonlEntries(snapshotsPath, limit);
}

// Two real, narrow signals, never blended into one fabricated score:
//  - strictlyWorsening: each of the last `windowSize` real readings is
//    worse than the one before it.
//  - sustainedUnhealthy: every one of the last `windowSize` real readings
//    is not "healthy" (a persistent problem, not necessarily worsening).
// `degrading` is true if either real signal fires.
function detectHealthDegradation(snapshotsPath = DEFAULT_SNAPSHOTS_PATH, windowSize = 3,
  now = new Date(), maxAgeMs = DEFAULT_MAX_WINDOW_AGE_MS) {
  const recent = readHealthSnapshots(snapshotsPath, windowSize);
  if (recent.length < windowSize) {
    return {
      degrading: false,
      reason: `أقل من ${windowSize} قراءات صحة حقيقية مسجَّلة بعد لحساب اتجاه موثوق`,
      window: recent,
    };
  }

  // Freshness gate: a complete window can still be months old (it was,
  // for 123 days). Presenting it as the current trend would be a lie, so
  // fail closed and disclose the real age instead.
  const newest = recent[recent.length - 1];
  const newestMs = Date.parse(newest && newest.at);
  if (!Number.isFinite(newestMs)) {
    return {
      degrading: false,
      reason: 'آخر قراءة في النافذة بلا زمن قابل للقراءة — لا يُحسب اتجاه',
      window: recent,
    };
  }
  const ageMs = now.getTime() - newestMs;
  if (ageMs > maxAgeMs) {
    return {
      degrading: false,
      reason: `أقدم قراءة في النافذة عمرها ${Math.round(ageMs / 60000)} دقيقة (فوق حد ${Math.round(maxAgeMs / 60000)} دقيقة) — نافذة قديمة لا تُقدَّم كاتجاه حالي`,
      window: recent,
    };
  }

  const statuses = recent.map((e) => e.status);
  const ranks = statuses.map((s) => SEVERITY_RANK[s]);
  if (ranks.some((r) => r === undefined)) {
    return { degrading: false, reason: 'قراءة واحدة أو أكثر في النافذة الأخيرة غير صالحة', window: recent };
  }

  let strictlyWorsening = true;
  for (let i = 1; i < ranks.length; i++) {
    if (ranks[i] <= ranks[i - 1]) { strictlyWorsening = false; break; }
  }
  const sustainedUnhealthy = ranks.every((r) => r > 0);

  let reason;
  if (strictlyWorsening) {
    reason = `${windowSize} قراءات صحة حقيقية متتالية تزداد سوءاً: ${statuses.join(' -> ')}`;
  } else if (sustainedUnhealthy) {
    reason = `${windowSize} قراءات صحة حقيقية متتالية غير سليمة (لم تعد healthy): ${statuses.join(' -> ')}`;
  } else {
    reason = 'لا اتجاه تدهور حقيقي في آخر القراءات';
  }

  return { degrading: strictlyWorsening || sustainedUnhealthy, reason, window: recent };
}

module.exports = {
  recordHealthSnapshot, readHealthSnapshots, detectHealthDegradation,
  SEVERITY_RANK, DEFAULT_SNAPSHOTS_PATH, DEFAULT_MAX_WINDOW_AGE_MS,
};
