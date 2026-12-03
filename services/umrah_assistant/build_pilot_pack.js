const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { validate } = require('./validate_agency.js');
const { build } = require('./build_demo.js');

const ROOT = path.resolve(__dirname, '..', '..');

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  })[c]);
}

function listItems(value) {
  const items = Array.isArray(value) ? value : [value];
  return items.map((item) => `<li>${esc(item)}</li>`).join('');
}

function money(value) {
  if (!Number.isInteger(value)) return esc(value);
  return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
}

function sha256(value) {
  return crypto.createHash('sha256').update(value).digest('hex');
}

function externalResources(html) {
  const patterns = [
    /<(?:script|img|iframe|link|audio|video|source)\b[^>]*\b(?:src|href)\s*=\s*["']\s*https?:/i,
    /url\(\s*["']?\s*https?:/i,
    /@import\s+(?:url\()?\s*["']?\s*https?:/i
  ];
  return patterns.some((pattern) => pattern.test(html));
}

function safeSlug(value) {
  return String(value).toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'agency';
}

function packageRows(agency) {
  return (agency.packages || []).map((p) => {
    const makkah = `${p.makkah?.stars ?? '?'}★ / ${p.makkah?.distance_m ?? '?'} م`;
    const madinah = `${p.madinah?.stars ?? '?'}★ / ${p.madinah?.distance_m ?? '?'} م`;
    return `<tr>
      <td><strong>${esc(p.names?.ar)}</strong><br><span class="muted">${esc(p.names?.fr)}</span><br><code>${esc(p.id)}</code></td>
      <td>${esc(p.days)}</td>
      <td>${money(p.price_dzd)} دج</td>
      <td>${esc(p.room?.ar)}<br><span class="muted">${esc(p.room?.fr)}</span></td>
      <td>${esc(makkah)}</td>
      <td>${esc(madinah)}</td>
      <td>${esc(p.meals?.ar)}<br><span class="muted">${esc(p.meals?.fr)}</span></td>
      <td><input type="checkbox" aria-label="reviewed"></td>
    </tr>`;
  }).join('');
}

function departureRows(agency) {
  return (agency.departures || []).map((d) => `<tr>
    <td>${esc(d.date)}</td>
    <td>${esc((d.packages || []).join(', '))}</td>
    <td><input type="checkbox" aria-label="reviewed"></td>
  </tr>`).join('');
}

function bilingualList(title, value) {
  return `<section>
    <h2>${esc(title)}</h2>
    <div class="cols">
      <div><h3>عربي</h3><ul>${listItems(value?.ar)}</ul></div>
      <div><h3>FR</h3><ul>${listItems(value?.fr)}</ul></div>
    </div>
  </section>`;
}

function checklistHtml(agency, meta) {
  const simulation = agency._status === 'SIMULATION';
  const warning = simulation
    ? '<p class="warn">SIMULATION: بيانات وهمية. لا تُعرض أمام وكالة حقيقية.</p>'
    : '';
  return `<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>مراجعة بيانات ${esc(agency.name?.ar)} — حزمة طيار</title>
<style>
  :root { --ink:#1a1a1a; --muted:#666; --line:#d9d9d9; --bg:#faf9f6; --accent:#0f5c4a; --warn:#8a5a00; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,"Segoe UI",Tahoma,sans-serif; background:var(--bg); color:var(--ink); line-height:1.55; }
  header { background:var(--accent); color:#fff; padding:14px 18px; }
  header h1 { font-size:1.15rem; margin:0 0 4px; }
  header p { margin:0; font-size:.85rem; opacity:.95; }
  main { max-width:1100px; margin:0 auto; padding:18px; }
  h2 { font-size:1rem; margin:18px 0 8px; border-bottom:1px solid var(--line); padding-bottom:6px; }
  h3 { font-size:.85rem; margin:0 0 4px; color:var(--muted); }
  table { width:100%; border-collapse:collapse; background:#fff; font-size:.85rem; }
  th,td { border:1px solid var(--line); padding:7px 8px; vertical-align:top; text-align:right; }
  th { background:#f1efe9; }
  code { background:#eee; padding:1px 5px; border-radius:5px; font-size:.8em; direction:ltr; display:inline-block; }
  .muted { color:var(--muted); font-size:.8rem; }
  .cols { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
  .cols ul { margin:0; padding-right:18px; }
  .meta { display:grid; grid-template-columns:repeat(2,1fr); gap:8px 18px; background:#fff; border:1px solid var(--line); border-radius:10px; padding:12px; font-size:.9rem; }
  .meta div { border-bottom:1px dotted var(--line); padding:3px 0; }
  .warn { background:#fff4d6; border:1px solid #e6c56b; padding:10px 12px; border-radius:9px; color:var(--warn); font-weight:700; }
  .confirm { background:#fff; border:2px solid var(--accent); border-radius:10px; padding:14px; margin-top:18px; }
  .sign { margin-top:10px; }
  .sign td { height:38px; }
  footer { margin-top:18px; color:var(--muted); font-size:.8rem; border-top:1px solid var(--line); padding-top:10px; }
  @media print { body { background:#fff; } header { color:#000; background:#fff; border-bottom:2px solid #000; } main { max-width:none; padding:0; } .warn { border:1px solid #000; } }
  @media (max-width:700px) { .cols,.meta { grid-template-columns:1fr; } }
</style>
</head>
<body>
<header>
  <h1>مراجعة بيانات الوكالة قبل عرض الديمو</h1>
  <p>حزمة طيار محلية — لا تُنشر، ولا تُرسل، ولا تحتوي بيانات زبائن.</p>
</header>
<main>
  ${warning}
  <section class="meta">
    <div><strong>الوكالة:</strong> ${esc(agency.name?.ar)}</div>
    <div><strong>Nom:</strong> ${esc(agency.name?.fr)}</div>
    <div><strong>المدينة:</strong> ${esc(agency.city?.ar)}</div>
    <div><strong>الهاتف:</strong> ${esc(agency.phone)}</div>
    <div><strong>ساعات العمل:</strong> ${esc(agency.hours?.ar)}</div>
    <div><strong>الطيران:</strong> ${esc(agency.flight?.ar)}</div>
    <div><strong>الحالة:</strong> ${esc(agency._status)}</div>
    <div><strong>تاريخ الحزمة:</strong> ${esc(meta.generatedAt.slice(0, 10))}</div>
  </section>

  <section>
    <h2>الباقات</h2>
    <table>
      <thead><tr><th>الباقة</th><th>الأيام</th><th>السعر/شخص</th><th>الغرفة</th><th>مكة</th><th>المدينة</th><th>الوجبات</th><th>راجعتها</th></tr></thead>
      <tbody>${packageRows(agency)}</tbody>
    </table>
  </section>

  <section>
    <h2>مواعيد السفر</h2>
    <table>
      <thead><tr><th>التاريخ</th><th>الباقات</th><th>راجعته</th></tr></thead>
      <tbody>${departureRows(agency)}</tbody>
    </table>
  </section>

  ${bilingualList('ما يشمله السعر', agency.includes)}
  ${bilingualList('ما لا يشمله', agency.excludes)}
  ${bilingualList('الوثائق المطلوبة', agency.documents)}
  ${bilingualList('طرق الدفع', agency.payment_methods)}
  ${bilingualList('خطوات الحجز', agency.booking_steps)}

  <section>
    <h2>المال والملاحظات</h2>
    <table>
      <tbody>
        <tr><th>التسبيق للشخص</th><td>${money(agency.deposit_dzd)} دج</td></tr>
        <tr><th>باقي المبلغ قبل السفر</th><td>${esc(agency.balance_days_before)} يوم</td></tr>
        <tr><th>ملاحظة الوثائق</th><td>${esc(agency.documents_note?.ar)}</td></tr>
        <tr><th>ملاحظة المقاعد</th><td>${esc(agency.seats_note?.ar)}</td></tr>
      </tbody>
    </table>
  </section>

  <section class="confirm">
    <h2>تأكيد المالك قبل الاستخدام</h2>
    <p>أقر بأنني راجعت الأسعار والمواعيد والوثائق أعلاه، وأوافق على استخدامها في ديمو تجريبي غير منشور. التعديلات تُرسل قبل أي استعمال.</p>
    <table class="sign">
      <tbody>
        <tr><th>الاسم والوظيفة</th><td></td><th>التاريخ</th><td></td></tr>
        <tr><th>التوقيع</th><td></td><th>ملاحظات</th><td></td></tr>
      </tbody>
    </table>
  </section>

  <footer>
    خصوصية الطيار: البيانات هنا بيانات الوكالة فقط، وليست بيانات زبائن. الديمو يعمل محلياً بلا شبكة. لا يُنشر ولا يُرسل إلى أي شخص. تُحذف الحزمة عند طلب الوكالة.
  </footer>
</main>
</body>
</html>`;
}

function readmeText(agency, meta) {
  return `حزمة طيار محلية — ${agency.name?.ar || 'الوكالة'}

الملفات:
- demo/index.html : الديمو المخصص (يعمل بلا إنترنت).
- checklist.html : قائمة مراجعة قابلة للطباعة، يوقعها المالك قبل الاستخدام.
- README.txt : هذا الملف.
- manifest.json : بصمات الملفات وحالة الفحص.

العرض في 3 دقائق:
1. اسأل: كم سؤالاً يتكرر يومياً عن السعر/الوثائق/المواعيد؟ ومن يرد بعد ساعات العمل؟
2. افتح demo/index.html وجرّب: شحال سعر العمرة؟ / واش لازم من وثائق؟ / غالي بزاف / نحب نحجز.
3. قل: هذه نسخة ببياناتكم؛ راجعوا checklist.html. أي تعديل نعيد بناءه قبل أي استعمال.
4. اعرض تجربة قصيرة (7 أيام لوكالة واحدة) بلا نشر وبلا ربط واتساب. لا تعد بأرقام مبيعات.

قواعد:
- لا بيانات زبائن في هذه الحزمة. بيانات الوكالة فقط.
- لا تنشر الحزمة ولا ترفعها إلى git؛ مجلد agencies مستبعد.
- لا ترسل رسائل خارجية من داخل الديمو.
- الديمو يجيب فقط من الملف؛ لا يخترع سعراً ولا يخفّض.
- إن كانت الحالة SIMULATION، لا تعرضها أمام وكالة حقيقية.

إعادة البناء بعد تعديل بيانات الوكالة:
node services/umrah_assistant/build_pilot_pack.js --agency ${meta.agencyFile} --out ${meta.outDir}

الفحص المرجعي:
node services/umrah_assistant/validate_agency.js ${meta.agencyFile}
`;
}

function buildPilotPack({ agencyFile, outDir, generatedAt = new Date().toISOString() }) {
  const source = path.resolve(agencyFile);
  const target = path.resolve(outDir);
  const agency = JSON.parse(fs.readFileSync(source, 'utf8'));
  const check = validate(agency);
  if (!check.ok) {
    const error = new Error('agency data not usable:\n  - ' + check.errors.join('\n  - '));
    error.validation = check;
    throw error;
  }

  fs.mkdirSync(target, { recursive: true });
  const demo = build({ agencyFile: source, outDir: path.join(target, 'demo') });
  const demoHtml = fs.readFileSync(demo.out, 'utf8');
  const meta = { generatedAt, agencyFile: source, outDir: target };
  const checklistPath = path.join(target, 'checklist.html');
  const readmePath = path.join(target, 'README.txt');
  const manifestPath = path.join(target, 'manifest.json');

  fs.writeFileSync(checklistPath, checklistHtml(agency, meta), 'utf8');
  fs.writeFileSync(readmePath, readmeText(agency, meta), 'utf8');

  const manifest = {
    schema: 1,
    generated_at: generatedAt,
    agency_file: path.relative(ROOT, source) || source,
    agency_sha256: sha256(fs.readFileSync(source)),
    status: check.status,
    warnings: check.warnings,
    no_network: !externalResources(demoHtml),
    no_publish: true,
    no_send: true,
    demo: {
      file: 'demo/index.html',
      bytes: Buffer.byteLength(demoHtml, 'utf8'),
      sha256: sha256(demoHtml)
    },
    files: ['demo/index.html', 'checklist.html', 'README.txt', 'manifest.json']
  };
  fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf8');

  return { outDir: target, demo, manifest };
}

function arg(name) {
  const index = process.argv.indexOf(name);
  return index > -1 ? process.argv[index + 1] : null;
}

if (require.main === module) {
  const agencyArg = arg('--agency');
  if (!agencyArg) {
    console.error('usage: node build_pilot_pack.js --agency <agency.json> [--out <dir>]');
    process.exit(2);
  }
  const agencyFile = path.resolve(agencyArg);
  const slug = safeSlug(path.basename(agencyFile, path.extname(agencyFile)));
  const outDir = path.resolve(arg('--out') || path.join(__dirname, 'agencies', `${slug}_pilot`));
  try {
    const result = buildPilotPack({ agencyFile, outDir });
    for (const warning of result.manifest.warnings) console.log('WARNING:', warning);
    console.log('wrote pilot pack:', result.outDir);
    console.log('demo:', result.demo.out, result.demo.bytes, 'bytes');
    console.log('checklist:', path.join(result.outDir, 'checklist.html'));
    console.log('no external resources:', result.manifest.no_network);
  } catch (error) {
    console.error(error.message);
    process.exit(1);
  }
}

module.exports = { buildPilotPack, checklistHtml, externalResources };
