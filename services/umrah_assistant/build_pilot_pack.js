const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { validate, validateForDraft } = require('./validate_agency.js');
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
  const formatted = String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return `<span dir="ltr">${formatted}</span>`;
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

function staleDepartures(agency, asOf) {
  const day = String(asOf || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return [];
  return (agency.departures || [])
    .map((d) => d && d.date)
    .filter((date) => /^\d{4}-\d{2}-\d{2}$/.test(date || '') && date < day);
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
  const draft = meta.draft
    ? `<p class="warn">مسودة داخلية — ${meta.incomplete?.length || 0} حقول قيد التأكيد. لا تُعرض على الوكالة قبل اكتمالها.</p>`
    : '';
  const stale = meta.staleDepartures?.length
    ? `<p class="warn">⚠ موعد سفر فائت: ${esc(meta.staleDepartures.join('، '))} — الديمو يعرض رحلة مضت. حدّث الموعد وأعد البناء قبل أي عرض.</p>`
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
  ${warning}${draft}${stale}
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
  const draftNote = meta.draft
    ? `\n⚠ مسودة داخلية — ${meta.incomplete?.length || 0} حقول قيد التأكيد. لا تُعرض على الوكالة قبل اكتمالها.\n`
    : '';
  const staleNote = meta.staleDepartures?.length
    ? `\n⚠ موعد سفر فائت: ${meta.staleDepartures.join(', ')} — لا تعرض الديمو قبل تحديث البرنامج.\n`
    : '';
  return `حزمة طيار محلية — ${agency.name?.ar || 'الوكالة'}
${draftNote}${staleNote}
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

const PLACEHOLDER = /REMPLIR|FILL ME|TODO|XXXX|\bXX\b|\.\.\.|…/i;

function fillValue(value) {
  if (value === null || value === undefined || value === '') return '<span class="fill">REMPLIR</span>';
  const text = String(value);
  return PLACEHOLDER.test(text) ? `<span class="fill">${esc(text)}</span>` : esc(text);
}

function listText(value) {
  const items = (Array.isArray(value) ? value : []).filter((item) => String(item).trim());
  return items.length ? items.map((item) => esc(item)).join('<br>') : '<span class="fill">REMPLIR</span>';
}

function collectPackageRows(agency) {
  const rows = (agency.packages || []).map((p) => {
    const price = Number.isInteger(p.price_dzd) && p.price_dzd > 0
      ? `${money(p.price_dzd)} دج`
      : '<span class="fill">REMPLIR</span>';
    const hotel = (h) => Number.isInteger(h?.stars) && h.stars >= 1 && h.stars <= 5 &&
      Number.isInteger(h?.distance_m) && h.distance_m >= 0
      ? `${h.stars}★ / ${h.distance_m} م`
      : '<span class="fill">REMPLIR</span>';
    return `<tr>
      <td>${fillValue(p.names?.ar)}<br><span class="muted">${fillValue(p.names?.fr)}</span><br><code>${fillValue(p.id)}</code></td>
      <td>${Number.isInteger(p.days) && p.days > 0 ? esc(p.days) : '<span class="fill">REMPLIR</span>'}</td>
      <td>${price}</td>
      <td>${fillValue(p.room?.ar)}<br><span class="muted">${fillValue(p.room?.fr)}</span></td>
      <td>${hotel(p.makkah)}</td>
      <td>${hotel(p.madinah)}</td>
      <td>${fillValue(p.meals?.ar)}<br><span class="muted">${fillValue(p.meals?.fr)}</span></td>
    </tr>`;
  });
  return rows.length ? rows.join('') : '<tr><td colspan="7" class="fill">لا باقات بعد</td></tr>';
}

function collectDepartureRows(agency) {
  const rows = (agency.departures || []).map((d) => `<tr>
    <td>${/^\d{4}-\d{2}-\d{2}$/.test(d.date || '') ? `<span dir="ltr">${esc(d.date)}</span>` : '<span class="fill">REMPLIR</span>'}</td>
    <td>${listText(d.packages)}</td>
  </tr>`);
  return rows.length ? rows.join('') : '<tr><td colspan="2" class="fill">لا مواعيد بعد</td></tr>';
}

function collectHtml(agency, errors, meta) {
  return `<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>جمع بيانات ${esc(agency.name?.ar || 'الوكالة')} — مسودة</title>
<style>
  :root { --ink:#1a1a1a; --muted:#666; --line:#d9d9d9; --bg:#faf9f6; --accent:#0f5c4a; --warn:#8a5a00; --fill:#8a5a00; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,"Segoe UI",Tahoma,sans-serif; background:var(--bg); color:var(--ink); line-height:1.55; }
  header { background:var(--accent); color:#fff; padding:14px 18px; }
  header h1 { font-size:1.15rem; margin:0 0 4px; }
  header p { margin:0; font-size:.85rem; opacity:.95; }
  main { max-width:1000px; margin:0 auto; padding:18px; }
  h2 { font-size:1rem; margin:18px 0 8px; border-bottom:1px solid var(--line); padding-bottom:6px; }
  table { width:100%; border-collapse:collapse; background:#fff; font-size:.85rem; }
  th,td { border:1px solid var(--line); padding:7px 8px; vertical-align:top; text-align:right; }
  th { background:#f1efe9; }
  code { background:#eee; padding:1px 5px; border-radius:5px; font-size:.8em; direction:ltr; display:inline-block; }
  .muted { color:var(--muted); font-size:.8rem; }
  .fill { color:var(--fill); font-weight:700; }
  .warn { background:#fff4d6; border:1px solid #e6c56b; padding:10px 12px; border-radius:9px; color:var(--warn); font-weight:700; }
  .meta { display:grid; grid-template-columns:repeat(2,1fr); gap:8px 18px; background:#fff; border:1px solid var(--line); border-radius:10px; padding:12px; font-size:.9rem; }
  .meta div { border-bottom:1px dotted var(--line); padding:3px 0; }
  .errors { background:#fff; border:1px solid var(--line); border-radius:10px; padding:10px 24px 10px 10px; }
  .errors li { margin:4px 0; }
  footer { margin-top:18px; color:var(--muted); font-size:.8rem; border-top:1px solid var(--line); padding-top:10px; }
  @media print { body { background:#fff; } header { color:#000; background:#fff; border-bottom:2px solid #000; } main { max-width:none; padding:0; } }
  @media (max-width:700px) { .meta { grid-template-columns:1fr; } }
</style>
</head>
<body>
<header>
  <h1>جمع بيانات الوكالة — ${esc(agency.name?.ar || 'مسودة')}</h1>
  <p>ورقة عمل محلية. ليست ديمو، ولا تُعرض على الوكالة كمنتج.</p>
</header>
<main>
  <p class="warn">هذه المسودة غير صالحة لبناء الديمو بعد. املأ الحقول الناقصة، ثم أعد الفحص. لا تخترع سعراً أو موعداً.</p>
  ${meta.staleDepartures?.length ? `<p class="warn">⚠ موعد سفر فائت: ${esc(meta.staleDepartures.join('، '))} — حدّث الموعد قبل بناء الديمو.</p>` : ''}

  <section class="meta">
    <div><strong>الوكالة:</strong> ${esc(agency.name?.ar)}</div>
    <div><strong>Nom:</strong> ${esc(agency.name?.fr)}</div>
    <div><strong>المدينة:</strong> ${esc(agency.city?.ar)}</div>
    <div><strong>الهاتف:</strong> <span dir="ltr">${esc(agency.phone)}</span></div>
    <div><strong>الحالة:</strong> ${esc(agency._status)}</div>
    <div><strong>تاريخ الورقة:</strong> <span dir="ltr">${esc(meta.generatedAt.slice(0, 10))}</span></div>
    <div><strong>ملاحظة المصدر:</strong> ${esc(agency._note || '—')}</div>
  </section>

  <section>
    <h2>ما ينقص حالياً (من المدقق)</h2>
    <ul class="errors">${errors.map((error) => `<li>${esc(error)}</li>`).join('')}</ul>
  </section>

  <section>
    <h2>أسئلة المكالمة أو الزيارة</h2>
    <ol>
      <li>كم باقة عمرة تبيعونها الآن؟ اسم كل باقة (عربي/فرنسي) ومدتها بالأيام.</li>
      <li>سعر الشخص لكل باقة بالدينار، ونوع الغرفة (ثنائية/ثلاثية/رباعية...).</li>
      <li>فندق مكة: عدد النجوم والمسافة بالمتر. وفندق المدينة كذلك.</li>
      <li>الوجبات المشمولة في كل باقة (فطور/عشاء...).</li>
      <li>مواعيد السفر المتاحة بصيغة سنة-شهر-يوم، وأي باقة تصلح لكل موعد.</li>
      <li>ما يشمله السعر وما لا يشمله، والوثائق المطلوبة، وطرق الدفع، وخطوات الحجز.</li>
      <li>التسبيق للشخص، وآخر موعد لدفع الباقي قبل السفر.</li>
      <li>ساعات العمل، ورقم يستلم عليه تنبيه الحجز إن وافق.</li>
    </ol>
  </section>

  <section>
    <h2>الباقات في المسودة</h2>
    <table>
      <thead><tr><th>الباقة</th><th>الأيام</th><th>السعر/شخص</th><th>الغرفة</th><th>مكة</th><th>المدينة</th><th>الوجبات</th></tr></thead>
      <tbody>${collectPackageRows(agency)}</tbody>
    </table>
  </section>

  <section>
    <h2>مواعيد السفر في المسودة</h2>
    <table>
      <thead><tr><th>التاريخ</th><th>الباقات</th></tr></thead>
      <tbody>${collectDepartureRows(agency)}</tbody>
    </table>
  </section>

  <section>
    <h2>القوائم والملاحظات</h2>
    <table>
      <tbody>
        <tr><th>ما يشمله السعر</th><td>${listText(agency.includes?.ar)}</td><td>${listText(agency.includes?.fr)}</td></tr>
        <tr><th>ما لا يشمله</th><td>${listText(agency.excludes?.ar)}</td><td>${listText(agency.excludes?.fr)}</td></tr>
        <tr><th>الوثائق المطلوبة</th><td>${listText(agency.documents?.ar)}</td><td>${listText(agency.documents?.fr)}</td></tr>
        <tr><th>طرق الدفع</th><td>${listText(agency.payment_methods?.ar)}</td><td>${listText(agency.payment_methods?.fr)}</td></tr>
        <tr><th>خطوات الحجز</th><td>${listText(agency.booking_steps?.ar)}</td><td>${listText(agency.booking_steps?.fr)}</td></tr>
        <tr><th>التسبيق للشخص</th><td colspan="2">${Number.isInteger(agency.deposit_dzd) && agency.deposit_dzd > 0 ? `${money(agency.deposit_dzd)} دج` : '<span class="fill">REMPLIR</span>'}</td></tr>
        <tr><th>باقي المبلغ قبل السفر</th><td colspan="2">${Number.isInteger(agency.balance_days_before) && agency.balance_days_before > 0 ? `${esc(agency.balance_days_before)} يوم` : '<span class="fill">REMPLIR</span>'}</td></tr>
        <tr><th>ملاحظة الوثائق</th><td colspan="2">${fillValue(agency.documents_note?.ar)}</td></tr>
        <tr><th>ملاحظة المقاعد</th><td colspan="2">${fillValue(agency.seats_note?.ar)}</td></tr>
      </tbody>
    </table>
  </section>

  <section>
    <h2>بعد جمع البيانات</h2>
    <ol>
      <li>املأ <code>${esc(meta.agencyFile)}</code>، أو استورد المسودة في <code>onboarding.html</code> ثم أكمل الناقص.</li>
      <li>شغّل <code>node services/umrah_assistant/validate_agency.js ${esc(meta.agencyFile)}</code> حتى ينجح.</li>
      <li>شغّل <code>node services/umrah_assistant/build_pilot_pack.js --agency ${esc(meta.agencyFile)}</code>.</li>
    </ol>
  </section>

  <footer>
    خصوصية: بيانات وكالة فقط، وليست بيانات زبائن. لا تُنشر هذه الورقة ولا تُرسل إلى أي شخص. تُحذف عند طلب الوكالة.
  </footer>
</main>
</body>
</html>`;
}

function buildCollectionSheet({ agencyFile, outDir, generatedAt = new Date().toISOString() }) {
  const source = path.resolve(agencyFile);
  const target = path.resolve(outDir);
  const agency = JSON.parse(fs.readFileSync(source, 'utf8'));
  const check = validate(agency);
  if (check.ok) throw new Error('agency data is valid; build the pilot pack instead of a collection sheet');

  fs.mkdirSync(target, { recursive: true });
  const stale = staleDepartures(agency, generatedAt);
  const meta = { generatedAt, agencyFile: path.relative(ROOT, source) || source, outDir: target, staleDepartures: stale };
  const collectPath = path.join(target, 'collect.html');
  const manifestPath = path.join(target, 'manifest.json');
  const html = collectHtml(agency, check.errors, meta);
  fs.writeFileSync(collectPath, html, 'utf8');

  const manifest = {
    schema: 1,
    generated_at: generatedAt,
    agency_file: path.relative(ROOT, source) || source,
    agency_sha256: sha256(fs.readFileSync(source)),
    status: 'INCOMPLETE',
    errors: check.errors,
    warnings: check.warnings,
    stale_departure: stale.length > 0,
    stale_departures: stale,
    no_network: !externalResources(html),
    no_publish: true,
    no_send: true,
    no_demo: true,
    files: ['collect.html', 'manifest.json']
  };
  fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf8');
  return { outDir: target, collect: collectPath, manifest };
}

function buildPilotPack({ agencyFile, outDir, generatedAt = new Date().toISOString(), allowIncomplete = false }) {
  const source = path.resolve(agencyFile);
  const target = path.resolve(outDir);
  const agency = JSON.parse(fs.readFileSync(source, 'utf8'));
  const check = allowIncomplete ? validateForDraft(agency) : validate(agency);
  if (!check.ok) {
    const errors = check.fatal || check.errors || [];
    const error = new Error('agency data not usable:\n  - ' + errors.join('\n  - '));
    error.validation = check;
    throw error;
  }

  fs.mkdirSync(target, { recursive: true });
  const stale = staleDepartures(agency, generatedAt);
  const demo = build({ agencyFile: source, outDir: path.join(target, 'demo'), allowIncomplete, staleDepartures: stale });
  const demoHtml = fs.readFileSync(demo.out, 'utf8');
  const meta = { generatedAt, agencyFile: source, outDir: target, draft: allowIncomplete, incomplete: check.incomplete || [], staleDepartures: stale };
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
    status: allowIncomplete ? 'DRAFT_INCOMPLETE' : check.status,
    draft: Boolean(allowIncomplete),
    incomplete: check.incomplete || [],
    warnings: check.warnings,
    stale_departure: stale.length > 0,
    stale_departures: stale,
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
    console.error('usage: node build_pilot_pack.js --agency <agency.json> [--out <dir>] [--collect] [--allow-incomplete]');
    process.exit(2);
  }
  const agencyFile = path.resolve(agencyArg);
  const collect = process.argv.includes('--collect');
  const allowIncomplete = process.argv.includes('--allow-incomplete');
  const slug = safeSlug(path.basename(agencyFile, path.extname(agencyFile)));
  const outDir = path.resolve(arg('--out') || path.join(__dirname, 'agencies', `${slug}_${collect ? 'collect' : 'pilot'}`));
  const agenciesRoot = path.join(__dirname, 'agencies') + path.sep;
  if (!outDir.startsWith(agenciesRoot)) {
    console.warn('WARNING: output is outside services/umrah_assistant/agencies; do not commit agency data.');
  }
  try {
    if (collect) {
      const result = buildCollectionSheet({ agencyFile, outDir });
      for (const warning of result.manifest.warnings) console.log('WARNING:', warning);
      if (result.manifest.stale_departure) console.log('STALE DEPARTURE:', result.manifest.stale_departures.join(', '));
      console.log('wrote collection sheet:', result.collect);
      console.log('errors to collect:', result.manifest.errors.length);
      console.log('no external resources:', result.manifest.no_network);
    } else {
      const result = buildPilotPack({ agencyFile, outDir, allowIncomplete });
      for (const warning of result.manifest.warnings) console.log('WARNING:', warning);
      if (result.manifest.stale_departure) console.log('STALE DEPARTURE:', result.manifest.stale_departures.join(', '));
      for (const item of result.manifest.incomplete) console.log('INCOMPLETE:', item);
      console.log('wrote pilot pack:', result.outDir, '(' + result.manifest.status + ')');
      console.log('demo:', result.demo.out, result.demo.bytes, 'bytes');
      console.log('checklist:', path.join(result.outDir, 'checklist.html'));
      console.log('no external resources:', result.manifest.no_network);
    }
  } catch (error) {
    console.error(error.message);
    process.exit(1);
  }
}

module.exports = { buildPilotPack, buildCollectionSheet, checklistHtml, collectHtml, externalResources };
