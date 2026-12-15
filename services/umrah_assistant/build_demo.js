// Builds the single-file phone demo (engine + agency data + chat page, no network, works offline).
//
//   node services/umrah_assistant/build_demo.js
//       -> services/umrah_assistant/demo/index.html   (fictional example agency)
//   node services/umrah_assistant/build_demo.js --agency services/umrah_assistant/agencies/ennour.json --out services/umrah_assistant/agencies/ennour_demo
//       -> <out>/index.html   (a prospect's own prices; refuses to build if the data file has errors)
//
// Deterministic: same inputs give the same file.
const fs = require('node:fs');
const path = require('node:path');
const { validate, validateForDraft } = require('./validate_agency.js');

function arg(name) {
  const i = process.argv.indexOf(name);
  return i > -1 ? process.argv[i + 1] : null;
}

const DRAFT_HOURS = { ar: 'قيد التأكيد من الوكالة', fr: 'À confirmer par l’agence' };
const HOURS_PLACEHOLDER = /REMPLIR|FILL ME|TODO|XXXX|\bXX\b|\.\.\./i;

function applyDraftDefaults(agency) {
  const a = JSON.parse(JSON.stringify(agency));
  const hoursOk = a.hours && typeof a.hours.ar === 'string' && typeof a.hours.fr === 'string'
    && a.hours.ar.trim() && a.hours.fr.trim() && !HOURS_PLACEHOLDER.test(a.hours.ar + ' ' + a.hours.fr);
  if (!hoursOk) a.hours = { ...DRAFT_HOURS };
  for (const p of a.packages || []) {
    if (!p.madinah || typeof p.madinah !== 'object') p.madinah = { distance_m: 0 };
    if (!Number.isInteger(p.madinah.stars) || p.madinah.stars < 1 || p.madinah.stars > 5) p.madinah.stars = 0;
  }
  if (!Number.isInteger(a.deposit_dzd) || a.deposit_dzd <= 0) a.deposit_dzd = 0;
  if (!Number.isInteger(a.balance_days_before) || a.balance_days_before <= 0) a.balance_days_before = 0;
  a._note = 'DRAFT — pending agency confirmation; do not show to the agency until complete.';
  return a;
}

function draftBanner(count) {
  return `<div role="status" style="background:#fff3cd;color:#664d03;padding:10px 14px;text-align:center;font:600 13px/1.5 system-ui,sans-serif;border-bottom:1px solid #ffe69c;direction:rtl">مسودة داخلية — ${count} حقول قيد التأكيد. لا تُعرض على الوكالة قبل اكتمالها.</div>`;
}

function staleBanner(dates) {
  return `<div role="status" style="background:#f8d7da;color:#842029;padding:10px 14px;text-align:center;font:600 13px/1.5 system-ui,sans-serif;border-bottom:1px solid #f5c2c7;direction:rtl">تنبيه: موعد سفر فائت — ${dates.join('، ')}. لا تُعرض هذه الأسعار على الزبون قبل التحديث.</div>`;
}

function build({ agencyFile, outDir, agency: providedAgency, allowIncomplete = false, staleDepartures = [] }) {
  const dir = __dirname;
  const template = fs.readFileSync(path.join(dir, 'demo.template.html'), 'utf8');
  const engine = fs.readFileSync(path.join(dir, 'engine.js'), 'utf8');
  const agency = providedAgency || JSON.parse(fs.readFileSync(agencyFile, 'utf8'));

  const check = allowIncomplete ? validateForDraft(agency) : validate(agency);
  if (!check.ok) {
    const errors = check.fatal || check.errors || [];
    const e = new Error('agency data not usable:\n  - ' + errors.join('\n  - '));
    e.validation = check;
    throw e;
  }
  if (engine.includes('</script')) throw new Error('engine.js must not contain </script');
  const data = allowIncomplete ? applyDraftDefaults(agency) : agency;
  // JSON inside a <script> block: "<" is escaped so "</script" or "<!--" can never close or open anything
  const agencyJson = JSON.stringify(data).replace(/</g, '\\u003c');

  let html = template
    .replace('/*AGENCY_JSON*/', () => agencyJson)
    .replace('/*ENGINE_JS*/', () => engine);
  for (const marker of ['/*AGENCY_JSON*/', '/*ENGINE_JS*/']) {
    if (html.includes(marker)) throw new Error('marker not replaced: ' + marker);
  }
  if (allowIncomplete) {
    if (!html.includes('<body>')) throw new Error('template has no <body> to carry the draft banner');
    html = html.replace('<body>', '<body>\n' + draftBanner((check.incomplete || []).length));
  }
  if (staleDepartures.length) {
    if (!html.includes('<body>')) throw new Error('template has no <body> to carry the stale banner');
    html = html.replace('<body>', '<body>\n' + staleBanner(staleDepartures));
  }
  fs.mkdirSync(outDir, { recursive: true });
  const out = path.join(outDir, 'index.html');
  fs.writeFileSync(out, html, 'utf8');
  return { out, bytes: html.length, warnings: check.warnings, status: allowIncomplete ? 'DRAFT_INCOMPLETE' : check.status, incomplete: check.incomplete || [], stale_departures: staleDepartures };
}

if (require.main === module) {
  const agencyFile = path.resolve(arg('--agency') || path.join(__dirname, 'agency_example.json'));
  const outDir = path.resolve(arg('--out') || path.join(__dirname, 'demo'));
  const allowIncomplete = process.argv.includes('--allow-incomplete');
  try {
    const r = build({ agencyFile, outDir, allowIncomplete });
    for (const w of r.warnings) console.log('WARNING:', w);
    for (const e of r.incomplete) console.log('INCOMPLETE:', e);
    console.log('wrote', r.out, r.bytes, 'bytes', '(' + r.status + ')');
  } catch (e) {
    console.error(e.message);
    process.exit(1);
  }
}
module.exports = { build };
