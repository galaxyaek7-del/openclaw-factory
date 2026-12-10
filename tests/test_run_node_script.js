// runNodeScript() must parse stdout alone and keep stderr for diagnostics.
// 2026-12-08: stderr was concatenated into the parse buffer, so a warning on a
// healthy script could displace its JSON, and a crash lost the actual cause.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { runNodeScript } = require('../factory_loop.js');

function tempScript(name, body) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gf-node-script-'));
  const file = path.join(dir, name);
  fs.writeFileSync(file, body);
  return file;
}

function cleanup(file) {
  fs.rmSync(path.dirname(file), { recursive: true, force: true });
}

test('stderr noise does not break a valid stdout JSON', async () => {
  const file = tempScript('ok.js',
    'console.error("warning: cover missing"); ' +
    'console.log(JSON.stringify({counts:{returned:2,published_total:3}}));\n');
  try {
    const r = await runNodeScript('ok.js', { scriptPath: file, timeoutMs: 20000 });
    assert.equal(r.action, 'ok');
    assert.match(r.detail, /2 of 3/);
  } finally {
    cleanup(file);
  }
});

test('a crash reports the stderr tail instead of only a parse error', async () => {
  const file = tempScript('boom.js',
    'console.error("boom: catalog file locked"); process.exit(3);\n');
  try {
    const r = await runNodeScript('boom.js', { scriptPath: file, timeoutMs: 20000 });
    assert.equal(r.action, 'failed');
    assert.match(r.detail, /stderr: boom: catalog file locked/);
  } finally {
    cleanup(file);
  }
});
