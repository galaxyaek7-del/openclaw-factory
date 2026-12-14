// Tests for the factory_loop.js GF-OPS daily operations step (Cycle 97,
// 2026-10-17). The founder chose factory_loop.js -- not n8n -- as the host
// for the read-only GF-OPS ops checks; these tests cover the tick step's
// daily gate and its parse/notify/fail-safe behavior without running the
// real (network-touching) probe bundle.
//
//   node --test tests/test_factory_loop_ops_daily_control.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const fl = require('../factory_loop.js');

function fakeScript(body) {
  const p = path.join(os.tmpdir(), `opsfake_${Date.now()}_${Math.random().toString(36).slice(2)}.js`);
  fs.writeFileSync(p, body + '\n');
  return p;
}

test('daily gate: skips when the dated ops record already exists', async () => {
  // The record lives at a fixed repo path and is not committed (runtime data),
  // so a clean CI checkout has none. Create a non-transient fixture when
  // absent and remove it afterwards; use the real record when it exists.
  const datedPath = path.join(__dirname, '..', 'data', 'ops_daily', '2026-10-17.json');
  const existed = fs.existsSync(datedPath);
  if (!existed) {
    fs.mkdirSync(path.dirname(datedPath), { recursive: true });
    fs.writeFileSync(datedPath, JSON.stringify({
      date: '2026-10-17', labels: { website: 'HOLD' }, findings: [],
    }));
  }
  try {
    const r = await fl.maybeRunDailyOpsControl(new Date('2026-10-17T12:00:00Z'));
    assert.equal(r.action, 'none');
    assert.match(r.detail, /2026-10-17\.json/);
  } finally {
    if (!existed) fs.unlinkSync(datedPath);
  }
});

test('assessed: parses real probe output and surfaces the overall label', async () => {
  const script = fakeScript(
    "console.log(JSON.stringify({overall:'HOLD',labels:{website:'HOLD',gumroad:'PASS',n8n:'FAIL'},findings:[]}))");
  try {
    const r = await fl.runOpsDailyControl({ pythonPath: process.execPath, args: [script], notify: () => {} });
    assert.equal(r.action, 'assessed');
    assert.match(r.detail, /overall=HOLD/);
  } finally {
    fs.unlinkSync(script);
  }
});

test('FAIL outcome notifies exactly once and never throws', async () => {
  const script = fakeScript(
    "console.log(JSON.stringify({overall:'FAIL',labels:{n8n:'FAIL'}," +
    "findings:[{area:'n8n',label:'FAIL',detail:'ENV_ACCESS_DENIED x13'}]}))");
  let calls = 0;
  try {
    const r = await fl.runOpsDailyControl({
      pythonPath: process.execPath, args: [script], notify: () => { calls += 1; },
    });
    assert.equal(r.action, 'assessed');
    assert.equal(calls, 1);
  } finally {
    fs.unlinkSync(script);
  }
});

test('unparseable output fails safe with an explicit reason', async () => {
  const script = fakeScript("process.stdout.write('not json');");
  try {
    const r = await fl.runOpsDailyControl({ pythonPath: process.execPath, args: [script], notify: () => {} });
    assert.equal(r.action, 'failed');
    assert.match(r.detail, /فشل تحليل|failed/i);
  } finally {
    fs.unlinkSync(script);
  }
});
