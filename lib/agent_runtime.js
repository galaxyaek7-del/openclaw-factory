// Galaxy Forge -- agent runtime: one invocation path with evidence (2026-10-23).
//
// The six personas in lib/agent_prompts.js were called from three places
// (POST /api/agent/:name, the Scout pipeline's brief, Publisher SEO) and none
// recorded anything: connection_verifier.py could only report them UNKNOWN.
// invokeAgent() is the shared path. Every call appends one JSON line to
// data/agent_executions.jsonl:
//   task_id, correlation_id, agent, source, started_at, duration_ms,
//   outcome (ok | invalid_output | timeout | error), model, output_chars,
//   tokens when the provider returns them, and a sanitized error.
// Never logged: prompts, outputs, API keys, request headers.
//
// The client is injected (Groq SDK shape: client.chat.completions.create),
// so tests use a fake and never reach the network.

const fs = require('fs');
const path = require('path');
const { readJsonlEntries } = require('./jsonl');
const { underTestRunner } = require('./test_context');
const crypto = require('crypto');

const DEFAULT_LOG = path.join(__dirname, '..', 'data', 'agent_executions.jsonl');
const DEFAULT_MODEL = 'openai/gpt-oss-20b';
// 2026-12-05: the six personas can run on DeepSeek instead of Groq with no
// call-site change. GF_AI_PROVIDER=deepseek selects it; the default stays
// Groq so an existing deployment is untouched until the operator opts in.
// DeepSeek is OpenAI-compatible, so the same {choices, usage} shape is
// returned and invokeAgent's timeout/retry/validation logic is unchanged.
const DEEPSEEK_API_URL = 'https://api.deepseek.com/chat/completions';
const DEEPSEEK_DEFAULT_MODEL = 'deepseek-chat';

function activeProvider(env = process.env) {
  return String(env.GF_AI_PROVIDER || 'groq').trim().toLowerCase() === 'deepseek' ? 'deepseek' : 'groq';
}

// A real DeepSeek client with the same shape as the injected Groq SDK
// (client.chat.completions.create). Never includes the key in an error.
function deepseekClient({ env = process.env, fetchImpl = global.fetch } = {}) {
  const key = String(env.DEEPSEEK_API_KEY || '').trim();
  if (!key) throw new Error('DEEPSEEK_API_KEY is not set in the environment or .env');
  if (typeof fetchImpl !== 'function') throw new Error('no fetch implementation available for DeepSeek');
  return {
    chat: {
      completions: {
        create: async ({ model, max_tokens, messages }) => {
          const res = await fetchImpl(DEEPSEEK_API_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
            body: JSON.stringify({ model, max_tokens, messages }),
          });
          if (!res || !res.ok) throw new Error(`DeepSeek HTTP ${res ? res.status : 'unknown'}`);
          const data = await res.json();
          const msg = data && data.choices && data.choices[0] && data.choices[0].message;
          if (!msg) throw new Error('DeepSeek returned no message');
          return {
            choices: [{ message: { content: msg.content || '', reasoning: msg.reasoning_content || '' } }],
            usage: data.usage || {},
          };
        },
      },
    },
  };
}
// Groq budgets are per model. On 2026-11-07 the default model (20b) failed 29 of 74 calls on its daily/minute budget while gpt-oss-120b
// had 68 of 68 ok. An agent call that hits a budget limit on the default model retries once on the fallback model (its own budget);
// GF_AGENT_FALLBACK_MODEL=off disables it.
const BUDGET_ERROR = /rate limit reached|tokens per (day|minute)|429|rate_limit_exceeded/i;
function fallbackModel(model, env = process.env) {
  if (activeProvider(env) === 'deepseek') return null;
  const f = String(env.GF_AGENT_FALLBACK_MODEL || 'openai/gpt-oss-120b').trim();
  return model === DEFAULT_MODEL && f && f.toLowerCase() !== 'off' && f !== model ? f : null;
}
// Real Scout runs failed at 00:0x-00:3x UTC on 2026-11-22/23/26/27 with a bare
// "Connection error." while the same step succeeded later the same day. A
// transient network failure is retried a bounded number of times with a short
// backoff; budget errors keep their own single fallback-model path and a
// timeout is never retried (it already consumed the caller's time budget).
const TRANSIENT_ERROR = /connection error|econnreset|econnrefused|epipe|enotfound|etimedout|socket hang up|network error|fetch failed|getaddrinfo|temporary failure in name resolution/i;
function transientAttempts(env = process.env) {
  const n = Number(env.GF_AGENT_TRANSIENT_RETRIES);
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : 1;
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const SECRET_PATTERNS = [/gsk_[A-Za-z0-9]{10,}/g, /sk-[A-Za-z0-9_-]{10,}/g, /Bearer\s+[A-Za-z0-9._-]+/gi,
  /pdl_[a-z]+_[A-Za-z0-9_]+/g, /bot\d+:[A-Za-z0-9_-]{20,}/g, /access_token=[^&\s]+/g];

function sanitizeError(err) {
  let msg = String((err && err.message) || err || 'unknown error');
  for (const p of SECRET_PATTERNS) msg = msg.replace(p, '[REDACTED]');
  return msg.slice(0, 300);
}

function newId(prefix) {
  return `${prefix}_${crypto.randomBytes(8).toString('hex')}`;
}

// Telemetry must never break an agent call, and it must never land in the
// production ledger by accident (2026-12-09).
//
// The default target is data/agent_executions.jsonl, which the doctor and
// scripts/agent_kpis.py read as measured fact. A test that forgets to pass
// logPath used to append there silently: 80 synthetic rows (task ids
// retry-429 / retry-429-fail / retry-contract, produced only by
// tests/test_agent_chain_e2e.js) sat in the production file and inflated
// scout's execution count from 766 to 846. They never flipped a flag — the
// flags come from data/agent_tasks.jsonl, which stayed clean — but a ledger
// the factory calls evidence must not contain another process's fixtures.
//
// So: an explicit logPath always wins (production callers and tests both pass
// one), AGENT_EXECUTION_LOG always wins (an operator's own choice), and with
// neither, a test runner gets no write at all instead of the production file.
function recordAgentExecution(entry, logPath) {
  const target = logPath || process.env.AGENT_EXECUTION_LOG || null;
  if (!target) {
    if (underTestRunner()) return false;
    return appendEntry(DEFAULT_LOG, entry);
  }
  return appendEntry(target, entry);
}

function appendEntry(target, entry) {
  try {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.appendFileSync(target, JSON.stringify(entry) + '\n');
    return true;
  } catch (_) { return false; } /* telemetry must never break an agent call */
}

// Contract: an agent's output is non-empty text within sane bounds.
function validateAgentOutput(content, { minChars = 1, maxChars = 50000 } = {}) {
  if (typeof content !== 'string') return { ok: false, reason: 'output is not text' };
  const t = content.trim();
  if (t.length < minChars) return { ok: false, reason: 'empty output' };
  if (t.length > maxChars) return { ok: false, reason: `output longer than ${maxChars} chars` };
  return { ok: true };
}

function withTimeout(promise, ms) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(Object.assign(new Error(`timed out after ${ms} ms`), { timeout: true })), ms); }),
  ]).finally(() => clearTimeout(timer));
}

/**
 * Invoke one agent persona. Never throws: returns
 * { ok, content, error, telemetry }.
 */
async function invokeAgent({ name, config, messages, message, client, systemPrefix = '', model = null,
  maxTokens = 1024, timeoutMs = 60000, source = 'api', correlationId, taskId, logPath, now = () => Date.now(),
  validate = validateAgentOutput, emptyRetry = true, transientRetries = transientAttempts(), transientBackoffMs = 300,
  env = process.env, fetchImpl = global.fetch } = {}) {
  const provider = activeProvider(env);
  const effectiveModel = model || (provider === 'deepseek' ? String(env.DEEPSEEK_MODEL || DEEPSEEK_DEFAULT_MODEL).trim() : DEFAULT_MODEL);
  const telemetry = {
    task_id: taskId || newId('task'),
    correlation_id: correlationId || newId('corr'),
    agent: name,
    source,
    started_at: new Date(now()).toISOString(),
    provider,
    model: effectiveModel,
  };
  const t0 = now();
  const finish = (fields) => {
    Object.assign(telemetry, fields, { duration_ms: now() - t0 });
    recordAgentExecution(telemetry, logPath);
    return telemetry;
  };
  if (!config || !config.system) {
    // Truth First (2026-12-09): the name may be perfectly valid — what is missing
    // is the persona. "unknown agent: scout" blamed the agent for a caller that
    // forgot `config:`, and sent a real investigation after a phantom
    // ("is scout registered?") when lib/agent_chain.js:157 simply had
    // step.config undefined. 12 rows in data/agent_executions.jsonl carried that
    // message on 2026-11-20 while scout was running fine everywhere else.
    // failureKind() is unaffected: this text matches none of its substrings, so
    // it still classifies as 'error' and retries exactly as before.
    const error = `no agent config for ${name}: pass config with a system prompt (AGENT_PROMPTS[${JSON.stringify(name)}])`;
    return { ok: false, content: null, error, telemetry: finish({ outcome: 'error', error }) };
  }
  let effectiveClient;
  try {
    effectiveClient = provider === 'deepseek' ? deepseekClient({ env, fetchImpl }) : client;
  } catch (e) {
    const error = sanitizeError(e);
    return { ok: false, content: null, error, telemetry: finish({ outcome: 'error', error }) };
  }
  if (!effectiveClient) {
    return { ok: false, content: null, error: 'no model client configured', telemetry: finish({ outcome: 'error', error: 'no model client configured' }) };
  }
  const msgs = messages || [
    { role: 'system', content: systemPrefix + config.system },
    { role: 'user', content: message || config.trigger },
  ];
  try {
    const callModel = async (modelName) => {
      for (let attempt = 0; ; attempt += 1) {
        try {
          return await withTimeout(effectiveClient.chat.completions.create({ model: modelName, max_tokens: maxTokens, messages: msgs }), timeoutMs);
        } catch (e) {
          const transient = !(e && e.timeout) && TRANSIENT_ERROR.test(String((e && e.message) || e));
          if (!transient || attempt >= transientRetries) throw e;
          telemetry.transient_retry = (telemetry.transient_retry || 0) + 1;
          if (transientBackoffMs > 0) await sleep(transientBackoffMs * (attempt + 1));
        }
      }
    };
    let response;
    try {
      response = await callModel(effectiveModel);
    } catch (e) {
      const alt = !(e && e.timeout) && BUDGET_ERROR.test(String((e && e.message) || e)) ? fallbackModel(effectiveModel, env) : null;
      if (!alt) throw e;
      telemetry.fallback_from = effectiveModel;
      telemetry.model = alt;
      response = await callModel(alt);
    }
    let content = response && response.choices && response.choices[0] && response.choices[0].message
      ? response.choices[0].message.content : null;
    let usage = (response && response.usage) || {};
    // gpt-oss models can spend the whole max_tokens budget reasoning and return empty text (4 Scout/QA calls, 2026-10-23..11-07):
    // retry once with double the budget before reporting an invalid output.
    if ((typeof content !== 'string' || !content.trim()) && emptyRetry && !telemetry.empty_retry) {
      telemetry.empty_retry = true;
      const used = telemetry.model || effectiveModel;
      const again = await withTimeout(effectiveClient.chat.completions.create({ model: used, max_tokens: Math.min(maxTokens * 2, 4096), messages: msgs }), timeoutMs);
      content = again && again.choices && again.choices[0] && again.choices[0].message ? again.choices[0].message.content : null;
      usage = (again && again.usage) || usage;
    }
    const v = validate(content);
    const fields = { output_chars: typeof content === 'string' ? content.length : 0,
      prompt_tokens: usage.prompt_tokens, completion_tokens: usage.completion_tokens };
    if (!v.ok) {
      return { ok: false, content, error: v.reason, telemetry: finish({ ...fields, outcome: 'invalid_output', error: v.reason }) };
    }
    return { ok: true, content, error: null, telemetry: finish({ ...fields, outcome: 'ok' }) };
  } catch (err) {
    const error = sanitizeError(err);
    return { ok: false, content: null, error, telemetry: finish({ outcome: err && err.timeout ? 'timeout' : 'error', error }) };
  }
}

function readAgentExecutions(logPath = process.env.AGENT_EXECUTION_LOG || DEFAULT_LOG) {
  return readJsonlEntries(logPath);
}

module.exports = { fallbackModel, invokeAgent, recordAgentExecution, readAgentExecutions, validateAgentOutput, sanitizeError, activeProvider, deepseekClient, DEFAULT_LOG };
