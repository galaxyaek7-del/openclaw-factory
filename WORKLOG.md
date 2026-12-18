# سجل العمل — حلقة Galaxy Forge الذاتية

## التنسيق
كل إدخال: التاريخ (UTC) + ما نُفِّذ + مخرج الأمر الحقيقي + حالة الالتزام (commit hash) + ملاحظات.

## المدخلات

### 2026-11-18 — بدء الميثاق الذاتي
- كُتِب AUTONOMY_CHARTER.md و WORKLOG.md و TASKS.md (لم تكن موجودة).
- جارٍ بناء البنود السبعة تباعاً (انظر TASKS.md). كل بند يُثبت بمخرج أمر حقيقي ثم يُرتّب (commit).

### 2026-11-18 — جلسة التشغيل والإصلاح (OpenCode)
- التشغيل: الخادم والحلقة كانا متوقفين منذ 2026-11-15. أُعيدا تحت `scripts/supervisor.js`؛ `/health` حي، والـtick تقدّم عبر golden_hunter_tick. (إثبات: `supervisor.log` spawn 20:18:06Z و20:19:42Z، `data/factory_state.json`)
- Pinterest: تحقّق حي من اللوح `Small Business Finance Tools` (id 1106619008379856440، عام). أُعيد توليد الطابور بمواعيد مستقبلية: 93 READY من 2026-11-19، 12 محجوب بسبب صور غير عامة، 16 مرفوض. لا إرسال. (أمر: `python scripts/pinterest_queue.py --start 2026-11-19 --hour 10`)
- دوران السجلات: أُضيف `rotateLoopLog()` في `factory_loop.js` مع `FACTORY_LOOP_LOG_MAX_BYTES` (8MB) و`FACTORY_LOOP_LOG_KEEP` (3)؛ اختبار جديد `tests/test_factory_loop_log_rotation.js` (5 حالات) ونجح مع `test_factory_loop_lock.js` (13 ناجح). دوران الملف الحقيقي: 19,465,370 بايت → `factory_loop.log.1`.
- Gumroad: تدقيق الـ21 `UPLOAD_COMPLETED` عبر API للقراءة فقط: 0/21 منشور، 16 ملف رفيع <10KB، 1 بلا ملف، 1 منتج اختبار، 3 ذات محتوى معتبر. التقرير: `reports/GUMROAD_UPLOAD_COMPLETED_AUDIT_2026-11-18.md`.
- الحوكمة: `docs/claude_md/08_governance_precedence.md` (ترتيب الأسبقية + 10 تقاطعات حقيقية + إصلاحات مقترحة). أُضيف سطره إلى فهرس CLAUDE.md. البند 3 في TASKS.md أصبح BLOCKED بانتظار ADR.
- Git: 185 commitاً غير مدفوع، 1,740 ملفاً غير متتبَّع، فحص أنماط أسرار على نطاق الـdiff = 0 مطابقة. `git add .` ممنوع؛ التصنيف في §4 من وثيقة الحوكمة.
- فُتح `FOUNDER_ACTIONS.md` بخمسة إجراءات (الموافقة على المسامير أولاً).

### 2026-11-19 — MCP للقراءة فقط + دفع المتأخرات + إصلاح indexnow
- MCP: أُضيفت 5 أدوات للقراءة فقط إلى `mcp_pilot/gf_readonly_server.py` (المجموع 12): `factory_status`، `tasks_status`، `test_status`، `revenue_evidence`، `recent_logs`. لا مسار من المستدعي، `.env` لا يُفتح. التوثيق: `docs/GF_MCP_SPEC.md`. الاختبارات: `tests/test_gf_mcp_tools.py` + تحديث القديم = 41 ناجح، 1 متخطى.
- أُصلح عيب قديم في اختبار الـjunction: `tests/write_guard.py` يعترض `os.rmdir`، فكان الـjunction يبقى ويفشل التشغيل التالي.
- indexnow: كان يُسجَّل فاشلاً 39 مرة/24س بينما البوابة ترفضه. الآن يفحص `check_platform_write` قبل أي عمل ويُرجع `action: blocked` بلا إرسال ولا كتابة. إثبات حي: `{"action":"blocked","detail":"search ping disabled..."}`. الاختبارات: `test_indexnow_auto.py` 9 ناجح.
- الدفع: فحص 901 blob مضاف في نطاق الـ185 commit لأنماط الأسرار = مطابقة واحدة وهمية (`gsk_ABCDEFGH...` في اختبار). `books/` يحتوي 58 صورة غلاف PNG فقط؛ **لا PDF/XLSX/ZIP متتبَّع** (الملفات المدفوعة محمية بـ.gitignore). الملف PDF الوحيد المتتبَّع هو `docs/umrah_demo/ONE_PAGER.pdf`.
- دُمج `origin/main` (15 commitاً من النشر التلقائي للموقع، صفر تغييرات كود) ثم دُفع `main`: `13a07ef9 → e3972309 → 741f8125`. الفروع: `feat/gf-mcp-agent-tools-public` = `32c50582`، `fix/indexnow-gated-not-failed` = `a020da6b`.
- **CI أحمر على `741f8125`**: 35 مهمة ناجحة، 1 فاشلة (خطوة «Python tests (a)»). أُعيد إنتاج الفشل على checkout نظيف: 12 اختباراً في `tests/test_affiliate_*` تقرأ ملفات غير متتبَّعة (`drafts/affiliate_portfolio/*`، `data/affiliate_revalidation_2026-09-21.json`). أُضيفت هذه الملفات (محتواها: روابط برامج عامة فقط، بلا معرّف شريك أو توكن أو بريد) والالتزام `68fe8e64`.
- بقي على checkout نظيف بعد الإضافة: مجموعة (a) 3 إخفاقات منطقية، (b) 3 إخفاقات + 13 خطأ (ملفات `books/batch12/*` المدفوعة مستثناة من git)، (c-d) إخفاق واحد + خطأان (`data/access_bridge.json`، `data/publish_queue.json`). أي أن ~20 اختباراً متتبَّعاً يعتمد على ملفات غير متتبَّعة — عيب قائم في المستودع كشفه الدفع، لا علاقة له بتعديلات هذه الجلسة.
- `agent_product_chain`: 3 محاولات فاشلة اليوم (`scout_brief ... output did not satisfy the step contract`، مخرجات 105 حرفاً من `openai/gpt-oss-20b`) ثم توقف حتى الغد. لا يُخزَّن محتوى المخرجات، فيتعذّر تشخيص الشكل.
- `connector_intake`: أقدم من 48 ساعة (259 ساعة). لا يمكن تحديثه في هذه الجلسة (لا Metricool/Gmail connector).

### 2026-12-06 — تنفيذ معيار القتل C1 + إصلاح صدق حالة الأذرع + أدلة 72 ساعة (Claude Code)
- C1 (معيار القتل، `config/kill_criteria.json`): المعيار مُشغَّل بالقياس الحقيقي (0 نقرة، `pin_clicks_measured=true`)؛ نُفِّذ إجراء if_missed المعتمد: مراجعة نصوص/صور الدبابيس، وتركيز 5 منتجات لمشترٍ واحد، وفحص الروابط. الاختيار: B14-001 $19، B14-006 $15، B18-009 $29، B15-002 $15، B18-001 $49 (كلها QA_PASS/LIVE/PUBLIC_LISTING_VERIFIED/0 مبيعات، تحقّق 2026-12-06 من `data/distribution_offers.json`). الروابط 5/5 HTTP 200 والصور 5/5 HTTP 200. أُضيفت 5 صفوف إلى `data/pinterest_manual_posts.jsonl` (26→31، مواعيد 12-07..12-11 بتوقيت حساب Pinterest، تفويض المؤسس موثّق في الصف). التقرير: `reports/first_revenue/11_C1_PIN_CONCENTRATION_REVIEW.md`. لا نشر — الإرسال عبر متصفح المؤسس (قرار D1).
- سلسلة القياس: آخر قياس حقيقي Pinterest يوم 2026-11-08 (`measured:true`، دبوسان، 0 نقرة)؛ `data/connector_intake.jsonl` قديم ~212 ساعة → التحديث مقفل (لا جلسة موصل). موعد C2: 2026-12-11 ويستلزم قياساً جديداً قبله.
- إصلاح صدق (Truth First): `business_arms.py` كان يدّعي لـ micro_b2b «no offer page is published» بينما `customer_site/service-spreadsheet-cleanup-pilot.html` منشور فعلاً (في sitemap.xml ومرتبط من الفهرس). أُضيفت `_published_site_page()` و `_inquiry_count()` و `_micro_b2b_cfg()` تُحسب عند الاستدعاء؛ العدّاد يستبعد سجلات `record: review` وعلامات الاختبار (السجل يحوي مprobe مُغلقاً واحداً و0 استفسارات حقيقية). الحالة تبقى PARTIAL. الاختبارات: 36 ناجحاً (arm*) + 15 (inquiry_intake)؛ `validate_arm_states` = []؛ أُعيد توليد `data/business_arms_state.json` (المجموع: 7 PARTIAL + 1 BLOCKED).
- أدلة البند 7 (72 ساعة): المهمة `GalaxyForge-Factory-Autostart` حالة Prêt، `data/heartbeat.json` حيّ (عمر ~5 دقائق)، **325 سجل دورة JSON خلال 72 ساعة** (70 في `factory_loop.log` + 255 في `.1`) → صُفّ البند في TASKS.md. البندون المتبقيان غير المُنجزين كلهما باب مؤسس (إعادة تشغيل Windows #5، تنبيهات Telegram) أو محجوب بقاعدة معمارية (autopilot البند 3).
- الوصول (OBSERVED): حركة GitHub Pages 14 يوماً = 8 مشاهدات كلها تصفّح المستودع، صفر زيارة للواجهة؛ صفحات الموقع غير مفهرسة في Google بينما صفحات Gumroad مفهرسة (بحث 2026-12-06)؛ IndexNow يعمل تلقائياً. التقرير التجميعي للمؤسس: `reports/first_revenue/12_PUBLICATION_BACKLOG.md`.
- **حاجز الازدواج بين المسارين (كود):** `pinterest_queue.py` يُ Held كل عرض موجود في `data/pinterest_manual_posts.jsonl` بحالة `HELD_MANUAL_POST` (دون استهلاك يوم جدول، ولا يمنع كتابة الطابور)؛ على السجل الحقيقي: **26 محجوباً + 89 جاهزاً + 16 مرفوضاً**؛ اختبار جديد +1 (19/19). اختُبر أيضاً: صفحات `b12-*.html` = 3 صفحات بيع حية (في الخريطة، مرتبطة، برابط شراء) + 7 مسودات `noindex` صحيحة خارج الخريطة → **لا عيب** (متسق مع T106/CYCLE103). **GoatCounter** (المراقب مبني على 126 صفحة، التفعيل بانتظار كود المؤسس) أُضيف إلى تقرير 12 وFOUNDER_ACTIONS كبوابة قياس زيارات حقيقية. سُجِّل إيضاح موصل `NEEDS_AUTH` (فحص401) في `data/connector_intake.jsonl` — جولة الطبيب: **صفر مشكلات وكيل**.
- لا إنفاق ولا نشر ولا رسائل خارجية ولا التزام git في هذه الجلسة؛ تغييرات محلية فقط حتى يطلب المؤسس الالتزام.
- **تنبيهات Telegram — تحقق وتثبيت (2026-12-06):** الأنواع الأربعة في البند 4 مبنية وفعّالة، والإرسال الحقيقي قائم أصلاً: تعطل الحلقة (`alertCrashRestart` في المشرف)، مهمة معطلة (`checkNeedsAttention` → Telegram عند أول انتقال نشط + حوادث resilience الحرجة)، انقطاع النبض (حارس التعليق يقتل عند 45 دقيقة — أصرَّ من ساعتين — ثم تنبيه إعادة تشغيل عبر نفس المسار)، وملخص يومي (`founder_digest` → `gf_ops.alerts`؛ `sent_day=2026-12-06` وقيد dedupe ناجح 07:01:52Z). صُفّ البند 4 في TASKS.md وسُجِّل تأكيد المؤسس في FOUNDER_ACTIONS.md. لم يلزم كود جديد.
- **البند 3 (autopilot) — لم يُبنَ (C3):** التحقق أثبت أن حجب ADR-157 ساري (`docs/claude_md/08_governance_precedence.md` C3)، والبناء يتطلب قرار مؤسس صريح. جُهِّزت مسودة القرار `OpenClaw_Brain/00_Governance/ADR-178-autopilot-unattended-agent-loop-DRAFT.md` (DRAFT — غير معتمدة، صفر كود) بالنطاق والضوابط الكاملة، وأُضيف قرار التوقيع كإجراء 6 في FOUNDER_ACTIONS.md. المتبقي بعد تثبيت البند 4: إعادة تشغيل Windows (مؤسس) + توقيع ADR-178.

### 2026-12-09 — السبب الجذري لقتل الحلقة + تنبيه المؤسس + صدق تقارير n8n/التوصيل + مسار server_errors (Claude Code)
- **سبب قتل الحلقة (مُفعَّل، 0 حوادث جديدة):** كل `hung_child_killed` الخمسة وقع في الثانية التي يخرج فيها Windows من modern standby (Kernel-Power 506/507): 12-09 06:45:41 (age 21608100)، 12-08 21:40:59، 12-08 16:34:27، 12-08 06:33:24، 12-08 02:29:50. الإصلاح في `scripts/supervisor.js`: دالة صافية `hangVerdict({ageMs,driftMs,intervalMs,staleMs})` + `SUSPENSION_DRIFT_FACTOR=3`؛ تجاوز 3× فترة الانتظار = تعليق عائم يخصم فجوة النوم من العمر (`awakeAgeMs`) بدل اتهام طفل سليم، و`hung_child_killed` يُسجَّل مع `age_ms/awake_age_ms/gap_ms/suspension`. اختبار جديد `tests/test_supervisor_hang_watchdog.js` = **13/13** (يشمل أزواج الحوادث الخمسة الحقيقية).
- **تنبيه المؤسس لا يضيع (مُفعَّل):** `lib/pending_founder_alerts.js` (JSONL في `data/founder_alerts_pending.jsonl`، تفرقة sha1، `MAX_ATTEMPTS=8`) + خطوة tick `founder_alert_retry` في `factory_loop.js`. السبب الحقيقي: 2026-12-09 06:45:56 فشل المساران 11 ثانية بعد إعادة الإقصاء والتنبيه ذهب بلا أثر — «لم يُبلَّغ المؤسس» و«بُلِّغ» كانا متطابقين على القرص. اختبارات **14/14**. ثغرة أمنية أثناء العمل: `blockedUnderTestRunner` اعتمد على `NODE_TEST_CONTEXT` فقط وهو لا يضبطه `node <file>` في البوابة → أُنشئ `underTestRunner()` يفحص أيضاً مسار `require.main` داخل `tests/`، ويُختبر بالطريقتين **5/5**.
- **صدق تقارير n8n:** `scripts/n8n_workflow_health.py` يصنّف `01_Market_Scout` كـ `MANUAL_ONLY` (مشغّل يدوي، صفر تنفيذ أبداً) بدل `UNKNOWN` مضلِّل؛ السبب «manual trigger, never executed». اختبارات **21/21**. `03_Production_Notify` يبقى `UNKNOWN` صادقاً (webhook لا يناديه أحد) — التفعيل تغيير منصة لا يخصني.
- **التوصيل:** `scripts/gumroad_delivery_audit.py` يطابق كل منتج بـ`data/delivery_integrity.json` → **`ZIP_CONTENTS_UNVERIFIED` 69 → 0** (`zip_contents_verified`: True 95 / None 42)، وتصحيح عدّاد الفشل إلى `len(zip_entries) < 2` لأن `n_promised` يعدّ تكرار الكلمات. ناتج حقيقي: products 137 / published 116 / `{"PREVIEW_FILE_DELIVERED":1,"PROMISES_SPREADSHEET_NOT_ATTACHED":2,"THIN_DELIVERABLE":18}`. اختبارات **22/22**.
- **بوابة الاختبارات (كانت تخلّف ثغرات):** أُضيف إلى `PY_TESTS`/`JS_TESTS`: كل اختبارات supervisor (**لم تكن مُدرَجة إطلاقاً** رغم أن المشرف هو من قتل الحلقة خمس مرات)، founder_alert، pending_founder_alerts، gumroad_delivery_audit، gf_mcp_tools، server_error_log. النتيجة: **602 passed/0 failed في 47 ملفاً + node 16/16** (كانت 579/46 + 15/15).
- **مسار `server_errors` — عيب مؤكد وأُصلح:** `LOG_SOURCES.server_errors` في `mcp_pilot/gf_readonly_server.py` يشير إلى `errors.log` لا يكتبه أي ملف في المستودع → أداة `recent_logs` كانت تعيد «log not found» في كل نداء منذ إطلاقها. أُنشئ `lib/server_error_log.js` (JSONL منظّم، تطابق الأشكال السرّية نفسه مع `mcp_pilot`، دوران حجم بسقف، وكل الدوال لا ترمي أبداً) + استدعاء `ensureLogFile()` عند إقلاع `server.js` + تسجيل في معالج الخطأ الأخير مع إبقاء `console.error`. الاختبار الحارس: كل مصدر في `LOG_SOURCES` يجب أن يملك كاتباً حقيقياً خارج `tests/` و`mcp_pilot/` بمطابقة حدود الكلمة `(?<![\w.])…(?![\w.])` — النسخة الأولى من الاختبار **كانت تُقرّئ نفسها** (ذكر `errors.log` داخل `writeFileSync` في ملف الاختبار) وتطابق `finance_errors.log` كـ`errors.log` بادئة نصية. إثبات mutation: على شجرة ما قبل الإصلاح = `[]` (يفشل)، الآن = `lib/server_error_log.js` (ينجح). **التحقق الحيّ:** بعد إعادة الإقلاع 12:34:08 يوجد `errors.log` و`recent_logs(server_errors)` = `status:OK, lines:[]` بدل الخطأ.
- **إعادة تشغيل نظيفة عبر `/STOP`:** إيقاف 11:33:50Z (child_exited_during_shutdown) → إقلاع 11:34:08Z: مراقبان 20732/20504 + server 14032 + loop 21976، لا `STOP` متبقٍ. `/health` = `warning` مع `status_source: reality` — الخلايا خضراء وReality Scorecard هو مصدر التحذير (تحققت أنه تصميم صواب في `server.js:6387` لا عيب). حزمة التحقق البينية 5/5 سليمة (صفر نشر).
- **فحوصات أثبتت أنها ليست أعطالاً (لم تُلمس):** `severity:'degraded'` في `lib/health_checks.js` = درجة تصعيد عند الفشل لا الحالة الحالية (يظهر مع `ok:true`)؛ `published_verified:0` صحيح لأن لا وظيفة بلغت `QUEUED` أصلاً؛ الـ18 `QA_FAILED` = نقص وسائط (9 صور Instagram، 7 فيديو، 2 حقوق) والمنصات الأربع غير متصلة أصلاً فلا يفتح إصلاحها شيئاً؛ 4 عروض تُنظر «معلّقة» تعيد 200 على الرابط القصير لكنها خارج الفهرس → `findings:0` على 116 منشور صحيح.
- لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية ولا ارتباط git في هذه الجلسة؛ تغييرات محلية فقط حتى يطلب المؤسس الالتزام.

### 2026-12-09 (جولة ثانية) — تثبيت الحارس، صدق رسائل الوكيل، وتوسيع البوابة + جولة الموصلات (Claude Code)

- **`lib/test_context.js` (جديد) + إعادة استخراج `underTestRunner`:** القاعدة «هل أنا تحت اختبار؟» كانت مكرَّرة داخل `lib/founder_alert.js` وستنسى عند أول نادٍ آخر. استُخرجت إلى `lib/test_context.js` (`NODE_TEST_CONTEXT` **أو** `require.main.filename` داخل `tests/`)، و`founder_alert.js` يستوردها ويُعيد تصديرها فيبقى واجهته كما هي. التحقق بعد الاستخراج: `test_founder_alert` 5/5، `test_agent_runtime` 18/18، `test_agent_kpis` 6/6 — **لا كسر**.
- **حارس تلوث السجل (`lib/agent_runtime.js::recordAgentExecution`):** كان الهدف الافتراضي `data/agent_executions.jsonl` — سجل إنتاج يقرأه الطبيب و`scripts/agent_kpis.py` كحقيقة مقيسة. نادٍ يُغفل `logPath` أثناء الاختبار كان يكتب هناك بصمت: **80 صفوف اصطناعية** (`retry-429` 24، `retry-429-fail` 28، `retry-contract` 28) أنتجها `tests/test_agent_chain_e2e.js` فقط، فأغالت عدّاد scout من 766 إلى 846. القاعدة الآن: `logPath` صريح يفوز دائماً، `AGENT_EXECUTION_LOG` يفوز دائماً، وبلا الاثنين تحت اختبار → **لا كتابة إطلاقاً** (تعيد `false`) بدل الافتراضي. الإنتاج (مثل `server.js:5056/5812`) لا يمرّر `logPath` ويسجل في الافتراضي كسابق.
  - **لم تُحذف الصفوف الـ80:** السجل ملتصق (append-only) وحذفه تزوير دليل. أُبقيت وأُثبِّت أنها اصطناعية؛ أثرها الحقيقي محصور في `exec`/`tokens` فقط — **الأعلام تأتي من `agent_tasks.jsonl` ولم تتأثر أبداً**.
- **إصلاح رسالة كاذبة (`lib/agent_runtime.js`):** كان يطبع `unknown agent: scout` بينما scout وكيل مسجَّل — المشكلة أن `step.config` لم يُمرَّر. الرسالة الآن `no agent config for <name>: pass config with a system prompt (AGENT_PROMPTS["<name>"])`. **سلوكياً محايد:** `failureKind()` في `lib/agent_chain.js:81` يطابق `429`/`rate limit`/`timeout`/`contract`/`empty` ولا يطابق النص الجديد → ما زال `error` وتأخير إعادة المحاولة نفسه. السجل القديم حمل الرسالة الخاطئة 12 مرة (2026-11-20) بينما scout كان يعمل في كل مكان آخر. اختباران جديدان في `tests/test_agent_runtime.js` (المجموع 20/20): تأكيد نص الرسالة الجديدة + رفض `recordAgentExecution` بلا `logPath` مع التأكد أن ملف الإنتاج **لم ينمو**.
- **البوابة توسّعت من 604/0 في 48 ملفاً إلى 637/0 في 52 ملفاً + node 21/21:** أُضيفت ملفات كانت تغطي كوداً عُدِّل أو اعتمد عليه ولا تُدرَج إطلاقاً: `test_start_factory_supervised`، `test_server_error_handler`، `test_server_crash_handlers`، `test_health_checks`، `test_agent_runtime`، `test_agent_chain_e2e` (هو مصدر الصفوف الاصطناعية نفسها)، `test_connector_registry`، `test_live_connectors`، `test_paddle_connector`، `test_payment_evidence_connector`.
  - **اكتشاف أثناء العدّ:** `test_connector_intake` و`test_metricool_payload` **كانتا مُدرَجَتَين أصلاً** (سطران 34 و38) — أضفتُهما نسخاً مكرِّرة فأظهرت البوابة 54 ملفاً و637 اختباراً بدل المتوقع 655. السبب: `run_gate()` لا يزيل التكرار في `len(files)`، وpytest يزيل مساراته المكررة في المجموع. حُذف التكرار فعاد العدّ مطابقاً: **604 + 33 = 637** و**48 + 4 = 52**.
- **جولة الموصلات (تفرضها العقيدة لكل جلسة) — نتيجة صادقة:** شُغّل `python scripts/connector_intake.py --summary` (exit 0). **لا يمكن إجراء قراءة حقيقية في هذه الجلسة:** `opencode.json` يحوي `mcp` = `gf_readonly` (مفعّل) + `gf_local` (معطّل) فقط — **لا خادم موصلات Metricool/Gmail مُهيّأ هنا**، والموصلات خادمات MCP تعمل داخل جلسة يملكها المؤسس. لم تُختلَع أي قراءة. آخر نتائج حقيقية المسجَّلة: `metricool` = **`NEEDS_AUTH`** (أبحاث 2026-12-06 و2026-12-08 كلاهما HTTP 401 على `/api/v2/brands`)، `gmail` حالة 2026-11-06 وآخر فحص بريد `sale_email_check` 2026-11-08 (**31 يوماً**)، `pin_metrics` 2026-11-08 (**745 ساعة** — وهي إشارة التعرّض المقاس الوحيدة)، `shopify` = `NEEDS_AUTH`، وباقي المصادر حالة 2026-11-06 (33 يوماً).
  - **تعارض سجلين موثّق:** `config/connectors.json` يقول `metricool: AUTHENTICATED` بتاريخ `probed_on: 2026-11-06` بينما سجل الاستقبال يقول `NEEDS_AUTH` بتاريخ 2026-12-08. الأحدث والأبحاث الفعلي هو الصحيح؛ لم أعدِّل السجل لأن قراءته الوحيدة عبر `connector_intake.py::registry()` للتحقق من تسجيل المصدر لا لحالة المصادقة، ولم يُطلب مني ذلك.
  - **فحص سجل الاستقبال:** 30 صفاً، **0 بلا `fetched_at`** — الشذوذ الظاهري كان خللاً في سكربت الفحص الخاص بي (نسيت إدماج المفتاح في قائمة الطباعة)، لا عيباً في البيانات.
- **جولة `scripts/doctor_round.py` شُغِّلت سابقًا (exit 0):** 4 بنود للمؤسس، صفر مشاكل وكيل، تحقّق `git {unpublished_commits:0, site_files_differ:0}`، أتمتة الشركة 62%، وكلفة الوكلاء $0.1085 / 663 نداء LLM. علَّم `scout: DEGRADED, CONTRACT_FAILURES` **تحقَّق أنه صادق** (36 فشلاً حقيقياً في `agent_tasks.jsonl`: 18 اتصال، 8 عقد، 6 حدود، 3 مهلة، 1 فارغ) — **ليس علامة كاذبة**، عكس ما افتُرض في الجولة الأولى.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية ولا ارتباط git في هذه الجلسة.

### 2026-12-09 (جولة ثالثة) — إغلاق فحوصات ما بعد البناء + تصحيح سجل الموصلات بحارس (Claude Code)

- **فحص `factory_loop` (الخطوة المتبقية من خطة ما بعد البناء):** `recent_logs(factory_loop)` = `status:OK` بـ18 سطراً، tick كل ~10 دقائق من 12:45 حتى 15:35 بلا انقطاع؛ `data/heartbeat.json` = `{at:2026-12-09T15:35:40Z, pid:21976, interval_ms:600000, phase:"end"}` عمر **176 ثانية**؛ `data/factory_state.json` `updated_at` = 15:35:40. **الحلقة سليمة بعد البوابة.** سطر `01_Market_Scout: MANUAL_ONLY` ظاهر حياً داخل التشخيص → إصلاح n8n يعمل في الإنتاج.
- **تحقيق `crashes_24h: 3` من `factory_status` — مُغلق، ليس عطلاً جديداً:** قراءة `supervisor.log` الكاملة أظهرت أن الثلاثة داخل 24 ساعة هي `child_exited_during_shutdown` @10:05:37 و@11:33:50 (جلستَي `/STOP` الخاصّتين بي) + `hung_child_killed` @06:45:41 (age 21608100) **الذي وقع قبل نشر إصلاح الحارس**. **لا `hung_child_killed` بعد 11:34:08.** لا يمكن إجبار الخروج من modern standby لاختبار الحارس حياً؛ الدليل = 5 حوادث مُعاد إنتاجها + 13 اختباراً.
- **تصحيح `config/connectors.json` (الصدق أولاً):** الملف يقول بتعاقده «`state` = ما أظهره بحث حيّ على `probed_on`»، لكنه كان يقول `metricool: AUTHENTICATED @ 2026-11-06` بينما سجل الاستقبال يحمل `NEEDS_AUTH` منذ **2026-12-06** (بحثان حقيقيان: HTTP 401 على `GET /api/v2/brands` بتاريخَي 12-06 و12-08). صُحّح إلى `NEEDS_AUTH` مع **`probed_on: "2026-12-08"` مُقترناً بالحالة** (شرط عقد الملف) + `state_detail` يوثّق الـ401 ومسار التجديد `scripts/setup_metricool.ps1`، وأُضيف إلى `_note` أن تاريخ المستوى الأعلى يغطي ما لا تاريخ له وأن **لا شيء يقرأ `state` لاتخاذ قرار** — `connector_intake.py::registry()` يستخدم قائمة المفاتيح فقط للتحقق من المصدر، فخطأ `state` يضلّل قارئاً لا المصنع. **لم يُغيَّر `probed_on` الأعلى (2026-11-06)** لأن بقية المدخلات ما زالت من ذلك البحث.
- **حارس يمنع تكرار التعارض (بإثبات mutation):** اختبار جديد `test_registry_state_never_over_claims_auth_against_a_newer_real_probe` في `tests/test_connector_intake.py` — للمدخلات التي يملكها السجل، إن كان أحدث `connector_status` في سجل الاستقبال يقول `NEEDS_AUTH`/`ERROR` بتاريخ **أقدم** من تاريخ بحث السجل، بينما السجل يقول `AUTHENTICATED` → **فشل**. يقارن بالمستوى الفرعي `probed_on` إن وُجد ثم الأعلى.
  - **الإثبات:** كالحال **PASS** (rc=0)؛ بعد إرجاع metricool إلى `AUTHENTICATED` **FAIL** (rc=1)؛ ثم أُعيد الملف سليماً (`restored: True`).
  - لم يكن افتراضاً: نفس الملف كان يقع في هذا العطب قبل التصحيح بدقائق.
- **البوابة النهائية: `python 638 passed/0 failed in 52 files; node 21/21 files ok`** (كانت 637 — الزيادة اختبار الحارس الجديد)، مُسجَّلة PASS.
- **جولة الموصلات كما تفرضها العقيدة — النتيجة الصادقة تبقى:** لا خادم موصلات (Metricool/Gmail) مُهيّأ في هذه الجلسة (`opencode.json`: `gf_readonly` مفعّل و`gf_local` معطّل فقط) فتعذّرت قراءة حيّة؛ لم تُختلَع أي قراءة. آخر نتائج حقيقية: metricool `NEEDS_AUTH`، gmail آخر فحص بيع 2026-11-08 (31 يوماً)، `pin_metrics` 745 ساعة (إشارة التعرّض الوحيدة المقاسة).
- **الصدق التجاري دون تغيير:** 137 منتجاً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية ولا ارتباط git.

### 2026-12-09 (جولة رابعة) — إغلاق فجوة تغطية البوابة: الأمن وبوابة المال (Claude Code)

- **قياس التغطية (كان الرقم الأول خاطئاً):** سكربت فحصي أول توقّف عند `]` داخل تعليق (`LOG_SOURCES["server_errors"]`) فأظهر 629 ملفاً غير مُدرَج. بعد التصحيح: **`PY_TESTS` = 52 مُدخلاً (كلها موجودة، صفر تكرار) من 675 ملف اختبار، و`JS_TESTS` = 21 من 130** → 623 بايثون و109 جافاسكربت غير مُدرَجة.
- **هذا صحيح بطبيعته:** البوابة مُنتقاة عمداً و`CLAUDE.md` يمنع تشغيل الحزمة الكاملة دفعة واحدة (استهلك ذاكرة عالٍ). **لم أُدرِج الـ623.** لكن القياس كشف فجوتين حقيقيتين كان يفترض أن يكونا داخل البوابة:
  1. **مجموعة الأمن بأكملها غير مُدرَجة** — تراجع أمني كان يُشحن بصمت.
  2. **بوابة المال/النشر غير مُدرَجة** — `write_guard`، `platform_write_gate`، `publish_queue_write_gate`، `publish_protection`، `release_gate`، `approve_products`، أيها ينكسر كان يمرّ دون أن تعرف البوابة.
- **22 ملفاً جديداً، كلها نُفِّذت وناجحة قبل إدراجها** (لم أُدرِج قائمة بلا تشغيل):
  - **بايثون — 11 ملفاً، 133 اختباراً + 11 subtests في 12.87 ثانية، صفر فشل:** `test_path_safety`، `test_publish_protection`، `test_release_gate`، `test_approve_products`، `test_gf_ops_smoke`، `test_write_guard`، `test_publish_queue_write_gate`، `test_platform_write_gate`، `test_connection_verifier`، `test_truth_first`، `test_reality_audit`.
  - **جافاسكربت — 11 ملفاً، كلها PASS:** `test_jsonl`، `test_factory_heartbeat_stop`، `test_factory_loop_log_rotation`، `test_health_trend`، `test_p0_security`، `test_login_security`، `test_security_p1`، `test_security_factory_qa_auth`، `test_index_html_xss_fix`، `test_ingestion_hardening`، `test_harden_file_acls`.
  - (ثلاثة ظهروا أولاً «MISSING» في فرع الـJS لأنها ملفات `.py` — وُجدت ونجحت في فرع البايثون.)
- **لماذا `test_factory_heartbeat_stop` مهمة تحديداً:** هو اختبار النبض الذي **يقرأه حارس التعليق** الذي أصلحناه هذه الجلسة — تراجع فيه يعيد فتح عطباً الأقدم (5 قتل).

- **البوابة النهائية: `python 771 passed/0 failed in 63 files; node 32/32 files ok`** — مطابق للتنبؤ بالضبط (638+133=771، 52+11=63، 21+11=32)، مُسجَّلة PASS.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية ولا ارتباط git.

### 2026-12-09 (جولة خامسة) — إثبات ربط `server_errors` فعلياً + تحليل نطاق الالتزام (Claude Code)

- **ثغرة متبقية أُغلقت: الاختبارات أثبتت الموديول لا الربط.** `tests/test_server_error_log.js` يُثبت سلوك `lib/server_error_log.js`، و`test_gf_mcp_tools.py` يُثبت أن لكل مصدر كاتباً — **لكن لا شيء أثبت أن `server.js` يستدعيه فعلاً**. وهو بالضبط الفجوة التي سرّبت `LOG_SOURCES.server_errors` ميتاً: موديول مُختبَر + مصدر مُسجَّل + لا نادٍ.
- **فحصت إن كان هناك مسار إنتاج يصل للمعالج — لا يوجد:**
  - `runActionSync` (`server.js:3215`) **يلتقط كل رمي** من `ACTION_REGISTRY` → لا يصل شيء منها.
  - المُرمي غير المحمي الوحيد `/api/factory/run` يستدعي `attributionOS.track({type:'sale'})` **قبل** الرمي → كان سيسجّل **بيعاً وهمياً**. ممنوع، فرفضته.
  - مسار 400 (`entity.parse.failed`) يعود **قبل** استدعاء السجل — سلوك صحيح، وأُثبِّته كاختبار.
- **الحل (بنمط موثَّق أصلاً في الملف):** حقل حقن `__OPENCLAW_TEST_FORCE_ERROR__=1` + `GET /__test/force-error` الذي يُمرِّر `next(err)`. نفس منطق `__OPENCLAW_TEST_FORCE_CRASH__` (سطر 8645) و`__OPENCLAW_TEST_EMIT_SHUTDOWN_SIGNAL__` (8693) الذين يشرحان تعليقهما: «الطريقة الوحيدة لإثبات أن المعالجَين يُفعَّلان في هذه العملية الحقيقية، لا إعادة تنفيذ منطقهما في ملف اختبار».
  - **خطأ وجدته أثناء البناء:** سجّلت المسار أولاً قبل `app.use((err,...))` لكن **بعد** مُلتقط SPA `app.get('/{*path}')` (8536) → أعاد `index.html` بـ200 و المسار لم يُستدعَ أبداً. نُقل إلى **قبل** المُلتقط، و`next(err)` منه يصل للمعالج لأن Express لا ينظر إلا لمعالجات خطأ مسجَّلة **بعد** المسار الفاشل. هذا موثَّق في تعليق الكود.
- **`tests/test_server_error_log_wiring.js` (جديد) — 3/3:**
  1. `GET /__test/force-error` → **500** JSON `{success:false, error:'internal error'}` بلا رسالة ولا stack ولا مسار، والسجل المؤقت يحمل سطراً واحداً: `kind:'request_error'`, `method:'GET'`, `path:'/__test/force-error'`, `status:500`, `message` يحمل العلامة، و`at` بصيغة ISO. **وعزل تام:** `errors.log` الإنتاجي **لم ينمو**.
  2. `POST` بـJSON تالف → **400** و**لا سطر جديد** (العودة المبكرة صحيحة).
  3. الخادم يستمر بعد الفشل المسجَّل (`/health` 200/503).
- **لا إعادة تشغيل مطلوبة:** المسار مشروطاً بالمتغير تماماً، والخادم الحيّ (11:34) لا يملكه أصلاً؛ أما سلك `serverErrorLog` الإنتاجي فهو مُشغَّل من الإعادة التشغيلية السابقة.
- **البوابة: `python 771 passed/0 failed in 63 files; node 33/33 files ok`** (+1 لاختبار الربط)، مُسجَّلة PASS.
- **تحليل نطاق الالتزام (قراءة فقط، لم يُلتزم شيء):** `git status` = **3168 ملفاً** (211 مُعدَّل + 2957 جديد)، **صفر مُرحَّل**. **ملفات هذه الجلسة = 21 فقط**: مُعدَّل 15 (`WORKLOG.md`, `config/connectors.json`, `factory_loop.js`, `lib/agent_runtime.js`, `lib/founder_alert.js`, `scripts/factory_regression.py`, `scripts/gumroad_delivery_audit.py`, `scripts/n8n_workflow_health.py`, `scripts/supervisor.js`, `server.js`, `tests/test_agent_runtime.js`, `tests/test_connector_intake.py`, `tests/test_gf_mcp_tools.py`, `tests/test_gumroad_delivery_audit.py`, `tests/test_n8n_workflow_health.py`) + جديد 6 (`lib/pending_founder_alerts.js`, `lib/server_error_log.js`, `lib/test_context.js`, `tests/test_pending_founder_alerts.js`, `tests/test_server_error_log.js`, `tests/test_supervisor_hang_watchdog.js`) — **وأُضيف الآن `tests/test_server_error_log_wiring.js` (جديد) = 22**. الباقي **~3146 ملفاً محلياً قديماً غير ذي صلة** (منها 667 ملف `.py` و45 `.js` و1036 `.txt` غير مُسجَّلة أصلاً) — **لم تُلمس ولم تُرحَّل**.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية ولا ارتباط git.

### 2026-12-09 (جولة سادسة) — اكتشاف تداخل العمل قبل الارتباط + توسيع البوابة (Claude Code)

- **فحص ما قبل الارتباط كشف تداخلاً حقيقياً (كما يوجب `CLAUDE.md`: «افحص نطاق `git diff`»).** اختبرت 15 ملفاً مُعدَّلاً واحدةً واحدة — **3 منها تحمل عملاً محلياً قديماً ليس من جلستي:**
  - `server.js` + `lib/agent_runtime.js`: **ميزة DeepSeek** (`GF_AI_PROVIDER=deepseek`، `deepseekClient`، `lib/llm_client.js`، وإعادة تسمية `groqChatWithRetry` → `llmChatWithRetry`).
  - `factory_loop.js`: **منطق إتمام التعافي** `pendingRecoveryResolve` / `tryResolveRecovery` + تحسين stderr في `runSensingCatchup` + تغيير `safeTick`.
  - أما `recordAgentExecution` ورسالة `no agent config` و`founder_alert_retry` وحارس التعليق و`server_error_log` **فكلها من جلستي.**
- **الشجرة المُلتزَمة (HEAD) سليمة:** `HEAD:server.js` **لا** يستورد `lib/llm_client`، و`HEAD:factory_loop.js` **لا** يملك `tryResolveRecovery`، و`HEAD:lib/agent_runtime.js` **لا** يملك `deepseekClient`. أي أن العمل المختلط **محلي غير مُلتزم**، لا كسر سبق.
- **الاعتمادية إلزامية لا اختيارية:** الـ`require('./lib/llm_client')` أُضيف في الفرق — ارتباط `server.js` وحده **يُنتج شجرة مكسورة** عند أي جلسة نظيفة. الحد الأدنى المتماسك = **25 ملفاً** (22 + `lib/llm_client.js` + اختباراها).
- **تحققت أن العمل المختلط أخضر قبل اعتماده:** `tests/test_llm_client.js` **4/4** و`tests/test_deepseek_client.py` **4/4**. (ميزة DeepSeek افتراضيتها `groq` — غير مفعَّلة إلا بـ`GF_AI_PROVIDER=deepseek`؛ الخادم الحيّ يحمل الكود ويعمل `/health` = 200.)
- **أُدرِج اختبارا الاعتمادية في البوابة لحمايتهما:** `test_deepseek_client` (بايثون) و`test_llm_client` (جافاسكربت) — **كلاهما ناجح قبل الإدراج**.
- **البوابة: `python 775 passed/0 failed in 64 files; node 34/34 files ok`** (771+4، 63+1، 33+1 — كالتنبؤ)، مُسجَّلة PASS.
- **قرار الارتباط:** الالتزام **الانتقائي بالاسم** للـ25 ملفاً. **الـ~3141 ملفاً المتبقي (2957 غير مُسجَّل + 196 مُعدَّل آخر) لم تُلَمس ولم تُرحَّل** — لا `-A` ولا `.` ولا `-p`. وفحص سرّيات الفرق على النطاق نفسه سبق: **0 مطابقة**.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية.

### 2026-12-09 (جولة سابعة) — الارتباط `d6204da5` + تعميم فحص «مُعلَن بلا كاتب» (Claude Code)

- **الارتباط نُفِّذ: `d6204da5` — 25 ملفاً، 2166 إضافة، 74 حذف، صفر مُرحَّل آخر.** النطاق بالاسم فقط (لا `-A` ولا `.` ولا `-p`): 15 مُعدَّلاً + 10 جديداً. شجرة العمل الباقية **3144** = 3169 − 25 ✓، ولم يُلَمس منها شيء. الـ~3144 ملفاً القديم غير ذي الصلة بقيت كما هي.
- **اكتشاف صادق قبل الارتباط (وهو المبرر للفحص الذي يوجبه `CLAUDE.md`):** 3 من الملفات الـ15 كانت تحمل عملاً محلياً غير مُلتزم — ميزة **DeepSeek/`llm_client`** في `server.js` و`lib/agent_runtime.js`، ومنطق **إتمام التعافي** `tryResolveRecovery` في `factory_loop.js`. تحققت أن `HEAD` سليم (لا يستورد `llm_client` ولا يملك `tryResolveRecovery`)، وأن اختبارات الميزة خضراء (`test_llm_client` **4/4**، `test_deepseek_client` **4/4**)، ثم **أدرجهما في البوابة** وأُلتزم الحد الأدنى المتماسك **25** — لأن `server.js` بدون `lib/llm_client.js` يُنتج شجرة لا تقلع.
- **ملاحظة صادقة على الرسالة:** بدأت بـ`U+FEFF` (BOM) لأن `Set-Content -Encoding utf8` في PowerShell 5.1 يضيفه. الارتباط محلي ولم يُرفَع؛ **لا أُعدِّله (`--amend`) دون طلب صريح.**
- **تعميم الفحص — «مُعلَن بلا كاتب» (نفس فئة عيب `errors.log`):**
  - مصادر السجلات الأربع في `LOG_SOURCES` **كلها لها الآن كاتب** ✓ (كان `server_errors` وحده بلا كاتب).
  - مسارات ثوابت خادم القراءة فقط كلها موجودة؛ الاستثناء الوحيد `data/verified_transactions.jsonl` **غيابه مقصود** (0 بيع مُتحقَّق منه، يُعيد حالة صريحة) **وله كاتب** (`pending_verified_sales.py`) ينشئه عند أول بيع حقيقي.
  - **19 مساراً مفقوداً في `data/`** (من 153 مُشار إليها): **18 غير مُشار إليها من أي مسار حي**، وواحد فقط `data/customer_requests.jsonl` — **يُنشأ عند أول كتابة** (`server.js:8184` mkdir+append) ويحرسه `customer_pipeline.py` بـ`if not path.exists():` في كل قراءة (145/166/185/210/231). **صفر عيوب من هذه الفئة.**
  - **نتيجة سلبية مُسجَّلة بصدق:** فحصت ولم أجد — لا أخترع عيباً.
- **تحقق ما بعد الارتباط (قراءة فقط):**
  - **`hung_child_killed`: 7 كلّياً، صفر بعد نشر الإصلاح (11:34:08).** الأحداث السبعة كلها قبله (آخرها 2026-12-09 06:45:41). `crashes_24h=2` = الاثنان داخل النافذة وكلاهما قبل الإصلاح.
  - `child_exited_during_shutdown` ×4 و`stop_file_detected` ×4 = **جلستَي `/STOP` المتعمّدتان فقط** (10:05 و11:33).
  - **لا يوجد `hang_watch_suspension_gap` بعد** — أي أن الإصلاح **لم يُختبَر في نوم حقيقي بعد** (لا يمكن إجبار Windows على standby). إثباته: 13 اختباراً + الأدلة السبعة للسبب الجذري. مُسجَّل بصدق بدل ادعاء الاختبار الحيّ.
  - الحلقة طازجة: tick 16:45:20، `state_age_seconds=309`، `01_Market_Scout: MANUAL_ONLY` ظاهر في كل tick.
  - الحقيقة التجارية: 106 منشور، **0 بيع، 0 إيراد**، `verdict: WARNING — Day 0 of 30`.

### 2026-12-09 (جولة ثامنة) — فحص `ACTION_REGISTRY`/`SERVICE_REGISTRY` حاسماً + حارس دائم (Claude Code)

- **الخطأ الأول رفضته قبل أن أصدّقه (الصدق أولاً):** رصدي الأول بـregex زعم «24 مدخلاً بلا `handler`» — **regex هشّ وليس عيباً.** البنية الحقيقية تستخدم `run:` و`section:` و`asyncRunner:`، والتحويل في `triggerAction` (`server.js:4520-4531`) يغطي الحالات الثلاث جميعها. **لم أُبلّغ عن عيب مخترع.**
- **المُحلِّل الأول أيضاً أخطأ في العدّ:** 24 بدل **78** مدخلاً (شرط النهاية `
\s*}` كان يبتلع المداخل). المُحلِّل الصحيح أعطى **78 فعلاً**.
- **الفحص الحاسم — والنتيجة سلبية مُسجَّلة:**

| الفحص | النتيجة |
|---|---|
| مفاتيح `mission_control_api.py::_ENDPOINTS` | **298** |
| مقاطع `ACTION_REGISTRY` (7) المفقودة عن `_ENDPOINTS` | **0** |
| مقاطع `SERVICE_REGISTRY` (206) المفقودة عن `_ENDPOINTS` | **0** |
| مدخل `async` بلا `asyncRunner` ولا `section` (سيُشغّل `undefined`) | **0** |
| مدخل `sync` بلا `run` ولا `section` | **0** |
| خدمة بلا `handler()` (من 222) | **0** |
| تكرار أسماء في أي من السجلين | **0** |

  والحالة الفاشلة آمنة أصلاً: `_ENDPOINTS.get(endpoint)` يعيد `None` → `unknown endpoint: ...` + `exit(1)` → رفض واضح، لا تعليق ولا نجاح صامت.

- **فحصت إن كان قائماً قبل كتابة جديد (قاعدة: مدّد الموجود):** `test_mission_control_api.py` (1196 سطراً) يُعلن `_ENDPOINTS` لكنه **يختبر أسماء مُصلَّحة** ولا يُقارن السجلين ببعض؛ `test_api_contract.js` يذكر `SERVICE_REGISTRY` **في تعليقات فقط**. **لا اختبار قائم يفعل هذا.**
- **`tests/test_registry_dispatch.py` (جديد) — 6/6 في 0.59 ثانية:** يقرأ `_ENDPOINTS` بالاستيراد (**0.03 ثانية** — الـ5:36 في ملف `test_mission_control_api.py` من الاختبارات نفسها لا من الاستيراد، ولذلك رفضتُ دمج الحارس فيه) ويتحقق: تحليل فعلي غير فارغ (حارس ضد «النجاح المُفرَغ»)، وفصول السجلات، وقابلية التوزيع، ووجود `handler`، و.Unique للأسماء.
- **إثبات Mutation مكتمل:** كما هو `6 passed` rc=0 ← أدخلت `section: 'zzz_not_real_mutation'` في `refresh-data` → **`1 failed, 5 passed`** rc=1 ← أستعدت → `6 passed` rc=0، و**`git diff --stat server.js` فارغ** (مطابق بايت لبايت لـ`d6204da5`).
- **البوابة: `python 781 passed/0 failed in 65 files; node 34/34 files ok`** (775+6، 64+1 — كالتنبؤ)، مُسجَّلة PASS.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية.


### 2026-12-09 (جولة تاسعة) — health_trend مُجمَّد 123 يوماً: ثلاثة خلل في عقدة واحدة، مُثبتة ومُصلَحة ومُدرجة في البوابة

- **اكتشاف حيّ (لا كامن):** `data/health_snapshots.jsonl` آخر محتوى له `2026-08-08` (~123 يوماً) رغم أن `factory_loop.js:5895` ينادي `healthTrend.recordHealthSnapshot(diagnosis.health.status)` كل tick. الإثبات: `GET /health status = "warning"` و`"warning" in SEVERITY_RANK ? false` و`recordHealthSnapshot("warning") -> {recorded:false}` بلا كتابة.
- **السبب الجذري:** `server.js:6392-6394` — طبقة Reality Scorecard تتجاوز حالة الخلايا إلى `warning` (بدء 2026-08-08، وهو يوم تجمّد الملف بالضبط). `SEVERITY_RANK` لم تعرف `warning` فرفضت كل قراءة بصمت.
- **الخلل الثاني (كامن في JS، حيّ عبر Python):** `detect_health_degradation()` بلا حد أقصى لعمر النافذة كان يُبلّغ `degrading:true` من 3 قراءات عمرها 123 يوماً. يُستهلك حياً في `resilience_monitor.py:236` و`ceo_score.py:242` و`ceo_brain.py:865` و`enterprise_operations.py:148` و`tool_intelligence/proposals.py:307`.
- **الخلل الثالث:** `execution_governance.py` كان يقرأ `recorded_at`/`timestamp` بينما الكاتب `lib/health_trend.js:27` يكتب **`at`** → `last_health = None`، و`last_health < now` صحيحة لكل زمن ماضٍ → **`self_monitoring` يقول «fresh» دائماً**. الإثبات الحيّ: `execution_governance_report.json` = `{"last_health_snapshot": null, "self_monitoring": "fresh"}` لبيانات 123 يوماً.
- **الإصلاحات:** (1) `SEVERITY_RANK = {healthy:0, warning:1, degraded:2, critical:3}`؛ (2) بوابة نضارة `DEFAULT_MAX_WINDOW_AGE_MS = 24h` تفشل مُغلقة مع العمر الحقيقي (JS + `health_trend.py` مرآة)؛ (3) `execution_governance` يقرأ `at` أولاً + `SELF_MONITORING_FRESH_SECONDS = 24h` + يفشل مُغلقاً عند زمن تالف.
- **إثبات Mutation (الثلاثة CAUGHT، كلها استُعيدت وتحققت الـhash):** إزالة `warning` → 3 اختبارات فشلت؛ تعطيل البوابة → 1 فشل؛ إرجاع `recorded_at` → 2 فشل.
- **خلل ثانٍ بنفس النمط اكتُشف أثناء تدقيق `data/`:** `gumroad_auth_watch.py:132+` يكتب **`at`** فقط، لكن `publish_readiness_daily.py:46` يقرأ `recorded_at` → **STALE دائماً** لكل جلسة حقيقية. والأسوأ: الـfixture `test_publish_readiness.py:39` استخدم المفتاح الخاطئ فمرّ الاختبار على ما لا تكتبه الإنتاجية. أُصلح القارئ + الـfixture + 3 اختبارات. Mutation CAUGHT (2 فشل).
- **اختبار قديم مكسور (غير مُدرج فمرّ بصمت):** `test_stale_session_blocks_and_names_the_command` كان يقرأ ملف تقرير بتاريخ ثابت `2026-11-20` بينما `main()` يُسمّي بالتاريخ الحالي → معطّل منذ 2026-11-21. أُصلح بـglob مستقل عن التاريخ.
- **خطأ إدراجي أصلحته:** أدخلت `test_execution_governance` في `JS_TESTS` بالخطأ أولاً (يُتخطّى كـ`.js` مفقود)؛ نُقل إلى `PY_TESTS`، وأُضيف `test_health_trend` (التوأم Python كان غير مُدرج أصلاً) و`test_publish_readiness`.
- **تدقيق نضارة `data/`:** 982 ملفاً، 847 عمرها ≥30 يوماً — الغالبية سجلات تاريخية/أدلة وبقايا backups، **ليست عيوباً**. نمط العيب الحقيقي الوحيد («حارس نضارة يقرأ مفتاحاً خاطئاً») وُجد في موضعين فقط، وكلاهما أُصلح. تحققت أن `gf_readonly_server.py:262` و`ceo_command_center.js:324` يقرآن `at` بصحة.
- **البوابة: `python 839 passed/0 failed in 68 files; node 34/34 files ok`** (781→832→839؛ 65→67→68). مُسجَّلة PASS في `data/regression_status.json`.
- **لم يُفعَّل حياً بعد:** `factory_loop.js` يحمل النسخة القديمة من `lib/health_trend.js` في ذاكرته؛ `data/health_snapshots.jsonl` يبقى مُجمَّداً حتى إعادة تشغيل الحلقة. الإصلاح مُثبت بالاختبارات والبوابة فقط، **لا يُدَّعى اختبار حيّ**.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق ولا نشر ولا موافقات ولا رسائل خارجية.


### 2026-12-09 (جولة عاشرة — نشر حيّ وإغلاق فئة)
- **النشر الحيّ مؤكَّد (يسدّ ملاحظة «لم يُفعَّل حياً» في الجولة التاسعة):** كُتب `STOP` → خرج المشرفان والحلقة والخادم (0 عمليات) → حُذف `STOP` → `scripts/start_factory_supervised.ps1`. الحلقة تنفّذ `safeTick()` فور الإقلاع (factory_loop.js:6562).
- **التسجيل استُئنف حياً:** دورتان متتاليتان سجّلتا `{"status":"warning"}` — `2026-12-09T19:30:21.273Z` و`2026-12-09T19:41:28.486Z` (المجموع 67 سطراً بعد جمود 123 يوماً). `/health`=200 `warning` `status_source=reality`.
- **إصلاح execution_governance حيّ:** `last_health_snapshot=2026-12-09T19:30:21Z`, `age_seconds=79`, `self_monitoring=fresh` بصدق (كان null/«fresh» دائماً). `detect_health_degradation` الآن يقيّم نافذة حديثة حقيقية (degraded→degraded→warning).
- **صحة روابط حزمة B14-001 (قراءة فقط، GET):** 5/5 صور `200 image/jpeg` و5/5 وجهات Gumroad `200` تُحمَّل — الحزمة جاهزة للنشر بلا روابط معطوبة. الحزمة (2026-12-07) لم تُنشر بعد (آخر نشر مسجّل 2026-12-06).
- **إغلاق فئة «حارس يقرأ مفتاحاً خاطئاً» تجريبيًا:** الحالتان الحقيقيتان وحدهما (execution_governance, publish_readiness) أُصلحتا. تحققت أن القارئين الآخرين متوافقون مع بياناتهم الفعلية: `distribution_metrics.jsonl` و`ai_cost_log.jsonl` و`affiliate_page_views/clicks.jsonl` و`tool_invocations.jsonl` كلها مفتاح `timestamp`. والبوابة الأمنية الحيّة `channels/publication_authorization.py::assert_session_fresh` تقرأ `state.get("at")` وتفشل مغلقة (`StaleSession`) — لا تأخذ «fresh» زوراً. وطزاجة `ceo_command_center.js` من `statSync().mtime` الحقيقي.
- **التزام:** إصلاحات الجولة التاسعة في `3eb78d3e` (10 ملفات، 400/20). هذا الإدخال وحده غير مُلتزم (ينتظر تفويض مؤسس).
- **العوائق المتبقية فعل مؤسس:** نشر B14-001 (روابطه مُتحقَّقة)، تجديد توكن Metricool (401)، اعتماد 24 QA_PASSED، فحص 21 UPLOAD_COMPLETED. لا إنفاق/نشر/موافقات/رسائل خارجية من هذه الجولة. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (تحقق حيّ — فجوة نوم حقيقية أثبتت إصلاح المراقب)
- نام الجهاز ~4.7 ساعات واستيقظ (الآن 2026-12-10T06:48Z)، فسجّل المشرف `hang_watch_suspension_gap` عند `2026-12-10T06:44:17.631Z`: `drift_ms=16860806`, `gap_ms=16800806`, `age_ms=16917901`, `awake_age_ms=117095` (~1.95 دقيقة)، **`kill:false`**.
- قبل الإصلاح كان `age ≈ 4.7h > stale 45min` يُنتج `hung_child_killed` زائفًا؛ الآن يُطرح زمن النوم فيصبح العمر اليقظ ~دقيقتين → لا قتل. كل حوادث `hung_child_killed` السابقة (آخرها 2026-12-09T06:45) وقعت قبل نشر الإصلاح (~11:34).
- نفس العملية `factory_loop.js` pid=12116 (التي أعدتُ تشغيلها في الجولة العاشرة) نجت من النوم وما زالت حيّة (نبض `2026-12-10T06:46:31Z`)، والدورة استأنفت. **هذا يُغلق التوصية #3 بإثبات حيّ حقيقي، لا «تعذّر إجبار النوم».**
- لا إنفاق/نشر/موافقات/رسائل خارجية.


### 2026-12-10 (جولة 12 — إجهاد تحت الضغط: ثلاثة عيوب مقيسة، مُثبتة ومُصلَحة)

- **المنهج:** حزمة إجهاد مستقلة على `lib/jsonl.js` و`lib/pending_founder_alerts.js` (ملفات مؤقتة، لا بيانات حقيقية) قاست السلوك الفعلي بدل التخمين.
- **الخلل A — تصادم `alertId` للمتداخل (مؤكَّد):** `alertId` كان يمرّر `Object.keys(payload).sort()` كـreplacer في `JSON.stringify`، وهذا **allowlist متكرّر لا ترتيب**. حِمَلان مختلفان في `by_task` (`{alpha:2,beta:1}` مقابل `{alpha:0,beta:9}`) أنتجا **نفس** الـid (`c3f195ce1c43ed9e`) → تنبيه حقيقي يُسقط كـ«مكرر». الإصلاح: `canonicalize()` يعيد ترتيب المفاتيح في **كل عمق**. Mutation CAUGHT (إرجاع الصيغة القديمة → اختبار المتداخل يفشل).
- **الخلل D — BOM يُسقِط السطر الأول صامتاً (مؤكَّد):** ملف يبدأ بـ`\uFEFF` (يكتبه PowerShell `Set-Content -Encoding utf8`) كان يُسقط السجل الأول الصحيح: قراءة `{"i":1}\n{"i":2}\n{"i":3}` أعادت `[2,3]` فقط. الإصلاح: `stripBom` على رأس المحتوى وعلى رأس كل سطر قبل `JSON.parse`. Mutation CAUGHT (إزالة معالجة BOM كلياً → اختبار BOM يفشل).
- **الخلل C — `readJsonlEntries` يقرأ الملف كاملاً مهما صغُر `limit` (مؤكَّد بالقياس):** `limit=5` كلّف 7.6→27.8→91.3ms لملفات 1.6→8.3→25MB (خطّي، وتعليق «cheap against a large file» غير صحيح). الإصلاح: قراءة الذيل من النهاية في قطع 64KiB للحدود المحدودة فوق 1MiB، مع **مسار احتياطي** للقراءة الكاملة عند أي فشل، والحجم الصغير/بلا حد يحتفظ بالسلوك السابق حرفياً. **تكافؤي المخرجات بطبيعته (أداء)، فلا يُثبت بالطفرة؛ أُثبت باختبارات تكافؤ أمام قراءة كاملة مرجعية** (BOM/CRLF/فراغات/سطر تالف/سطر أخير مبتور/بلا سطر أخير).
- **قرار تصميمي محفوظ:** `generated_at` يبقى ضمن الهوية (حدث لاحق = حدث لاحق)، اتساقاً مع اختبار سقف المحاولات القائم «later identical → later incident». لم أُغيّر هذا السلوك.
- **الاختبارات:** `test_jsonl` +8 (BOM + 7 تكافؤ ذيل مفروض)، `test_pending_founder_alerts` +3 (متداخل مختلف، ترتيب متداخل، `generated_at` تصميمي). الملفان مُدرجان أصلاً في `JS_TESTS` (بلا لاحقة `.js`).
- **البوابة: `python 839 passed/0 failed in 68 files; node 34/34 files ok`** — مُسجَّلة PASS.
- **لم يُفعَّل حياً:** `factory_loop.js` (pid 12116) يحمل النسخ القديمة في ذاكرته (`require` مُخزَّن)؛ الإصلاحان يسريان عند إعادة التشغيل التالية. لم أُعِد التشغيل ولم أُغيّر بيانات.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق/نشر/موافقات/رسائل خارجية. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 13 — بناء أمني: ثغرة قراءة ملفات عشوائية مُصلَحة + تفعيل حيّ)

- **تفعيل حيّ لإصلاحي الجولة 12:** `STOP` → خرجت كل عمليات المصنع نظيفًا → `start_factory_supervised.ps1`. عمليات جديدة: supervisor 17068/21032، server 21428، loop 18812. أول tick سجّل `health_snapshots` عند `2026-12-10T07:27:07.371Z` (109→110) — إصلاحا `jsonl` و`alertId` يعملان حيًّا.
- **تدقيق أمني لسطح المصادقة (سليم):** كلمة السر والتوكن الداخلي يُقارنان بـ`crypto.timingSafeEqual`؛ تحديد معدل دخول (5/15د)؛ فشل مغلق عند غياب `INTERNAL_SERVICE_TOKEN`؛ سجل تدقيق مصادقة بلا أسرار؛ كوكي `mc_session` بـ`HttpOnly` + `SameSite=Lax` (يخفض CSRF). `/api/v1/actions/:name` خلف `requireMissionControlAuth`. `publicCatalog.coverAsset` يطابق `internal_id` من السجل فلا traversal. أمر PowerShell يستخدم `execFile` بسلسلة ثابتة.
- **ثغرة حقيقية وُجدت وأُصلحت — قراءة ملفات عشوائية:** `build_in_public.py::draft_adr_post()` كان يقرأ `adr_path` كما يُمرَّر من المستخدم (`Path(adr_path).read_text()`) ويعيد أول 6000 حرف داخل مسودة الذكاء الاصطناعي. عبر `/api/v1/actions/draft-adr-post` (مصادَق) كان يمكن طلب `.env` (أسرار) أو أي ملف. الإصلاح: دالة نقية `_resolve_adr_path(adr_path, base_dir=None)` تحصر القراءة في `OpenClaw_Brain/00_Governance` وملفات `.md` فقط (رفض `../` والمطلق خارج الأساس وغير `.md` والمفقود)، و`draft_adr_post` يعبرها قبل أي استدعاء AI. دفاع مزدوج في `server.js` (asyncRunner يحلّ المسار داخل مجلد الحوكمة ويرفض ما خارجه قبل Python).
- **إثبات الطفرة (CAUGHT):** (M1) إرجاع الربط القديم `Path(adr_path)` → اختبار «يرفض الهروب قبل استدعاء AI» يفشل (2 failed)؛ (M2) إزالة حصر `relative_to` → اختبارا الهروب والمطلق-خارج يفشلان (2 failed/6). كلاهما استُعيد وتحققت الـhash.
- **خلل التلويث الذي أصلحته بنفسي:** أول بوابة فشلت بـ15 فشلًا (`test_execution_governance`...) رغم نجاحه منفردًا. السبب: اختباري كان يزرع `ai_capability` وهميًا في `sys.modules` على مستوى الاستيراد، والبوابة تُشغّل كل ملفات Python في عملية pytest واحدة فيتسرّب إلى ملفات لاحقة. الإصلاح: `mock.patch.dict(sys.modules, ...)` مقيّد بالاختبارين فقط ويُستعاد. تحققتُ بتشغيل الملفين معًا (43/43).
- **الاختبارات:** `test_build_in_public_adr_containment` (جديد، 8) — مقبول داخل الأساس (نسبي ومطلق)، مرفوض: هروب `../` لملف `.md` موجود، مطلق خارج، `.env`/`.txt`، مفقود، والتأكد أن AI لا يُستدعى عند الهروب.
- **البوابة: `python 847 passed/0 failed in 69 files; node 34/34 files ok`** (839→847، 68→69). مُسجَّلة PASS.
- **ملاحظة نشر:** حارس `server.js` يسري بعد إعادة تشغيل الخادم فقط (الخادم الحالي 21428 يحمل نسخة قديمة)؛ حارس Python يسري عند أول استدعاء بلا إعادة تشغيل. لم أُعِد تشغيل الخادم بعد هذه الخطوة.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق/نشر/موافقات/رسائل خارجية. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 14 — سدّ فجوة بوابة أمنية: حزمتا مسارات/مصادقة كانتا غير مُدرَجتين)

- **تدقيق أمن/مرونة حقيقي:** شغّلت `scripts/security_resilience_audit.js --quick` (خادم معزول 127.0.0.1:3410، `SAFE_ENV` بنشر/دفع مُطفأ وعملات رمزية). النتيجة الأولى: `pass=636 fail=1`.
- **الفشل الوحيد زائف — في سكربت التدقيق نفسه:** كان يستدعي `python -m unittest tests.test_path_safety tests.test_phase37a_security`، و`python -m unittest` يحتاج `tests` حزمة (`tests/__init__.py` غير موجود) → `ModuleNotFoundError` لكلا الوحدة → FAIL وهمي. الإصلاح (محلي): الاستدعاء عبر `pytest` (مشغّل البوابة نفسه) + توسيع regex في التحليل ليعرف `N passed`/`N failed`. **الأهم: السكربت `scripts/security_resilience_audit.js` مُتجاهَل في git (`.gitignore:157`) وغير متتبَّع، فإصلاحه محلي فقط وغير مُلتزم.** بعد الإصلاح: `pass=637 fail=0`.
- **العزل مؤكَّد:** التدقيق يشغّل خادمه الخاص ويقتل أبناءه (SIGKILL)؛ الحلقة الحقيقية `factory_loop.js` pid=18812 بقيت حيّة طوال الجولة.
- **الفجوة الحقيقية والمُلتزَمة:** الحزمتان الأمنيتان اللتان يشغّلهما التدقيق لم تكونا في البوابة:
  - `tests/test_phase37a_security.py` (4 اختبارات) — لم تكن في `PY_TESTS`.
  - `tests/test_qa_engine_path_safety.js` (4) — لم تكن في `JS_TESTS`، وهي تحرس بالضبط `lib/qa_engine.js::confineToRepoRoot` (حدّ `/api/qa/evaluate` لمسار `filePath`). تعفّن هذه الحزمة لم يكن ليُفشل البوابة.
  - أضفت الاثنتين؛ كلتاهما تنجح (4/4).
- **تأكيد أسطح المسارات (كلها محصّنة):** `qa_engine.confineToRepoRoot` (يحلّ المطلق و`..`، ويقارن `REPO_ROOT+path.sep` فلا يخدعه `repo-evil`)؛ `GSC` ملف التحقق محصور بنمط `^google[a-z0-9]+\.html$`؛ `adr_path` محصور (`3da55a9f`)؛ تنزيلات العملاء خلف `verifyRequestOwnership`؛ `restore_file_from_git.js` سكربت CLI يدوي لا سطح HTTP.
- **البوابة: `python 851 passed/0 failed in 70 files; node 35/35 files ok`** (847→851، 69→70؛ 34→35). مُسجَّلة PASS.
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق/نشر/موافقات/رسائل خارجية. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 15 — إسكات «عطل حرج» الزائف من التدقيق: قاطع إرسال عند نقطة الاختناق)

- **السبب الجذري لتنبيه تلغرام «عطل حرج»:** `server.js::handleFatal` (السطر 8667) يرسل `buildCriticalErrorMessage` عبر `telegram_direct` عند أي انهيار قاتل، و`scripts/supervisor.js` (103/124) كذلك. تدقيق الأمان (جولة 14) يشغّل `server.js` معزولًا **ويحقن أعطالًا**، و`server.js:38` يحمّل `.env` الحقيقي عبر `dotenv.config()` **بلا override**؛ و`SAFE_ENV` لم يُفرّغ رموز تلغرام — فحقن العطل قد يرسل رسالة «🚨 عطل حرج» حقيقية للمؤسس. هذا أرجح تفسير لما وصل.
- **الإصلاح المتتبَّع:** قاطع في `lib/telegram_direct.js::sendTelegramMessage` يحترم `FACTORY_ALERTS_DISABLED=true` قبل أي إرسال. هذه هي نقطة الاختناق الوحيدة التي تمرّ بها كل المسارات (`handleFatal`/`supervisor`/`health_monitor`/`factory_loop`)، فمفتاح بيئي واحد يُسكتها دون تعديل كل مستدعٍ. التفعيل **اختياري**؛ لا أثر على الإنتاج (المتغيّر غير مضبوط في `.env`).
- **الاختبار:** `tests/test_telegram_direct.js` +1 (11 ناجحة). إثبات طفرة: إزالة الحارس تُفشل الاختبار الجديد بالضبط (`fail 1`)؛ الاستعادة مطابقة (`4a2b98f0`).
- **تحصين بيئة التدقيق (ملف متجاهَل، محلي):** `SAFE_ENV` يضبط `FACTORY_ALERTS_DISABLED='true'` ويُفرّغ `TELEGRAM_BOT_TOKEN`/`OPENCLAW_TELEGRAM_CHAT_ID`/`N8N_TELEGRAM_WEBHOOK_URL` — فلن يرسل التدقيق أي رسالة للمؤسس مستقبلًا.
- **لم أُعِد تشغيل الخادم الإنتاجي** التزامًا بطلب المؤسس (تجنّب أي تنبيه «عطل حرج»). الثغرة السابقة (adr_path) مغلقة فعليًا عبر حارس Python بلا إعادة تشغيل؛ حارس `server.js` يبقى دفاعًا في العمق حتى إعادة تشغيل مخطّطة.
- **حالة المصنع الآن (ليست معطّلة):** `/health`=warning (`status_source:reality`)، الحلقة تكتب (آخر لقطة 07:58Z، عمر ≈8.5د < 20د)، `crashes_24h=0` في المراقب. لا انهيار.
- **البوابة: `python 851/0 in 70 files; node 35/35 files ok`.**
- **الصدق التجاري دون تغيير:** 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد؛ لا إنفاق/نشر/موافقات/رسائل خارجية. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 16 — القاطع عبر-اللغات: Python يقرأ `.env` مباشرةً فيتجاوز تفريغ البيئة)

- **اكتشاف حقيقي:** `channels/telegram_direct.py::_load_env_value` يقرأ **ملف `.env` مباشرةً** (وليس `process.env` فقط)، لذا تفريغ `TELEGRAM_BOT_TOKEN` في `SAFE_ENV` **لا يوقف** مسار Python — فحقن أعطال التدقيق قد يرسل عبر Python متجاوزًا قاطع JS. نفس الخطر في `channels/distribution_engine.py::_TelegramAdapter.publish`.
- **الإصلاح:** حارس `FACTORY_ALERTS_DISABLED` في `channels/telegram_direct.py::send_telegram_message` **قبل** قراءة `.env` — يُرجع `{sent:false}` بلا أي I/O عند التفعيل. اختياري؛ لا أثر على الإنتاج. طُبِّق أيضًا محليًا في `channels/distribution_engine.py::_TelegramAdapter.publish`، لكن هذا الملف **غير متتبَّع في git** (مثل ملفات قنوات أخرى موجودة سلفًا)، فحارسه محلي فقط وغير مُلتزم — كملف التدقيق المتجاهَل.
- **الاختبار:** `tests/test_telegram_direct.py` +1 (5 ناجحة، كان 4): يثبت أن `.env` صالح على القرص لكنه لا يُقرأ ولا تُلمس الشبكة. إثبات طفرة: إزالة حارس Python تُفشل الاختبار الجديد بالضبط (`1 failed, 4 passed`)؛ الاستعادة مطابقة (`c98d878c`).
- **الآن القاطع مزدوج اللغة:** JS عند نقطة الاختناق (`a443a556`) + Python (هذه الجولة)؛ تدقيق الأمان يضبط المفتاح محليًا في `SAFE_ENV` ويُفرّغ التوكن.
- **مسح أسطح HTTP/أوامر (نفس الجلسة):** `/api/mission-control/:section` بقائمة بيضاء `['opportunities','production','revenue','automation']` (4757) + auth؛ موزّع الإجراءات خريطة ثابتة `ACTION_BY_NAME` (4529)؛ `execFile powershell` أمره ثابت (725-735)؛ `req.query` تُمرَّر كـJSON/أرقام/نطاقات فقط. إصابات Python (`os.popen`/`shell=True`/`eval`) في سكربتات محلية/CI بأوامر ثابتة غير مكشوفة عبر HTTP.
- **البوابة: `python 852/0 in 70 files; node 35/35 files ok`.**
- **لا إعادة تشغيل إنتاجي، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 17 — إحكام ربط الموافقة لكل عنصر في بوابة الكتابة: منع confused deputy)

- **النقطتان المطلوبتان:** (1) صُحّح نص الالتزام `956847b4` → `601f318f` (أُزيل ادّعاء `distribution_engine.py` غير المتتبَّع؛ الملفات الثلاثة كما هي). (2) `scripts/security_resilience_audit.js` **يبقى متجاهَلًا** وفق قاعدة مؤسس صريحة (`.gitignore:155-157`، 2026-10-18) لأنه يستبدل ملفات المبيعات/المالية/الواقعية الحقيقية؛ تحقّقت أن تعديلات `finance_data.json` (07/12) و`data/product_registry.json` (01:09) **قديمة وغير ناتجة عن جولات اليوم**، ولم أمسّها ولم أُلتزمها.
- **عيب حقيقي:** في `channels/write_gate.py::check_write_authorization` كان ربط الموافقة لكل عنصر بـ`OR` بين `product_id` و`payload.title` عبر كل العروض → موافقة عرضٍ معتمد قد تُخوّل **عنصرًا آخر** عنوانُه يطابق اسم ذلك العرض (confused deputy). لم يكن قابلاً للاستغلال عبر النشر الفعلي لأن `gumroad_publisher.py` يستدعي البوابة **بلا** `product_id`/`payload`، لكنه ثغرة منطقية في بوابة حرجة.
- **الإصلاح (fail-closed فقط):** عند وجود `product_id` تُطابَق الموافقة بـ`offer_id` فقط؛ مطابقة العنوان تبقى بديلًا فقط عند غياب `product_id`؛ والعنوان الفارغ/المسافات لا يطابق `offer_name` فارغًا.
- **الاختبار:** `tests/test_write_gate.py` +2 (مُدرَج في البوابة): (أ) عنوان عرض معتمد لا يُخوّل منتجًا آخر (OFFER-002 draft + title «Alpha Kit» → مرفوض)، (ب) مطابقة العنوان ما زالت تعمل عند غياب product_id. إثبات طفرة: إعادة منطق OR تُفشل (أ) بالضبط (`1 failed, 22 passed`)؛ الاستعادة مطابقة (`912d6870`).
- **البوابة: `python 854/0 in 70 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 18 — فحص ملكية مسار /review + قابلية ضبط محدِّد الطلبات)

- **العيب (قابل للوصول عبر HTTP):** `/api/customer/requests/:id/review` كان المسار المتحوّل الوحيد بلا `verifyRequestOwnership`، بينما approve/reject/download تفحصها. النتيجة: من يحمل `request_id` (رمز Bearer) كان يمكنه نشر مراجعة على طلب مملوك لحساب دون مطابقة الحساب — تفاوت صلاحيات حقيقي.
- **الإصلاح:** أُضيف نفس فحص الملكية قبل قراءة الجسم (طلب الضيف يبقى متاحًا بـ`request_id`؛ الطلب المملوك يتطلب تطابق الحساب)، متّسقًا مع الشقيقات.
- **الاختبار:** `tests/test_p0_security.js` +1 حي: طلب مراجعة لمعرّف غير موجود → **403**. إثبات طفرة: إزالة الفحص تُنتج **400** والاختبار يفشل؛ الاستعادة مطابقة (`c52e2942d57f`). أُصبح الملف **متتبَّعًا** (كان محليًا غير متتبَّع) ليحرسه CI.
- **مشكلة اختبار عرضية عولجت:** محدِّد الطلبات المشترك (5/10د) كان يُشبع بنداءات الملف السبعة فيعطي **429** بدل 403. جُعل قابلًا للضبط عبر البيئة (`CUSTOMER_REQUEST_RATE_LIMIT_MAX`، الافتراضي **5** دون تغيير) ورُفع **للخادم التجريبي فقط** إلى 100؛ وأُضيف `FACTORY_ALERTS_DISABLED:'true'` لبيئته. النتيجة 16/16.
- **البوابة: `python 854/0 in 70 files; node 35/35 files ok`.**
- **فحوص سلبية (لا عيب):** `write_scope` (لا مرجع JS؛ اجتياز `scope_id` نظريّ وغير قابل للوصول)، `customer_pipeline` (`request_id` مفتاح dict لا مسار)، `customer_evidence.py` (json.dumps/حدود/dedup/قفل OS).\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 19 — الصدق في بوابة المخاطر: توثيق الحدّ + اختبار يحرسه)

- **اكتشاف جولة 18:** في `channels/publish_protection.py` صيغة `risk_score` تساوي `round(100 * max(day_pct, hour_pct, failure_component) * 0.6)`، وكل نسبة `< 1` بعد فحص السقوف ⇒ `risk_score ≤ 60`. لذلك عتبة `HIGH_RISK_SCORE_THRESHOLD = 70` (بوابة موافقة مؤسس للنشر عالي المخاطر) **غير قابلة للوصول حاليًا** — تفاوت توثيق/كود في بند أمان.
- **القرار (لا تغيير سلوك):** رفع الصيغة قد يحجب نشرًا حيًّا فعليًا ويمسّ بوابة بشرية — فلم أُغيّرها. بدلًا من ذلك وُثّقت الحقيقة صراحةً في الكود: العتبة **خطاف محجوز**، والسقوف اليومية/الساعية هي الإنفاذ الفعلي، وأي تغيير للصيغة يجب أن يكون صريحًا ومراجَعًا.
- **اختبار حارس (مُبوَّب أصلًا):** `tests/test_publish_protection.py` +1: عند حدّ السقف مع سلسلة فشل قديمة ⇒ `allowed=True` و`risk_score ≤ 60 < 70`. إثبات طفرة: إسقاط معامل `0.6` يرفع risk إلى 95 فيفشل (`3 failed, 25 passed`)؛ الاستعادة مطابقة (`870368f983da`).
- **البوابة: `python 855/0 in 70 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 20 — سدّ فجوة بوابة: اختبار قفل المنتج المحمي + طبيب المصنع)

- **طبيب المصنع** (`scripts/doctor_round.py`, 10:15Z): لا مشاكل وكلاء فعلية؛ علامة `scout CONTRACT_FAILURES` تاريخية (نافذة 14 يومًا) ومُتحقَّق سابقًا أنها صادقة، لا عيب حالي. أربعة بنود مؤسس: Amazon Associates، YouTube الأطفال، Metricool `NEEDS_AUTH` (نقرات Pinterest غير مقيسة)، إيقاع Pinterest (آخر pin 311 ساعة). موصلات أحدث 47.2 ساعة، 0 نقرة خارجة. `git unpublished_commits: 13` (لا دفع دون أمر)، `site_files_differ: 0`.
- **فجوة حقيقية:** `tests/test_distributor_protected.py` كان محليًا **غير متتبَّع وغير مُدرَج في البوابة**، رغم أنه يحرُس بوابة المنتج المحمي (EU AI Act Toolkit): ممنوع لمسها آليًا إلا بـ`allow_protected=True`. خمسة اختبارات (منع افتراضي، سماح صريح، dry_run غير متأثر، منتج آخر غير متأثر، مطابقة source_id/العنوان) على مسارات مؤقتة وذراع وهمي بلا شبكة.
- **الالتزام:** أُدرج في `PY_TESTS` وصار متتبَّعًا؛ 5/5 منفردًا ثم البوابة.
- **البوابة: `python 860/0 in 71 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 21 — إدراج مواصفة إصلاح البوابات في البوابة)

- **فجوة:** `tests/test_gate_reform_20261128.py` — المواصفة المرجعية لإصلاح بوابات 2026-11-28 — كانت موجودة محليًا **غير متتبَّعة وغير مُدرَجة في البوابة**. تغطي: عدم حجب `profit_score`/الحجر الاستشاريين، اشتراط موافقة كل عنصر للنشر، شروط قائمة الإطلاق الثلاثة، و**ربط write_gate بـ`offer_id` بالضبط** (إصلاح confused-deputy في `d1867eb0`).
- **الالتزام:** صار متتبَّعًا وأُدرج في `PY_TESTS`؛ 5/5 منفردًا ثم البوابة.
- **البوابة: `python 865/0 in 72 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 22 — تتبّع 9 اختبارات مُدرَجة كانت محلية فقط)

- مسح منهجي: مقابلة كل أسماء `PY_TESTS`/`JS_TESTS` بـ`git ls-files` كشف **9** ملفات اختبار مُدرَجة في البوابة لكنها **غير متتبَّعة** → كان CI النظيف سيتخطّاها صامتًا. فُحصت (0 أسرار، 0 BOM) وكلها خضراء في البوابة الأخيرة.
- الملفات: `test_connector_registry`/`test_live_connectors`/`test_paddle_connector` (py) و`test_factory_loop_ops_daily_control`/`test_run_node_script`/`test_factory_loop_log_rotation`/`test_security_factory_qa_auth`/`test_ingestion_hardening`/`test_qa_engine_path_safety` (js). لا تغيير في القوائم (مُدرَجة أصلًا).
- **البوابة دون تغيير: `python 865/0 in 72 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 23 — إصلاح عيب Truth-First في نموذج الإيراد: الحكم الأحدث فقط)

- **عيب حقيقي مُثبَت:** `revenue_os.revenue_read_model` كان يبني مجموعة `matched` من **كل** سطور سجل المطابقة، فسطر `MATCHED` قديم يبقى نافذًا حتى بعد `DISPUTED` أحدث يلغيه. أثبتُّه بـrepro: طلب `VERIFIED` بـ100، مع `MATCHED` ثم `DISPUTED` أحدث → `verified_revenue_usd = 100.0` (يجب 0.0) — بيع متنازَع عليه يُحتسب إيرادًا مُتحقَّقًا، خرق مباشر لـTruth-First.
- **الإصلاح:** `matched = matched_record_ids(...)` (الأحدث لكل `(source_system, source_record_id)` فقط). بعد الإصلاح: repro = 0.0؛ 19/19.
- **اختبار انحدار:** `test_superseded_matched_verdict_does_not_count_as_verified` في `tests/test_reconciliation_three_way.py` (صار متتبَّعًا ومُدرَجًا في البوابة).
- **طفرة:** إعادة الصيغة القديمة → `1 failed, 18 passed`؛ استُعيد الملف (`860bca0055d2`).
- **البوابة: `python 884/0 in 73 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 24 — Truth-First: `revenue_verified` لا يدّعي تحقّقًا من بيانات خام)

- **عيب كامن:** `product_state_reconciliation.build_products` كان يضبط `flags.revenue_verified = bool(entry.revenue_usd > 0)`، و`revenue_usd` مشتق من `finance_data.json` الخام (المصدر غير الموثوق بالعقيدة)، فيدّعي «إيرادًا مُتحقَّقًا» لمجرد رقم خام. حاليًا كل المنتجات 0 (لا تباين ظاهر) لكنه فخّ صامت. وكان boolean شاذًّا بين محاور أعلام كلها dicts بـ`status/reason`.
- **الإصلاح:** صار dict مثل بقية المحاور: `{"verified": False, reason: finance_data الخام ليس دليلًا … only revenue_os …, "reported_revenue_usd": <الرقم>}`. لا يدّعي تحقّقًا أبدًا؛ الإيراد المُتحقَّق يبقى في `financial_connectivity`/`revenue_os`.
- **اختبار:** `test_raw_revenue_is_never_reported_as_verified` (revenue_usd=250 → verified=False، reported=250). الملف كان متتبَّعًا لكنه **غير مُدرَج**؛ صار مُدرَجًا في البوابة. 20/20.
- **طفرة:** إعادة bool القديمة → `1 failed, 19 passed`؛ استُعيد (`dec4da285f84`).
- **البوابة: `python 904/0 in 74 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 25 — إصلاح وضع التطبيق في `reconcile_payment_evidence`)

- **عيب حقيقي:** وضع التطبيق (`dry_run=False`) في `reconcile_niche` كان يكتب `"source_url": c` حيث `c` كائن dict من `classified` (بدل `c["source_url"]`)، فيستلم سجل الدليل القياسي dict بدل نص URL؛ وكانت مطابقة `event_type` تقارن نصًّا بعنصر dict فلا تتطابق؛ والاقتباس يُقرأ من المستوى الأعلى بينما هو في `payload.quote` فيُفقد. النتيجة: دليل تالف في `data/market_evidence.jsonl`.
- **الإصلاح:** بناء خريطة `by_url` من قرارات المصدر؛ كتابة `source_url` نصًّا، و`event_type` الصحيح، والاقتباس الحقيقي من `payload`؛ مع إبقاء `is_sale`/`is_galaxy_forge_revenue` = False.
- **التبنّي:** الوحدة والاختبار كانا **غير متتبَّعين** (`??`)؛ صارا متتبَّعين والاختبار مُدرَجًا في البوابة (`test_reconcile_payment_evidence`). 15/15.
- **طفرة:** إعادة `"source_url": c` → `1 failed, 14 passed`؛ استُعيد (`b339896579a9`).
- **البوابة: `python 919/0 in 75 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 26 — حصانة مرشّح الإيراد الداخلي من الصفوف التجريبية)

- **فجوة Truth-First كامنة:** `commercial_reconciliation._internal_sales_for_platform` كان يستبعد الصفوف التجريبية بالاسم فقط (`DELETE-ME`)، لا بحقول `synthetic`/`environment=test`/`dry_run` — بخلاف `revenue_os._is_countable`. صفّ تجريبي باسم عادي كان سيُضخّم الإيراد الداخلي ويصنع تباينًا كاذبًا. حاليًا `finance_data.json` = 0 مبيعات (كامن).
- **الإصلاح:** استبعاد `synthetic is True` أو `environment == "test"` أو `dry_run is True` إضافةً إلى علامة الاسم.
- **اختبار:** `test_test_or_synthetic_internal_rows_are_excluded` (3 صفوف تجريبية → internal_count=0، RECONCILED). الملف كان متتبَّعًا لكنه **غير مُدرَج**؛ صار مُدرَجًا. 17/17.
- **طفرة:** إزالة الاستبعاد → `1 failed, 16 passed`؛ استُعيد الملف (`5ef0c52bfb7b`).
- **البوابة: `python 936/0 in 76 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 27 — توحيد `treasury_status` مع النموذج القياسي)

- **عيب حقيقي في مستهلك حي:** `treasury_status` (يُستهلك في Mission Control و`first_dollar_engine` واليومية) كان يحسب `verified_revenue` من **العمولات فقط**، فيُسقط إيراد الطلبات المُتحقَّقة ويخالف `revenue_read_model` القياسي. repro: طلب `VERIFIED+MATCHED` بـ100 → النموذج 100، treasury 0 (تباين مؤكَّد).
- **الإصلاح:** `treasury_status` صار يفوّض `verified` إلى `revenue_read_model` (الصيغة القياسية: طلبات + عمولات + payouts − استرداد − تكاليف)، مع مسارات اختيارية جديدة (`orders_path/payouts_path/costs_path/reconciliation_path`) افتراضها القانوني — لا تغيير سلوك اليوم (ملفات الطلبات/payouts/costs فارغة، الإيراد 0).
- **اختبارا تطابق:** `test_treasury_status_matches_model_for_order_revenue` (100=100) و`test_treasury_status_parity_when_verdict_superseded` (0=0).
- **طفرة:** إرجاع treasury إلى العمولات فقط → `1 failed, 20 passed`؛ استُعيد الملف (`4a2a62e2a58b`).
- **البوابة: `python 938/0 in 76 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 28 — إدراج 6 حزم Truth/Fail-Closed في البوابة)

- **فجوة تغطية:** 444 اختبارًا py و84 js متتبَّعة خارج البوابة (معظمها غرف قديمة/شبكة لا تُدرَج كتلًا). فُحصت حزمة Truth/أمان صغيرة: عزل دليل السوق عن البيع (`test_market_evidence_separation`)، لا دليل تسعير مزيف (`test_pricer_no_fake_evidence`)، مسار نشر fail-closed cycle 91، بوابة Gumroad الصادقة، سلامة كتابة Paddle checkout، ولا روابط أفلييت مُلتزمة.
- **النتيجة:** 35/35 في 7.8s، مع `write_guard` يعيد توجيه المسارات الحيّة إلى overlay اختبار (عزل). صارت مُدرَجة.
- **البوابة: `python 973/0 in 82 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 29 — إدراج 6 حزم Truth/إفصاح ثانية في البوابة)

- **الحزمة:** ROI ليس مقياسًا زائفًا (`test_roi_vanity_metric`)، مسار البيع مُدقَّق (`test_sales_path_audit`)، المبيعات المعلّقة لا تُعدّ «مُتحقَّقة» إلا بدليل (`test_pending_verified_sales`)، حداثة الإيراد مفروضة (`test_revenue_freshness`)، القوائم الهزيلة تفصح (`test_thin_listing_disclosures`)، واكتمال الدليل (`test_evidence_completeness`).
- **النتيجة:** 66/66 في 23.3s، مُدرَجة.
- **البوابة: `python 1039/0 in 88 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 30 — توضيح «الإيراد المُتحقَّق» وإفصاح المصدرين)

- **فجوة صدق:** `financial_connectivity.verified_definition` كان يسمّي رقمه «gross + عمولات» دون تمييزه عن `revenue_os.revenue_read_model`، و`disclosures` لم تذكر مصدرين منفصلين. اكتُشف أن `data/orders.jsonl` كاتبه الوحيد `customer_pipeline.py`، بينما مبيعات القنوات تُكتب في `data/sales_ledger.jsonl` عبر `scripts/poll_sales.py` فقط — فالتوحيد الحرفي إلى النموذج كان سيُخفي إيراد القنوات (وخطر ازدواج Paddle).
- **الإصلاح (بلا تغيير أرقام):** نص `verified_definition` يصرّح أنه gross من `sales_ledger` + عمولات، وليس النموذج القياسي (orders + تسوية)، وأن المصدرين **لا يُدمجان**؛ وأُضيف إفصاح في `disclosures`. اختبار `test_verified_definition_names_its_ledger_and_is_not_the_read_model`؛ و`test_financial_connectivity` صار مُدرجًا في البوابة (31/31 في 0.85s).
- **البوابة: `python 1070/0 in 89 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 31 — استبعاد التسويات التجريبية/الاصطناعية في `settlement_summary`)

- **فجوة صدق كامنة:** `settlement_summary` كان يعدّ أي صف `status=SETTLEMENT_VERIFIED` دون استبعاد test/mode/synthetic، بخلاف `sales_summary`. صفّ تسوية تجريبي قد يرفع `verified_count` ويحوّل BADR/Paddle إلى `SETTLEMENT_VERIFIED` → إعلان قناة دفع قادرة زورًا.
- **الإصلاح:** `_is_test_event` صار يستبعد `synthetic`/`dry_run` أيضًا؛ و`settlement_summary` يحسب على الصفوف الحقيقية فقط ويُبلّغ `excluded_test_rows`؛ المبيعات الاصطناعية تُستبعد في `sales_summary` كذلك.
- **اختبارات:** `test_test_settlement_does_not_verify_a_rail` و`test_synthetic_sale_event_is_excluded`؛ طفرة (إرجاع الاستبعاد) → `1 failed, 32 passed`؛ استُعيد (`e3c2d8d24a1c`).
- **البوابة: `python 1072/0 in 89 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 32 — ترقية الإيراد بمفتاح `(source_system, record_id)` لا بالمعرّف المجرّد)

- **عيب حقيقي (تضخيم إيراد محتمل):** `matched_record_ids` كان يُسطّح مفاتيح التسوية إلى معرّفات مجرّدة (يفقد `source_system`). سجل التسوية **مشترك بين المنصات**، فطلب Paddle بمعرّف «a» كان قد يُرقّى إلى verified بنتيجة Gumroad «a» المُطابَقة.
- **الإصلاح:** دالة `matched_record_keys()` تُرجع `(source_system, record_id)` (مع الحفاظ على `matched_record_ids` للتوافق الخلفي)، و`revenue_read_model` يطابق الطلبات بهذا المفتاح الدقيق فقط؛ `counts.matched` بعدد المفاتيح.
- **اختبار:** `test_match_in_one_platform_cannot_verify_another_platforms_order`؛ طفرة (رجوع للمعرّف المجرّد) → `1 failed, 21 passed`؛ استُعيد (`057fee1d32e5`).
- **البوابة: `python 1073/0 in 89 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 33 — مسودة ADR-248 لدمج مصدرَي الإيراد؛ وثيقة فقط)

- أُضيفت `OpenClaw_Brain/00_Governance/ADR-248-unify-orders-and-sales-ledgers.md` بحالة **PROPOSED** (تحتاج توقيع المؤسس؛ لا تنفّذ أي تغيير). توثّق مصدرَي الإيراد (`orders.jsonl`/`customer_pipeline` مقابل `sales_ledger.jsonl`/`poll_sales`)، وخطر إخفاء إيراد القنوات أو ازدواج Paddle، وتقترح اتحادًا بإزالة تكرار بمفتاح `(platform, external_id)` مع بقاء التسوية وحدها تُثبت الدولار، وتذكر السؤال الحاجب: إثبات مفتاح ربط Paddle الحقيقي قبل الدمج.
- **لا تغيير كود/أرقام؛ البوابة كما هي (`1073/0 in 89`).**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.


### 2026-12-10 (جولة 34 — توحيد `_is_countable` مع `_is_test_event`)

- **فجوة صدق:** `_is_countable` في `revenue_os` كان يستبعد `environment == "test"` بحروف صغيرة فقط، ولا يستبعد `TEST`/`SANDBOX`/`SIMULATION`/`SIMULATED`/`MOCK` ولا `mode` — بخلاف `financial_connectivity._is_test_event`. صفّ موسوم `environment:"TEST"` مكتوب خارج `record_order` كان قد يُحتسب verified.
- **الإصلاح:** الحارس صار غير حسّاس للحالة ويغطي المجموعة الكاملة + `mode`، مطابقًا `_is_test_event`.
- **اختبار:** `test_test_environment_order_is_never_verified`؛ طفرة (إرجاع الحارس الضعيف) → `1 failed, 22 passed`؛ استُعيد (`1ab090da543f`).
- **البوابة: `python 1074/0 in 89 files; node 35/35 files ok`.**\n- **لا إعادة تشغيل، لا إرسال/إنفاق/نشر.** الصدق التجاري دون تغيير: 137 منتجاً، 106 منشوراً، 0 بيع، 0 إيراد. `FIRST_SALE_VERIFIED` = 0.

### 2026-12-11 (جولة 35 — ناشر Pinterest مباشر + تدقيق واقعي للسوق)

- **تشخيص واقعي (لا تخمين):** تدقيق 137/137 رابط Gumroad حيّ (HTTP 200) + زر شراء + سعر مطابق (`data/listing_qa_20261210.csv`)؛ 89/89 pin جاهزة (`data/pinterest_posting_sheet_20261210.csv`).
- **مسار البيع مؤكَّد:** `poll_sales → sales_ledger`، وتنبيه «بيع جديد» في `factory_loop.js` غير معطّل؛ العدّ المزدوج محصور في Paddle و`financial_connectivity` يعرض السجلّين دون جمعهما.
- **بناء بديل Metricool:** `channels/pinterest_publish.py` (API v5 مباشر: تحقق صارم، idempotency، retries، dry-run افتراضي، بوابتان للحيّ `PINTEREST_LIVE_PUBLISH` + `write_gate`، بلا تسريب توكن) + `scripts/pinterest_publish.py` CLI + `tests/test_pinterest_publish.py` (22 اختبارًا offline).
- **طفرة:** تعطيل بوابة `PINTEREST_LIVE_PUBLISH` → MUTATION CAUGHT ثم استعادة sha1.
- **البوابة:** `python 1096/0 in 90 files; node 35/35`.
- **لم يُنفَّذ نشر حيّ ولا بيع**؛ `FIRST_SALE_VERIFIED = 0`. الناقل جاهز، والعائق تشغيل قناة الجلب (توكن/موافقة).

### 2026-12-11 (جولة 36 — ربط طبقات الدورة: إنتاج/نشر/بيع/مراقبة في تقرير واحد)

- **الفجوة:** `scripts/funnel_report.py` كان يقرأ النقرات والمبيعات (يدوي/طابور) فقط، ولا يرى الإنتاج (`product_registry`) ولا ناشر Pinterest المباشر الجديد (`pinterest_publish_ledger.jsonl` / `pinterest_queue.json`).
- **الربط (إضافة لا تغيير):** أُضيفت `catalog_counts()` (منشور/غير منشور من علم `published`، و`None` عند غياب الملف لا صفر) و`pinterest_pipeline()` (READY/HELD/REJECTED/PUBLISHED + SUCCESS/FAILED المباشر) و`report()["stages"]` = {production, publishing, selling, monitoring}، وسطر STAGES في المخرجات البشرية. كل المفاتيح القديمة بقيت كما هي.
- **الإخراج الحقيقي:** `products 116/137 published | pins ready 89, held 26, rejected 16, published 0, direct-posted 0 | sales 0 | clicks_measured False`.
- **اختبار:** `tests/test_funnel_report.py` +4 (catalog، pipeline، غياب الملف=None، report يشمل الطبقات الأربع)؛ 15/15.
- **البوابة:** `python 1100/0 in 90 files; node 35/35`.
- **لم يُنفَّذ نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 37 — جسر الإنتاج↔النشر: تغطية المنتجات المنشورة بالـpins)

- **تحقق قبل الكود:** ربط `registry.url ↔ offer.url ↔ queue.offer_id` يعيد بدقة 116 منشورًا، 115 مغطى، فجوة 1 = `GR-ab323215ab` (مطابق للتدقيق اليدوي) — لذلك شُحن.
- **دالة:** `catalog_pin_coverage()` في `scripts/funnel_report.py`: تطبيع الـURL، استبعاد `REJECTED`، وحساب `covered/gap/no_offer`؛ `None` عند غياب أي مصدر لا صفر.
- **الربط الظاهر:** `report()["stages"]["coverage"]` + سطر STAGES: `coverage 115/116 (gap 1)`.
- **اختبار:** +3 (join/تطبيع URL، منتج بلا عرض، مصدر ناقص=None)؛ 18/18.
- **البوابة:** `python 1103/0 in 90 files; node 35/35`.
- **لا نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 38 — ربط الناشر المباشر بأداة المراقبة gf_readonly)

- **الفجوة:** `gf_readonly.pinterest_queue_status` كان يعرض طابور Metricool فقط ولا يرى ناشر API v5 المباشر (`pinterest_publish_ledger.jsonl`).
- **الربط:** الأداة تقرأ السجل الآن (قراءة فقط، متسامحة مع غياب الملف) وتضيف `direct_publisher: {success, failed}` (تستبعد الصفوف غير `pin_attempt`). الوصف يوضّح أنها لا تتصل بـMetricool/Pinterest.
- **اختبار:** `tests/test_mcp_readonly_server.py` — ربط المسار في setUp + تأكيد `{"success":1,"failed":1}` مع تجاهل صف غير محاولة؛ 20 passed/1 skipped.
- **البوابة:** `python 1103/0 in 90 files; node 35/35`.
- **لا نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 39 — التحقق من مسارَي النشر والبيع + preflight واضح للنشر الحيّ)

- **النشر (Pinterest):** فحص جاف `--check` على الطابور الحقيقي: `selected 89 | dry-run 89 | blocked 0 | failed 0` (لوحة/عنوان/وصف/روابط https سليمة). **الحيّ محجوب فقط** بغياب `PINTEREST_ACCESS_TOKEN` و`PINTEREST_LIVE_PUBLISH` في `.env`.
- **مسار البيع (تحقق):** `factory_loop → POST /api/sales/poll → server.js يطلق poll_sales.py → main()` يشغّل `poll_sales()` + `reconcile_ledger_to_finance()`، فيُكتب `sales_ledger.jsonl` **و**`finance_data.json` → `demand_gate.SALE` يقرأه. **لا فجوة** (record_sale وحده لا يكتب finance، لكن main() يسوّي).
- **إصلاح مسار:** `scripts/pinterest_publish.py` يرفض مبكرًا في وضع `--live` إذا نقصت البوابة/التوكن (رسالة واحدة تسمّي الناقص، exit 2، بلا نشر وبلا سطر BLOCKED لكل عنصر).
- **اختبار:** +1 (رفض مبكر) + تحديث مسار النجاح ليطابق الـpreflight؛ 23/23.
- **البوابة:** `python 1104/0 in 90 files; node 35/35`.
- **لا نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 40 — جعل عائق النشر المباشر ظاهرًا في طبيب المصنع)

- **تشخيص:** `check_doctrine` سليم (54/54، 0 ملاحظات)؛ طبيب المصنع يُظهر العوائق كلها خارجية (Amazon/YouTube/Metricool/إيقاع Pinterest).
- **فجوة ربط:** الطبيب كان يذكر Metricool ولا يذكر الناشر المباشر الجديد. أُضيف `direct_publisher_status()` (من الطابور + السجل، بلا قراءة أسرار) وبند «Needs the founder»: 89 READY و0 منشورًا مباشرة → أضف `PINTEREST_ACCESS_TOKEN` + `PINTEREST_LIVE_PUBLISH=true`، ثم `scripts/pinterest_publish.py --all --live --confirm-live`.
- **ملاحظة كتالوج:** `GR-ab323215ab` مستبعد لأنه **عنوان مكرّر حيّ** مع `GR-0fa92aeb1a` (منتجان مختلفان، $15، عنوان واحد) → يتطلب إلغاء نشر أحدهما أو تسميته على Gumroad (خارجي).
- **اختبار:** `tests/test_doctor_round.py` +3؛ 11/11.
- **البوابة:** `python 1107/0 in 90 files; node 35/35`.
- **لا نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 41 — إصلاح أهلية التوزيع: مسودة لا تحجب منتجًا منشورًا)

- **عيب حقيقي:** `social_distribution/offers.py::product_offers` كان يبني عناوين «الحيّة» من كل المنتجات بلا تمييز، فوسم `GR-ab323215ab` (منشور) بـ`NEEDS_REVIEW` بسبب توأمه المسودة `GR-0fa92aeb1a` (`published=False`).
- **الإصلاح:** يُحتسب عنوان التكرار من المنتجات **المنشورة فقط**، ولا يُوسم إلا منتج منشور — فلا تُحجب قائمة حيّة بسبب مسودة، ويبقى تكرار منتجَين منشورَين مُوسَمًا.
- **اختبار:** +2 (مسودة+منشور → ELIGIBLE؛ منشوران بنفس العنوان → NEEDS_REVIEW)؛ 38/38.
- **ملاحظة:** `data/distribution_offers.json` الحالي لا يزال يحمل الوسم القديم حتى إعادة البناء القادمة (لم أُشغّل مولّدًا ولا ألتزم data churn).
- **البوابة:** `python 1109/0 in 90 files; node 35/35`.
- **لا نشر حيّ/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 42 — تدقيق داخلي/خارجي شامل بعد إصلاح الأهلية)

- **خارجي (وجهات الـ89 READY):** `pin_destination_audit.check_one` على الطابور كاملًا، مُنظَّم 2s → **89/89 OK** (HTTP 200 + `schema.org InStock` + السعر مطابق للكتالوج). الصور **89/89** متاحة (HTTP 206).
- **إصلاح الأهلية على البيانات الحيّة:** `offers.build()` (Gumroad GET قراءة فقط، بلا كتابة) → `GR-ab323215ab = ELIGIBLE`، و`ELIGIBLE 211→212`، و`NEEDS_REVIEW 5→4`.
- **داخلي:** 115 اختبارًا متأثرًا (1 skipped) و**البوابة `1109/0 في 90 + node 35/35`**؛ `check_doctrine` 54/54.
- **لا كتابة بيانات ولا نشر/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 43 — GF-PUBLISHING-INTELLIGENCE-001: تحكّم هوية وإسناد داخل `funnel_report`)

- **تدقيق بيانات حقيقي (قراءة فقط):** 137 عرضًا = 137 في السجل، **0** تعارض معرّف/رابط/سعر/نشر، **0** تكرار وجهة، **0** رابط طابور معطوب، **0** pin يتيم. العنوان المكرر الوحيد `GR-0fa92aeb1a` مسودة مقابل `GR-ab323215ab` منشور (أُصلح سابقًا). تصحيح ذاتي: الأربعة «بلا غلاف» كلها **مسودات** `published=False`، لا فجوة غلاف حيّة.
- **إضافة `offer_identity_audit`:** لكل مرشّح حيّ (digital_product, availability=LIVE) حكم PASS/HOLD/BLOCKED/UNKNOWN بأكواد آلة (ID/URL/PRICE/PUBLICATION_MISMATCH، DUPLICATE_DESTINATION، DUPLICATE_LIVE_TITLE، NO_IMAGE، NO_PRICE، NO_CURRENCY، TRACKING_INVALID) + تحذير NO_STOREFRONT_COVER. المسودات تُحصى لا تُحكم. قراءة فقط.
- **إضافة `attribution_readout`:** قراءة لكل قناة بدرجات دليل OBSERVED/DERIVED/INFERRED/UNKNOWN؛ prepared ≠ verified_published؛ views ≠ sales؛ الغائب UNKNOWN لا 0 (Pinterest/Gumroad/X/LinkedIn/YouTube).
- **ربط:** `report()["stages"]["identity"|"attribution"]` + سطران في المخرَج البشري.
- **البيانات الحقيقية:** IDENTITY 116 مرشّحًا، **pass 116 / hold 0 / blocked 0** (21 مسودة غير محكومة)؛ ATTRIBUTION pinterest prepared 89، held 26، submitted 0+26 manual، verified_published 0، clicks UNKNOWN. coverage 115/116 (gap 1).
- **اختبار:** `tests/test_funnel_report.py` +17 (اصطناعي، بلا شبكة/سجلات حقيقية) → 32 passed.
- **البوابة:** `python 1123/0 في 90 + node 35/35`.
- **لا نشر/بيع/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-11 (جولة 44 — تسليح مسار أول بيع: دفعة إرسال طازجة GO)

- **دفعة إرسال جديدة** من الـ89 READY: `data/pinterest_submission_batch_2026-12-11.json` — 10 pins (12-12..12-21)، 0 تخطٍّ، 0 صورة غير متحققة؛ `pinterest_next_call.py --check` = **GO** (كان DONE/NO-GO على الدفعات المنتهية).
- **تحقق خارجي لأول pin (B13-001):** الوجهة HTTP 200 + `InStock` + السعر $15.00 مطابق؛ الصورة HTTP 200 image/jpeg (104653 بايت). الحمولة كاملة (boardId 1106619008379856440، autoPublish=true، utm_content=b13-001-pinterest-v1).
- **المسار المباشر:** `pinterest_publish.py --all` dry-run = 89 READY (يتطلب `PINTEREST_ACCESS_TOKEN` + `PINTEREST_LIVE_PUBLISH=true`).
- **الحالة:** المساران مسلَّحان؛ يتبقى إرسال بشري معتمد + مشترٍ حقيقي. **لا نشر/بيع/إنفاق؛ `FIRST_SALE_VERIFIED = 0`.**
- ملف الدفعة ناتج تشغيلي غير متتبَّع، لم يُلتزم.

### 2026-12-11 (جولة 45 — تصليب مُسجِّل محاولات Pinterest fail-closed)

- **الأمر:** GF-PINTEREST-AUDIT-002 (قراءة فقط، ثم تصليب بموافقة المؤسس).
- **مطبَّق (efecd546):** metricool.record_attempt يرفض created بلا post_id/دليل؛ CLI يضيف 5 حرّاس: post-id غير فارغ، verified-by من قائمة، رفض HTTP-status كدليل نشر، مطابقة هوية الحمولة/utm مع بند الدفعة، و--read-back-post-id == --post-id. الدفعة الافتراضية أصبحت الأحدث لا 2026-11-30.
- **اختبارات:** 56 passed (منها 8/8 كانت 6 فاشلة) + 70 passed/26 subtests للبوابات.
- **تناقض موثَّق بلا تغيير:** .env فيه FACTORY_LIVE_PUBLISH=TRUE (يخالف «الآمن=false»)؛ PINTEREST_LIVE_PUBLISH غائب → النشر المباشر محجوب.
- **لا نشر/جدولة/كتابة Metricool/تعديل سجل أو env؛ لا push. FIRST_SALE_VERIFIED = 0.**

### 2026-12-14 (جولة 46 — إعادة CI إلى الأخضر، تحديث بوابة الانحدار، ودفعة Pinterest طازجة)

- **CI:** ثلاثة التزامات (`1ba4b3bf` جدولة 12 اختبار JS، `486a11f1` سجل ops_daily داخل الاختبار، `8ddc0e49` تأكيد الحصر على POSIX) → `8ddc0e49` **PASS 36/36** عبر أداة الحالة، و`check_doctrine` **54/54**.
- **بوابة الانحدار:** كانت مسجَّلة قديمة بفشل `test_agent_chain_e2e.js`؛ الاختبار يمر 8/8، وأُعيد تشغيل `factory_regression.py --now` → **python 1123/0 في 90 + node 35/35** (السجل غير متتبَّع، لم يُلتزم).
- **جولة الطبيب:** المتبقي: إنعاش المُدخِل (يتطلب جلسة موصِّل غير متاحة هنا) وC2 (Metricool 401 → نقرات الدبابيس غير مقيسة). `research_chain_daily` فشل مرة واحدة وتعافى؛ لا خطوات فاشلة الآن.
- **Pinterest:** الدفعة القديمة `2026-12-11` صارت **NO-GO** (3 مواعيد فاتت)؛ أُعيد البناء → `data/pinterest_submission_batch_2026-12-14.json` = 10 pins (12-15..12-24)، 0 تخطٍّ، **صور 10/10 HTTP 200**، **وجهات 10/10 OK** (HTTP 200 + InStock + السعر مطابق)، `--check` = **GO**. الملف ناتج تشغيلي غير متتبَّع.
- **لا نشر/جدولة/كتابة Metricool/إنفاق**؛ يتبقى إرسال مؤسس معتمد (token + live) ثم مشترٍ حقيقي؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-14 (جولة 47 — تنظيف إنذارات التدقيق الكاذبة بعد تحقق Gumroad الحيّ)

- **تحقق قراءة فقط (Gumroad GET /v2/products/:id):** الـ21 قائمة `UPLOAD_COMPLETED` كلها **CONFIRMED_UNPUBLISHED** (السجل والمنصة متطابقان؛ لا انحراف). `data/listing_health.json` (07:00Z): **116 قائمة حيّة، 0 ملاحظات**.
- **إصلاح `scripts/subtle_audit.py::check_registry`:** لم يعد يعرض `unpublished_on_platform` (مسودات متطابقة مع المنصة) ولا `qa_passed_not_listed` كانحراف MEDIUM؛ صفريّ المبيعات صار INFO «إشارة طلب» لا «انحراف سجل». السبب: رسالة MEDIUM كانت تطلب تعديل المصدر لحالة صحيحة.
- **اختبار:** +1 (`test_drafts_and_zero_sales_are_not_registry_drift`) → **17 passed** في `test_subtle_audit` و`test_doctor_round`.
- **الطبيب:** الوسائط 5→3، والمتبقي كله خارج صلاحيتي: تكرار دبابيس مقصود، جدول ينتهي حتى إرسال مؤسس، ومُدخِل بلا جلسة موصِّل.
- **لا نشر/جدولة/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-14 (جولة 48 — فرز الإشارات المتبقية: لا عيب برمجي قابل للإصلاح، والحواجز مالكية)

- **`sales_poll` في Paddle (403 متكرر):** ليس عيباً مخفياً. `scripts/poll_sales.py` يسجّل `not_checked_last_poll: ["paddle"]` في `data/sales_poll_last_check.json` (gumroad `last_ok_at` 12:15Z) ويضع مصادقة Paddle في تبريد ساعتين؛ `revenue_truth.py` يقرأ السجل ويفرّق «صفر مقيس» عن «غير مقيس». والأهم: سجل المنتجات فيه **0 منتج Paddle**، فلا مبيعة Paddle يمكن أن تُفقد. لا تغيير كود.
- **`data/agent_tasks.jsonl`:** آخر 400 صف: scout 19 فشل `Connection error.` و1 فشل عقد و22 إعادة محاولة؛ الفئة شبكة/مزوّد لا خلل كود، والإعادة قائمة.
- **`data/distribution_dashboard.json`:** أسباب QA_FAILED = وسائط غير مُولَّدة (JPEG لإنستغرام، فيديو لتيك توك) وحقوق فيديو غير محسومة؛ تبقى مالكية/محتوى ولا تُختلق.
- **HELD (26):** مجدولة في `data/pinterest_manual_posts.jsonl` (مسار متصفح المؤسس) — صحة تصميم لا خطأ.
- **المتبقي من التدقيق:** 3 وسائط، كلها مالكية (تكرار مقصود، جدول ينتهي حتى إرسال، مُدخِّل بلا جلسة). `FIRST_SALE_VERIFIED = 0`؛ لا نشر/جدولة/إنفاق.

### 2026-12-15 (جولة 49 — إصلاحات Windows، حارس نوم الطبيب، والتحقق من 89 دبوسًا)

- **التزامان محليان:** `304dcf0a` (research_chain_daily stdout ASCII + اختبار U+2011) و`565e686a` (Umrah stale departures + internal draft، مع `validate_agency.js` لأن HEAD بلا `validateForDraft`). لم يُدفعا.
- **الطبيب:** `--json` صار ASCII (كان ينهار cp1252 على نص عربي)، وأُضيف حارس نوم `SUSPEND_MS=30m`: مهلة عبر نوم الجهاز تُوسم `suspended` ولا تُحسب `failing_now`. `test_doctor_round` 14/14.
- **`subtle_audit`:** رسالة `connector_intake` القديمة تدل الآن على جولة موصلات بجلسة، لا على خطوة حلقة غير موجودة؛ +1 اختبار.
- **`pinterest_publish --check --json`:** كان يخرج UTF-8 غير صالح لـcp1252 (0x97) فينكسر أي قارئ؛ صار `ensure_ascii=True`. التحقق: **89 READY، 0 blocked، 0 failed**. +1 اختبار (24/24).
- **دفعة إرسال جديدة:** `data/pinterest_submission_batch_2026-12-16.json` — 10 pins (12-16..12-25)، 0 تخطٍّ، 0 صورة غير متحققة؛ `pinterest_next_call --check` = **GO**. لم تُرسل.
- **البوابة:** `python 1128/0 في 90 + node 35/35`؛ `check_doctrine` 54/54.
- **جولة خارجية حقيقية (قراءة فقط):** `pin_destination_audit --batch` الجديد: **10/10 وجهات OK** (HTTP 200 + InStock + السعر) و**10/10 صور OK**؛ `poll_sales`: Gumroad 0 مبيعات جديدة، Paddle 403 مؤجل؛ `listing_health`: 116 حية، 0 ملاحظات؛ آخر دبوس عام 2026-11-27 (430h)، 25 في feed. محاولة النشر الحي رُفضت: لا token ولا live flag؛ لم يُنشر شيء.
- **الأداة:** `pin_destination_audit.py --batch` + اختباران (7/7) لفحص دفعة الإرسال قبل التسليم. ملفاها غير ملتزمين لأنهما يحملان تغييرات سابقة (`public_cadence`) لم أخلطها في هذا الالتزام.
- **المتبقي:** `connector_intake` قديم 166h وC2 غير مقيس — كلاهما يحتاج Metricool/Gmail في جلسة؛ لا نشر/جدولة/إنفاق؛ `FIRST_SALE_VERIFIED = 0`.
- **الالتزام:** الطبيب + subtle + pinterest + هذا السجل.

### 2026-12-15 (جولة 50 — تثبيت أدوات التدقيق ونشرها، ومنع `--all`)

- **الالتزامات المدفوعة:** `46817f8c` (JSON آمن على Windows + حارس نوم + رسالة `connector_intake` + جولة 49)، `f743c3ac` (الطبيب يوجه إلى الدفعة العشرة بأمر `--offer` بدل `--all`)، `b72cb57f` (`pin_destination_audit --batch` + `public_cadence`).
- **التحقق الخارجي:** الدفعة 10/10 وجهات OK (HTTP 200 + InStock + السعر: 15/19/16.99/12/14/14/9/9/19/12) و10/10 صور OK؛ `poll_sales` Gumroad 0 جديد وPaddle 403 مؤجل؛ `listing_health` 116 حية/0؛ آخر دبوس عام 2026-11-27 (430h).
- **الطبيب:** 16/16، ويعرض الآن أمر الدفعة العشرة الصريح. **الانحدار:** 1132 Python/0 في 90 + Node 35/35.
- **CI:** يُتحقق بعد الدفع. **لا نشر/جدولة/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-15 (جولة 51 — إصلاح فشل CI الحقيقي: محرّك Umrah والديمو غير الملتزمين)

- **الفشل:** CI على `d560b32c` و`46817f8c` سقط في `JS batch 4 of 19`، لا في اختبار عابر. إعادة الإنتاج في worktree نظيف عند `d560b32c` أعطت **97/98**: `draft mode builds an internal preview...` يتوقع `/نجوم غير مؤكدة/`.
- **السبب الجذري:** `565e686a` أضاف الاختبار الذي يطلب `starsText` من المحرّك، لكنه لم يلتزم `services/umrah_assistant/engine.js` ولا الديمو المولّد `services/umrah_assistant/demo/index.html`. الاختبارات المحلية كانت تنجح من شجرة متسخة؛ checkout نظيف كشف النقص.
- **الإصلاح:** `9f5eb851` يلتزم المحرّك (نجوم غير مؤكدة + عزل bidi + دفع غير مؤكد) والديمو المولّد معًا. في الـworktree النظيف بعد النسخ: **batch 4 = 98/98**، وملفات Umrah **57/57**.
- **CI:** `9f5eb851` **PASS 36/36** و`01cab383` **PASS 36/36**؛ `pages` success. `check_doctrine` 54/54.
- **لا نشر/جدولة/إنفاق**؛ `FIRST_SALE_VERIFIED = 0`.

### 2026-12-16/17 (جولة 52 — المتجر والصفحة التعريفية، إصلاح طابور Tier-1، قياس حقيقي صفر زيارات، وإغلاق فجوة عدّاد الأدلة)

- **المتجر (بموافقة إدراج B13-001):** `e2b386c9` ثم `6f937508` (بطاقة B13-001 مع `FIRSTDOLLAR50`)، و`6bab413d` صفحة هبوط `customer_site/b13-001.html` + رابط Details في `products.html` + قيد `sitemap.xml`؛ تحقق حي: الصفحة HTTP 200 والكود في CTA، والـSEO PASS (132/132، orphans=0).
- **الطابور:** `175cdaff` استرجاع مهام RUNNING الأقدم من 900s بعد قتل صلب (مع اختبارين؛ 15/15 و`autonomy_loop_test` ناجح)، و`239f0e29` ربط `tier1_queue` بخطوة واحدة بلا ازدواج.
- **القياس الحقيقي (GoatCounter، قراءة فقط):** آخر 7 أيام **0 صفحة مشاهدة و0 نقرة شراء**، بلا مصادر زيارة أو دول — الموقع حي لكن لا زيارات مقيسة بعد.
- **فجوة عدّاد:** صفحات `guide-*.html` المولّدة حملت beacon مضمّناً قديماً يفشل على GitHub Pages؛ `33ab1f8e` حمّل `assets/gf-pageview.js` مرة واحدة في `seo_distribution.py` وأعاد توليد 17 صفحة؛ `beacon_coverage`: **0 صفحة indexable بلا عدّاد**؛ تحقق حي HTTP 200 وعدّاد واحد بلا `/api/page-view`.
- **بوابة الانحدار (سبب جذري حقيقي):** `test_agent_chain_e2e.js` كان يفشل في تشغيل منتصف الليل لأن الحلقة تحمّل `.env` في بيئتها فترثها البوابة (مفاتيح/أعلام حقيقية تغيّر مسار الاختبار)، بينما ينجح في shell نظيف وCI؛ أُعيد إنتاج الفشل بتحميل `.env` (rc=1). الإصلاح: `child_env()` في `factory_regression.py` يحذف كل مفتاح مذكور في `.env` من بيئة الاختبارات (تحصين كامل) + حفظ مقتطف مخرجات مموّه الأسرار للاختبار الفاشل (7/7 اختبارات)؛ إعادة التشغيل الآن: **Python 1132/0 + Node 35/35**؛ الطبيب: لا مشاكل وكيل إلا C2 (`metricool NEEDS_AUTH`).
- **CI:** `71fca7b0` PASS 37/37، `175cdaff` PASS 36/36، `6bab413d` PASS 37/37، `33ab1f8e` PASS 36/36، `bfebb4be` PASS 36/36، `5259141c` PASS 36/36، `bd0061e8` PASS 36/36. وتحقّقت البوابة تحت بيئة تحاكي الحلقة (تحميل `.env` ثم تشغيلها): `test_agent_chain_e2e` ناجح.
- **لا بيع/لا إنفاق**؛ `sales_count=0` و`FIRST_SALE_VERIFIED = 0`؛ المتبقي قرارات مؤسس (Metricool/Pinterest، مفاتيح النشر، Amazon، يوتيوب الأطفال).

### 2026-12-17 (جولة 53 — تدقيق فشل الحلقة وإصلاح فقد مدخلات sitemap عند إعادة التوليد)

- **تدقيق كل فشل في `factory_loop.log`:** لا عطل متكرر غير مُصلَح؛ فشل `sales_poll` (60s) و`pinterest_queue`/`golden_hunter`/Gumroad في 15–16/12 تزامن مع استئناف النظام من السكون (سجلات المشرف: فجوات 3.6–67 دقيقة)، و`research_chain_daily` (UnicodeEncodeError) أُصلح سابقاً في `304dcf0a`، و`factory_regression` أُصلح في `5259141c`.
- **فحوص سلامة حية:** 0 روابط/أصول محلية مفقودة في 157 صفحة؛ 133/133 عنوان sitemap حيّ HTTP 200؛ `check_doctrine` 54/54.
- **إصلاح مولّد sitemap (أداة محلية غير متتبعة عمداً):** `render_sitemap()` كان يحذف أي مدخل خارج `customer_site/` عند `--write-sitemap` (`public_site/market-validation.html`)؛ صار يحتفظ به مع lastmod ما دام ملفه موجوداً (اختبارات 26/26). أُعيد توليد `sitemap.xml`: 133 عنواناً، ERROR=0 WARNING=1 NOTE=45.
- **لا نشر/إنفاق/مبيعات**؛ `sales_count=0` و`FIRST_SALE_VERIFIED = 0`.

### 2026-12-17 (جولة 54 — إزالة تناقض NO_PUBLICATION عن متجر حي وتدقيق النسخة المحلية)

- **النسخة الاحتياطية المحلية:** أحدث `data/_backups/local-2026-12-17`: 19 ملفاً مستعاداً ومُتحققاً بـSHA-256، `refused_secret=[]`؛ المفقود 3 ملفات kids/YouTube (`kids_upload_approvals.json`، `kids_feedback.jsonl`، `youtube_uploads.jsonl`) لأنها لم تُنشأ بعد ومسار kids غير معتمد (`approval`/`credentials` فاشلان في `kids_youtube_status.json`)؛ السلوك مقصود (يُبلَّغ لا يُفشل) فلا إصلاح.
- **إصلاح تناقض تشخيص الفجوات:** `affiliate/diagnostics.py` كان يعلن `NO_PUBLICATION` و«nothing published» ويذكر 10 منتجات وMedium QA-passed، بينما 116 listing حي. صار `PRIMARY_BOTTLENECK=NO_TRACKED_AFFILIATE_LANDING` والنصوص توضح أن القمع الأفلييت هو غير المقيس وأن نشر المتجر يُتتبَّع في `product_registry`. و`factory_gap_engine.py` يوسم دليل `G-BOTTLENECK` بـ`affiliate-funnel:`؛ اختبارات محدّثة/جديدة في diagnostics وautonomy وgap_engine.
- **الاختبارات:** 63 ناجحة (diagnostics/autonomy/lifecycle/orchestrator/gap_engine). أُعيد توليد تقرير الفجوات المحلي غير المتتبع بأثر صحيح (`biggest_bottleneck=NO_TRACKED_AFFILIATE_LANDING`).
- **بوابة الانحدار:** آخر سجل PASS `2026-12-17T09:23:36Z` (Python 1132/0 + Node 35/35، `failed=0`)؛ `--status` أفاد أنها نُفذت لـ2026-12-17؛ التالي بعد منتصف ليل UTC.
- **CI:** `fb706df7` PASS 36/36. **لا نشر/إنفاق/تواصل**؛ `sales_count=0` و`FIRST_SALE_VERIFIED = 0`؛ المتبقي قرارات المؤسس.

### 2026-12-18 (جولة 55 — توحيد عدّ المنشور الحي مع السجل الحقيقي)

- **التناقض:** `reality.scorecard()` كان يعدّ 106 (105 Gumroad + 1 Paddle) من أحداث `sales_ledger.jsonl` التاريخية، بينما `data/product_registry.json` و`customer_site/catalog.json` يثبتان 116 listing حياً (`PUBLIC_LISTING_VERIFIED`) وصوره وروابطه مكتملة.
- **الإصلاح:** `count_registry_live_publishes()` في `reality.py` يعدّ الحالة الحية من السجل؛ `scorecard()` يفضّل السجل الحقيقي ويعرض `channel_published_source="product_registry"` و`channel_publish_events` للشفافية، ويرجع إلى أحداث الدفع عند غياب السجل/تلفه.
- **التحقق:** 69 اختباراً ناجحاً (`test_cycle83b` + `test_executive_score` + `test_product_scorecard`)؛ `python reality.py` و`/health` الحي يعرضان 116 Gumroad/0 بيع و`FIRST_SALE_VERIFIED = 0`. لا نشر/إنفاق/تواصل.
- **CI والطبيب:** `1567920d` PASS 36/36. جولة الطبيب 06:39Z: 6 بنود مؤسس فقط وC2 (`metricool NEEDS_AUTH`)؛ بوابة الانحدار المحلية `2026-12-18T00:01:36Z` PASS (Python 1132/0 + Node 35/35).

### 2026-12-18 (جولة 56 — عمر النشر الحقيقي بدل «Day 0 of 30» الأبدي)

- **العيب:** `days_since_first_publish()` كان يقرأ `config/reality.json` (كتب KDP فقط) ويتجاهل 116 listing حياً؛ لذلك بقي `/health` يقول «Day 0 of 30» رغم أن أقدم listing حي نشر في 2026-09-20.
- **الإصلاح:** يقرأ الآن `first_published_at` من السجل الحي (`PUBLISHED` + `PUBLIC_LISTING_VERIFIED`) ويأخذ الأقدم مع تواريخ KDP، ويذكر السبب إجمالي المنتجات المنشورة (116) لا الكتب (0).
- **النتيجة الحقيقية:** `python reality.py` و`/health` الحي: `CRITICAL` — «Published 116 products across channels, zero sales in 89 days». 72 اختباراً ناجحاً. لا نشر/إنفاق/تواصل.
- **CI والطبيب:** `f9bfaad9` PASS 36/36؛ جولة الطبيب 07:24Z أبقت 6 بنود مؤسس وC2 فقط دون مشاكل وكلاء جديدة.

### 2026-12-18 (جولة 57 — تدقيق روابط المتجر وسلم التسليم وتصحيح صياغة الحكم)

- **روابط المتجر:** 232 رابط Gumroad في `customer_site/*.html` تشير إلى 116 slug حياً فقط؛ 0 رابط لمنتج غير منشور، وأسعار البطاقات الثابتة في `products.html` تطابق السجل (0 اختلاف سعر).
- **مخاطر التسليم (قراءة فقط):** آخر `GUMROAD_DELIVERY_AUDIT_2026-12-14` وسم 21؛ بعد مطابقته بالسجل الحالي بقي منشوران موسومان: `blayvb` (GR-41d87224ab) و`edgiq` (GR-2dad0445dd) — إصلاح ملف/نشر حي يحتاج قرار مؤسس، لم يُلمس.
- **صياغة الحقيقة:** `reality.py` لم يعد يدّعي «market has rejected» بلا قياس؛ صار: `zero sales recorded in 89 days; traffic and conversion are unverified` والتالي يشمل تشخيص traffic. 72 اختباراً ناجحاً؛ `/health` يطابق الصياغة. لا نشر/إنفاق/تواصل.
- **CI:** `6eb6b35d` PASS 36/36.

### 2026-12-18 (جولة 58 — إبقاء مخاطر التسليم الحية ظاهرة في الطبيب)

- **العيب:** تقرير التسليم الأسبوعي السابق وسم 21 listing، لكن `doctor_round.py` كان يقرأ `listing_health` السطحي فقط؛ لم تكن مخاطر المنتجين الحيين (`blayvb`, `edgiq`) تظهر كي لا تضيع بين التقارير.
- **الإصلاح:** `live_delivery_flags()` يقرأ أحدث `GUMROAD_DELIVERY_AUDIT_*.json` ويقارنه بالسجل الحي (`PUBLISHED` + `PUBLIC_LISTING_VERIFIED`)، ويعرض في الطبيب فقط المنتجات التي ما زالت منشورة ولها issues؛ 53 اختباراً ناجحاً.
- **الطبيب 09:33Z:** يعرض الآن مشكلتي تسليم حيّتين إضافة إلى C2، و6 بنود مؤسس؛ لا تغيير على المنتجات أو الملفات الحية.
- **CI:** `bddc95b4` PASS (`50267915317`).

### 2026-12-18 (جولة 59 — تجهيز إصلاح محلي للمنتجين الحيين THIN_DELIVERABLE دون نشر)

- **الحالة:** `blayvb` (8,922 B) و`edgiq` (9,198 B) ما زالا حيّين وموسومين `THIN_DELIVERABLE`؛ لم يُرفع أي ملف ولم يتغير أي listing أو سعر أو وصف، ولا إنفاق.
- **blayvb:** أُعدّ `books/repair_2026-12-18/blayvb/B12-001_freelancer_rate_raise_calculator_v2.xlsx` (15,388 B، 7 أوراق، 65 صيغة، `file_testing_engine` PASS)؛ يضيف سيناريوهات، دليل تسعير، قوالب رفع، ويصلح خلايا التحقق.
- **edgiq:** أُعدّت حزمة `books/repair_2026-12-18/edgiq/uk_deposit_recovery_pack_v2.zip` (20,611 B) = مصنف 8 أوراق/37 صيغة (15,222 B) + دليل PDF 3 صفحات (8,337 B) + README. يُصلح مرجعاً ذاتياً في `Deposit_Tracker` ويستبدل تقدير 79% بسيناريوهات شفافة، مع مصادر رسمية UK صُحّحت 2026-12-18.
- **التحقق:** لا مراجع ذاتية في الصيغ؛ `file_testing_engine` PASS للـxlsx وPDF وZIP (PDF: 0 overlaps/glyphs). **حدود:** لا Excel/LibreOffice على الجهاز لإعادة حساب الصيغ فعلياً، والمحتوى القانوني معلومات عامة لا استشارة.
- **البيان:** `reports/repairs/THIN_DELIVERABLE_REPAIR_2026-12-18.json` و`.md` يتضمنان hashes/bytes قبل-بعد وخطة الرفع والتراجع؛ ملفات المنتجات في مسار مهمَل ولا تُلتزم. التطبيق يحتاج موافقة مؤسس + Gumroad token صالح. عنصر الطابور `763d12d252a8` قديم ولم يُعدّل.
