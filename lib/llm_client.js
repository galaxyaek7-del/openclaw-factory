'use strict';

const { activeProvider, deepseekClient } = require('./agent_runtime');

const GROQ_MODEL = 'openai/gpt-oss-20b';
const DEEPSEEK_MODEL = 'deepseek-chat';

function activeLlmModel(env = process.env) {
  if (activeProvider(env) === 'deepseek') {
    return String(env.DEEPSEEK_MODEL || DEEPSEEK_MODEL).trim() || DEEPSEEK_MODEL;
  }
  return GROQ_MODEL;
}

function activeLlmClient({ groqClient, env = process.env, fetchImpl = global.fetch } = {}) {
  if (activeProvider(env) === 'deepseek') {
    return deepseekClient({ env, fetchImpl });
  }
  return groqClient;
}

module.exports = { activeLlmClient, activeLlmModel, activeProvider, GROQ_MODEL, DEEPSEEK_MODEL };
