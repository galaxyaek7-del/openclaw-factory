// lib/agent_runtime.js -- one agent invocation path with execution evidence.
// Fake model clients only; nothing reaches the network.
//
//   node --test tests/test_agent_runtime.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const rt = require('../lib/agent_runtime');
const AGENT_PROMPTS = require('../lib/agent_prompts');

function tmpLog() {
  return path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'gf_agents_')), 'agent_executions.jsonl');
}
const client = (impl) => ({ chat: { completions: { create: impl } } });
const reply = (content, usage) => async () => ({ choices: [{ message: { content } }], usage });

test('the six personas exist with a system prompt and a trigger', () => {
  assert.deepEqual(Object.keys(AGENT_PROMPTS), ['scout', 'builder', 'design', 'qa', 'publisher', 'finance']);
  for (const [name, cfg] of Object.entries(AGENT_PROMPTS)) {
    assert.ok(cfg.system && cfg.trigger, name);
  }
});

test('a successful call returns content and records one execution line', async () => {
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, client: client(reply('checklist ok', { prompt_tokens: 10, completion_tokens: 3 })),
    logPath: log, correlationId: 'corr_test' });
  assert.equal(r.ok, true);
  assert.equal(r.content, 'checklist ok');
  const lines = rt.readAgentExecutions(log);
  assert.equal(lines.length, 1);
  const e = lines[0];
  for (const k of ['task_id', 'correlation_id', 'agent', 'source', 'started_at', 'duration_ms', 'outcome', 'model']) assert.ok(k in e, k);
  assert.equal(e.agent, 'qa');
  assert.equal(e.outcome, 'ok');
  assert.equal(e.correlation_id, 'corr_test');
  assert.equal(e.completion_tokens, 3);
});

test('the log never contains the prompt or the output text', async () => {
  const log = tmpLog();
  await rt.invokeAgent({ name: 'finance', config: AGENT_PROMPTS.finance, message: 'CONFIDENTIAL-INPUT',
    client: client(reply('CONFIDENTIAL-OUTPUT')), logPath: log });
  const raw = fs.readFileSync(log, 'utf8');
  assert.ok(!raw.includes('CONFIDENTIAL-INPUT'));
  assert.ok(!raw.includes('CONFIDENTIAL-OUTPUT'));
  assert.ok(!raw.includes(AGENT_PROMPTS.finance.system.slice(0, 30)));
});

test('empty output is recorded as invalid_output, not success', async () => {
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'design', config: AGENT_PROMPTS.design, client: client(reply('   ')), logPath: log });
  assert.equal(r.ok, false);
  assert.equal(rt.readAgentExecutions(log)[0].outcome, 'invalid_output');
});

test('a hung provider times out and is recorded', async () => {
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'scout', config: AGENT_PROMPTS.scout, client: client(() => new Promise(() => {})),
    timeoutMs: 50, logPath: log });
  assert.equal(r.ok, false);
  assert.equal(rt.readAgentExecutions(log)[0].outcome, 'timeout');
});

test('provider errors are sanitized: keys never reach the log', async () => {
  const log = tmpLog();
  const boom = async () => { throw new Error('401 invalid key gsk_ABCDEFGHIJKLMNOPQRSTUV for Bearer xyz.abc'); };
  const r = await rt.invokeAgent({ name: 'builder', config: AGENT_PROMPTS.builder, client: client(boom), logPath: log });
  assert.equal(r.ok, false);
  const raw = fs.readFileSync(log, 'utf8');
  assert.ok(!raw.includes('gsk_ABCDEFGHIJKLMNOPQRSTUV'));
  assert.ok(!raw.includes('xyz.abc'));
  assert.ok(raw.includes('[REDACTED]'));
});

test('a missing config is blamed on the config, not on the agent — and nothing is called', async () => {
  const log = tmpLog();
  let called = false;
  const r1 = await rt.invokeAgent({ name: 'ghost', config: undefined, client: client(async () => { called = true; }), logPath: log });
  const r2 = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, client: null, logPath: log });
  assert.equal(r1.ok || r2.ok, false);
  assert.equal(called, false);
  assert.equal(rt.readAgentExecutions(log).length, 2);
  // The old message was `unknown agent: ${name}`, which is false for any
  // registered persona: scout ran fine everywhere else while 12 rows on
  // 2026-11-20 claimed it was unknown. What was actually missing was step.config.
  assert.match(r1.error, /^no agent config for ghost:/);
  assert.match(r1.error, /AGENT_PROMPTS\["ghost"\]/);
  assert.ok(!/unknown agent/.test(r1.error), r1.error);
  assert.equal(r2.error, 'no model client configured');
});

// 80 synthetic rows (retry-429 / retry-429-fail / retry-contract) reached
// data/agent_executions.jsonl because a caller omitted logPath while running
// under the gate. The flags come from agent_tasks.jsonl and were unaffected,
// but the execution counts were: scout read 846 instead of 766.
test('with no logPath at all, a test runner never writes the production ledger', () => {
  const prod = path.join(__dirname, '..', 'data', 'agent_executions.jsonl');
  const before = fs.existsSync(prod) ? fs.readFileSync(prod, 'utf8') : '';
  const wrote = rt.recordAgentExecution({ agent: 'scout', source: 'unit_test', outcome: 'ok' });
  const after = fs.existsSync(prod) ? fs.readFileSync(prod, 'utf8') : '';
  assert.equal(wrote, false, 'the guard must refuse the default target under a test');
  assert.equal(after, before, 'data/agent_executions.jsonl must not grow from a test');
});

test('an explicit logPath still records, so passing one is never blocked', () => {
  const log = tmpLog();
  assert.equal(rt.recordAgentExecution({ agent: 'qa', outcome: 'ok' }, log), true);
  assert.equal(rt.readAgentExecutions(log).length, 1);
});

test('a budget error on the default model retries once on the fallback model and records it', async () => {
  const { invokeAgent: inv } = require('../lib/agent_runtime');
  const seen = [];
  const client = { chat: { completions: { create: async ({ model }) => {
    seen.push(model);
    if (model === 'openai/gpt-oss-20b') throw new Error('429 Rate limit reached for model on tokens per day (TPD)');
    return { choices: [{ message: { content: 'ok text' } }], usage: { prompt_tokens: 3, completion_tokens: 4 } };
  } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'qa', config: { system: 's' }, message: 'm', client, logPath });
  assert.equal(r.ok, true);
  assert.deepEqual(seen, ['openai/gpt-oss-20b', 'openai/gpt-oss-120b']);
  assert.equal(r.telemetry.fallback_from, 'openai/gpt-oss-20b');
  assert.equal(r.telemetry.model, 'openai/gpt-oss-120b');
});

test('no fallback for other errors, explicit models, or when switched off', async () => {
  const { invokeAgent: inv, fallbackModel } = require('../lib/agent_runtime');
  assert.equal(fallbackModel('openai/gpt-oss-120b'), null);
  assert.equal(fallbackModel('openai/gpt-oss-20b', { GF_AGENT_FALLBACK_MODEL: 'off' }), null);
  let calls = 0;
  const client = { chat: { completions: { create: async () => { calls += 1; throw new Error('500 server error'); } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar2_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'qa', config: { system: 's' }, message: 'm', client, logPath });
  assert.equal(r.ok, false);
  assert.equal(calls, 1);
});

test('an empty reply is retried once with a larger token budget', async () => {
  const { invokeAgent: inv } = require('../lib/agent_runtime');
  const budgets = [];
  const client = { chat: { completions: { create: async ({ max_tokens }) => {
    budgets.push(max_tokens);
    return { choices: [{ message: { content: budgets.length === 1 ? '' : 'real answer' } }], usage: { prompt_tokens: 1, completion_tokens: 1 } };
  } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar3_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'scout', config: { system: 's' }, message: 'm', client, logPath, maxTokens: 800 });
  assert.equal(r.ok, true);
  assert.deepEqual(budgets, [800, 1600]);
  assert.equal(r.telemetry.empty_retry, true);
});

test('a reply that stays empty after the retry is still reported invalid, with only one retry', async () => {
  const { invokeAgent: inv } = require('../lib/agent_runtime');
  let calls = 0;
  const client = { chat: { completions: { create: async () => { calls += 1; return { choices: [{ message: { content: '' } }] }; } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar4_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'scout', config: { system: 's' }, message: 'm', client, logPath });
  assert.equal(r.ok, false);
  assert.equal(calls, 2);
});

test('a transient connection error is retried once, bounded, and recorded', async () => {
  const { invokeAgent: inv } = require('../lib/agent_runtime');
  let calls = 0;
  const client = { chat: { completions: { create: async () => {
    calls += 1;
    if (calls === 1) throw new Error('Connection error.');
    return { choices: [{ message: { content: 'recovered' } }], usage: {} };
  } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar5_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'scout', config: { system: 's' }, message: 'm', client, logPath, transientBackoffMs: 1 });
  assert.equal(r.ok, true);
  assert.equal(r.content, 'recovered');
  assert.equal(calls, 2);
  assert.equal(r.telemetry.transient_retry, 1);
});

test('a persistent connection error stops at the configured retry bound', async () => {
  const { invokeAgent: inv } = require('../lib/agent_runtime');
  let calls = 0;
  const client = { chat: { completions: { create: async () => { calls += 1; throw new Error('fetch failed'); } } } };
  const logPath = require('path').join(require('os').tmpdir(), `ar6_${process.pid}_${Date.now()}.jsonl`);
  const r = await inv({ name: 'qa', config: { system: 's' }, message: 'm', client, logPath, transientRetries: 2, transientBackoffMs: 1 });
  assert.equal(r.ok, false);
  assert.equal(calls, 3);
  assert.equal(r.telemetry.transient_retry, 2);
  assert.equal(r.telemetry.outcome, 'error');
});

test('GF_AI_PROVIDER=deepseek routes the six personas to DeepSeek via fetch, not Groq', async () => {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, status: 200, json: async () => ({ choices: [{ message: { content: 'ds answer' } }], usage: { prompt_tokens: 7, completion_tokens: 2 } }) };
  };
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, message: 'm', logPath: log,
    env: { GF_AI_PROVIDER: 'deepseek', DEEPSEEK_API_KEY: 'sk-test' }, fetchImpl });
  assert.equal(r.ok, true);
  assert.equal(r.content, 'ds answer');
  assert.equal(r.telemetry.provider, 'deepseek');
  assert.equal(r.telemetry.model, 'deepseek-chat');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'https://api.deepseek.com/chat/completions');
  assert.equal(calls[0].opts.headers.Authorization, 'Bearer sk-test');
  const body = JSON.parse(calls[0].opts.body);
  assert.equal(body.model, 'deepseek-chat');
  assert.deepEqual(body.messages.map((m) => m.role), ['system', 'user']);
  assert.equal(body.messages[1].content, 'm');
});

test('DeepSeek without DEEPSEEK_API_KEY fails clearly and never calls the network', async () => {
  let called = false;
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, message: 'm', logPath: log,
    env: { GF_AI_PROVIDER: 'deepseek' }, fetchImpl: async () => { called = true; } });
  assert.equal(r.ok, false);
  assert.match(r.error, /DEEPSEEK_API_KEY/);
  assert.equal(called, false);
  assert.equal(rt.readAgentExecutions(log)[0].outcome, 'error');
});

test('a DeepSeek HTTP error is recorded without leaking the key', async () => {
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, message: 'm', logPath: log,
    env: { GF_AI_PROVIDER: 'deepseek', DEEPSEEK_API_KEY: 'sk-secret-value' },
    fetchImpl: async () => ({ ok: false, status: 401 }) });
  assert.equal(r.ok, false);
  assert.match(r.error, /DeepSeek HTTP 401/);
  const raw = fs.readFileSync(log, 'utf8');
  assert.ok(!raw.includes('sk-secret-value'));
});

test('DeepSeek 429 is not retried on a Groq fallback model', async () => {
  let calls = 0;
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, message: 'm', logPath: log,
    env: { GF_AI_PROVIDER: 'deepseek', DEEPSEEK_API_KEY: 'sk-test' },
    fetchImpl: async () => { calls += 1; return { ok: false, status: 429 }; } });
  assert.equal(r.ok, false);
  assert.equal(calls, 1);
  assert.equal(r.telemetry.provider, 'deepseek');
  assert.equal(r.telemetry.fallback_from, undefined);
});

test('the default provider stays Groq and records it', async () => {
  const log = tmpLog();
  const r = await rt.invokeAgent({ name: 'qa', config: AGENT_PROMPTS.qa, client: client(reply('groq answer')), logPath: log, env: {} });
  assert.equal(r.ok, true);
  assert.equal(r.telemetry.provider, 'groq');
  assert.equal(r.telemetry.model, 'openai/gpt-oss-20b');
});
