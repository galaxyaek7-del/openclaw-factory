const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { buildPilotPack, buildCollectionSheet, externalResources } = require('../services/umrah_assistant/build_pilot_pack.js');

const EXAMPLE = path.join(__dirname, '..', 'services', 'umrah_assistant', 'agency_example.json');

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'umrah-pilot-'));
}

function cleanup(dir) {
  fs.rmSync(dir, { recursive: true, force: true });
}

function hash(value) {
  return crypto.createHash('sha256').update(value).digest('hex');
}

test('builds a complete offline pilot pack from a valid agency', () => {
  const root = tempDir();
  try {
    const out = path.join(root, 'pack');
    const result = buildPilotPack({
      agencyFile: EXAMPLE,
      outDir: out,
      generatedAt: '2026-12-03T00:00:00.000Z'
    });
    for (const file of ['demo/index.html', 'checklist.html', 'README.txt', 'manifest.json']) {
      assert.ok(fs.existsSync(path.join(out, file)), file + ' missing');
    }

    const demo = fs.readFileSync(path.join(out, 'demo', 'index.html'), 'utf8');
    const checklist = fs.readFileSync(path.join(out, 'checklist.html'), 'utf8');
    const readme = fs.readFileSync(path.join(out, 'README.txt'), 'utf8');
    const manifest = JSON.parse(fs.readFileSync(path.join(out, 'manifest.json'), 'utf8'));

    assert.match(demo, /وكالة النور للسياحة والعمرة/);
    assert.match(checklist, /وكالة النور للسياحة والعمرة/);
    assert.match(checklist, /285\s*000/);
    assert.match(checklist, /بيانات زبائن/);
    assert.match(checklist, /تأكيد المالك/);
    assert.match(readme, /3 دقائق/);
    assert.doesNotMatch(checklist, /https?:\/\//);
    assert.doesNotMatch(readme, /https?:\/\//);

    assert.equal(manifest.status, 'SIMULATION');
    assert.equal(manifest.stale_departure, false);
    assert.deepEqual(manifest.stale_departures, []);
    assert.equal(manifest.no_network, true);
    assert.equal(manifest.no_publish, true);
    assert.equal(manifest.no_send, true);
    assert.equal(manifest.demo.bytes, Buffer.byteLength(demo, 'utf8'));
    assert.equal(manifest.demo.sha256, hash(demo));
    assert.equal(result.manifest.demo.sha256, hash(demo));
  } finally {
    cleanup(root);
  }
});

test('refuses incomplete agency data before creating the output', () => {
  const root = tempDir();
  try {
    const bad = path.join(root, 'bad.json');
    const agency = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
    agency._status = 'REAL';
    agency.phone = 'REMPLIR';
    fs.writeFileSync(bad, JSON.stringify(agency), 'utf8');
    const out = path.join(root, 'pack');

    assert.throws(
      () => buildPilotPack({ agencyFile: bad, outDir: out }),
      /agency data not usable/
    );
    assert.equal(fs.existsSync(out), false);
  } finally {
    cleanup(root);
  }
});

test('draft mode builds an internal preview when only known fields are missing', () => {
  const root = tempDir();
  try {
    const draftFile = path.join(root, 'draft.json');
    const agency = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
    agency.deposit_dzd = 0;
    agency.balance_days_before = 0;
    agency.hours = { ar: 'REMPLIR', fr: 'REMPLIR' };
    agency.packages[0].madinah.stars = 0;
    fs.writeFileSync(draftFile, JSON.stringify(agency), 'utf8');
    const out = path.join(root, 'pack');

    assert.throws(
      () => buildPilotPack({ agencyFile: draftFile, outDir: out }),
      /agency data not usable/
    );
    assert.equal(fs.existsSync(out), false);

    const result = buildPilotPack({ agencyFile: draftFile, outDir: out, allowIncomplete: true });
    assert.equal(result.manifest.status, 'DRAFT_INCOMPLETE');
    assert.equal(result.manifest.draft, true);
    assert.ok(result.manifest.incomplete.length >= 3);

    const demo = fs.readFileSync(path.join(out, 'demo', 'index.html'), 'utf8');
    const checklist = fs.readFileSync(path.join(out, 'checklist.html'), 'utf8');
    const readme = fs.readFileSync(path.join(out, 'README.txt'), 'utf8');

    assert.match(demo, /مسودة داخلية/);
    assert.match(demo, /نجوم غير مؤكدة/);
    assert.match(demo, /تؤكدهما الوكالة/);
    assert.match(checklist, /مسودة داخلية/);
    assert.match(readme, /مسودة داخلية/);
    assert.doesNotMatch(demo, /REMPLIR/);
  } finally {
    cleanup(root);
  }
});

test('draft mode still refuses errors outside the deferred fields', () => {
  const root = tempDir();
  try {
    const bad = path.join(root, 'bad.json');
    const agency = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
    agency.name.ar = '';
    fs.writeFileSync(bad, JSON.stringify(agency), 'utf8');
    const out = path.join(root, 'pack');

    assert.throws(
      () => buildPilotPack({ agencyFile: bad, outDir: out, allowIncomplete: true }),
      /agency data not usable/
    );
    assert.equal(fs.existsSync(out), false);
  } finally {
    cleanup(root);
  }
});

test('builds a collection sheet for incomplete data without a demo', () => {
  const root = tempDir();
  try {
    const bad = path.join(root, 'bad.json');
    const agency = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
    agency._status = 'REAL';
    agency.phone = 'REMPLIR';
    fs.writeFileSync(bad, JSON.stringify(agency), 'utf8');
    const out = path.join(root, 'collect');

    const result = buildCollectionSheet({
      agencyFile: bad,
      outDir: out,
      generatedAt: '2026-12-03T00:00:00.000Z'
    });

    assert.ok(fs.existsSync(result.collect));
    assert.equal(fs.existsSync(path.join(out, 'demo')), false);
    assert.equal(fs.existsSync(path.join(out, 'checklist.html')), false);

    const html = fs.readFileSync(result.collect, 'utf8');
    assert.match(html, /جمع بيانات/);
    assert.match(html, /ما ينقص/);
    assert.match(html, /REMPLIR/);
    assert.match(html, /لا تُعرض/);
    assert.doesNotMatch(html, /https?:\/\//);
    assert.equal(result.manifest.status, 'INCOMPLETE');
    assert.equal(result.manifest.no_demo, true);
    assert.equal(result.manifest.no_network, true);
    assert.ok(result.manifest.errors.length > 0);
  } finally {
    cleanup(root);
  }
});

test('flags a departure date that has already passed, in the pack and the collection sheet', () => {
  const root = tempDir();
  try {
    const staleFile = path.join(root, 'stale.json');
    const agency = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
    agency.departures = [{ date: '2026-01-01', packages: [agency.packages[0].id] }];
    fs.writeFileSync(staleFile, JSON.stringify(agency), 'utf8');

    const out = path.join(root, 'pack');
    const result = buildPilotPack({
      agencyFile: staleFile,
      outDir: out,
      generatedAt: '2026-12-03T00:00:00.000Z'
    });
    assert.equal(result.manifest.stale_departure, true);
    assert.deepEqual(result.manifest.stale_departures, ['2026-01-01']);

    const checklist = fs.readFileSync(path.join(out, 'checklist.html'), 'utf8');
    const readme = fs.readFileSync(path.join(out, 'README.txt'), 'utf8');
    const demo = fs.readFileSync(path.join(out, 'demo', 'index.html'), 'utf8');
    assert.match(checklist, /موعد سفر فائت/);
    assert.match(checklist, /2026-01-01/);
    assert.match(readme, /موعد سفر فائت/);
    assert.match(demo, /موعد سفر فائت/);
    assert.match(demo, /2026-01-01/);

    agency._status = 'REAL';
    agency.phone = 'REMPLIR';
    fs.writeFileSync(staleFile, JSON.stringify(agency), 'utf8');
    const collectDir = path.join(root, 'collect');
    const collect = buildCollectionSheet({
      agencyFile: staleFile,
      outDir: collectDir,
      generatedAt: '2026-12-03T00:00:00.000Z'
    });
    assert.equal(collect.manifest.stale_departure, true);
    assert.deepEqual(collect.manifest.stale_departures, ['2026-01-01']);
    assert.match(fs.readFileSync(collect.collect, 'utf8'), /موعد سفر فائت/);
  } finally {
    cleanup(root);
  }
});

test('the same agency and timestamp produce the same demo and checklist', () => {
  const root = tempDir();
  try {
    const first = path.join(root, 'first');
    const second = path.join(root, 'second');
    const generatedAt = '2026-12-03T00:00:00.000Z';
    buildPilotPack({ agencyFile: EXAMPLE, outDir: first, generatedAt });
    buildPilotPack({ agencyFile: EXAMPLE, outDir: second, generatedAt });

    const demoA = fs.readFileSync(path.join(first, 'demo', 'index.html'), 'utf8');
    const demoB = fs.readFileSync(path.join(second, 'demo', 'index.html'), 'utf8');
    const checklistA = fs.readFileSync(path.join(first, 'checklist.html'), 'utf8');
    const checklistB = fs.readFileSync(path.join(second, 'checklist.html'), 'utf8');

    assert.equal(demoA, demoB);
    assert.equal(checklistA, checklistB);
  } finally {
    cleanup(root);
  }
});

test('external resource detection separates loads from plain links', () => {
  assert.equal(externalResources('<img src="https://example.test/a.png">'), true);
  assert.equal(externalResources('<script src="https://example.test/a.js"></script>'), true);
  assert.equal(externalResources('<style>@import url("https://example.test/a.css");</style>'), true);
  assert.equal(externalResources('<a href="https://example.test">example</a>'), false);
  assert.equal(externalResources('<a href="tel:+213550396207">call</a>'), false);
});
