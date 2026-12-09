'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  activeLlmClient,
  activeLlmModel,
  activeProvider,
  GROQ_MODEL,
  DEEPSEEK_MODEL,
} = require('../lib/llm_client');

const fakeGroq = {
  chat: {
    completions: {
      create: async () => ({ choices: [{ message: { content: 'groq' } }] }),
    },
  },
};

test('default provider is groq and returns the injected groq client', () => {
  const env = {};
  assert.equal(activeProvider(env), 'groq');
  assert.equal(activeLlmClient({ groqClient: fakeGroq, env }), fakeGroq);
  assert.equal(activeLlmModel(env), GROQ_MODEL);
});

test('GF_AI_PROVIDER=deepseek selects the DeepSeek client and model', async () => {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    calls.push({ url, opts });
    return {
      ok: true,
      json: async () => ({
        choices: [{ message: { content: 'deep' } }],
        usage: { total_tokens: 3 },
      }),
    };
  };
  const env = { GF_AI_PROVIDER: 'deepseek', DEEPSEEK_API_KEY: 'test-key' };

  assert.equal(activeProvider(env), 'deepseek');
  assert.equal(activeLlmModel(env), DEEPSEEK_MODEL);

  const client = activeLlmClient({ groqClient: fakeGroq, env, fetchImpl });
  const out = await client.chat.completions.create({
    model: activeLlmModel(env),
    max_tokens: 10,
    messages: [{ role: 'user', content: 'hi' }],
  });

  assert.equal(out.choices[0].message.content, 'deep');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'https://api.deepseek.com/chat/completions');
  assert.match(calls[0].opts.headers.Authorization, /^Bearer /);
});

test('DEEPSEEK_MODEL overrides the default DeepSeek model', () => {
  assert.equal(
    activeLlmModel({ GF_AI_PROVIDER: 'deepseek', DEEPSEEK_MODEL: 'deepseek-reasoner' }),
    'deepseek-reasoner'
  );
});

test('deepseek without a key fails closed with a clear message', () => {
  assert.throws(
    () => activeLlmClient({
      env: { GF_AI_PROVIDER: 'deepseek' },
      fetchImpl: async () => ({ ok: true }),
    }),
    /DEEPSEEK_API_KEY is not set/
  );
});
