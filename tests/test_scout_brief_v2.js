// Scout prompt v2: parser contract, decline path, and the off-by-default flag (2026-11-06).
const assert = require('assert');
const { scoutBriefPromptV2, parseScoutBriefV2, V2_SYSTEM } = require('../lib/scout_brief_v2');
const good = '##TITLE##\nBreak-Even Calculator for a Small Shop\n##TOPIC##\nComputes monthly break-even sales.\n##AUDIENCE##\nShop owners\n##PRICE##\n$29\n##CHAPTERS##\n6';
const p = parseScoutBriefV2(good);
assert.strictEqual(p.title, 'Break-Even Calculator for a Small Shop'); assert.strictEqual(p.price, 29); assert.strictEqual(p.chapters, 6);
assert.strictEqual(parseScoutBriefV2(good.replace('$29', '$99')), null, 'price outside 9-49 is a contract failure');
assert.strictEqual(parseScoutBriefV2(good.replace('6', '12')), null, 'chapters outside 4-9 is a contract failure');
assert.strictEqual(parseScoutBriefV2('no sections here'), null);
const d = parseScoutBriefV2('##TITLE##\nNONE\n##TOPIC##\nno money decision behind this input\n##AUDIENCE##\nnone\n##PRICE##\n0\n##CHAPTERS##\n0');
assert.strictEqual(d.declined, true);
assert.ok(/NONE/.test(scoutBriefPromptV2('x')) && /Input[^\n]*x/.test(scoutBriefPromptV2('x')));
assert.ok(/Excel workbooks/.test(V2_SYSTEM));
assert.ok(/100,000/.test(V2_SYSTEM) && /Truth first/.test(V2_SYSTEM), 'mission is injected into the scout');

const rc = (v) => { delete require.cache[require.resolve('../lib/research_chain')]; if (v === undefined) delete process.env.GF_SCOUT_PROMPT; else process.env.GF_SCOUT_PROMPT = v; return require('../lib/research_chain'); };
let c = rc(undefined);
assert.ok(c.researchSteps()[0].config.system.includes('كتب') || !c.researchSteps()[0].config.system.includes('Excel workbooks'), 'default is v1');
assert.ok(c.scoutContract(good.replace('$29', '$99')), 'v1 contract is unchanged: it accepts a $99 brief that v2 refuses');
c = rc('v2');
assert.ok(c.researchSteps()[0].config.system.includes('Excel workbooks'), 'flag selects v2 system prompt');
assert.ok(c.scoutContract(good).brief.price === 29);
assert.ok(c.researchSteps()[1].config.system.includes('BRIEF'), 'flag also selects the matched QA reviewer');
const dec = c.scoutContract('##TITLE##\nNONE\n##TOPIC##\nx');
assert.ok(dec && dec.scout_declined && !dec.brief, 'a decline is a valid stop, never a brief');
assert.ok(/declined/.test(c.researchSteps()[0].stopIf(dec)), 'the step stops instead of retrying as a contract miss');
assert.strictEqual(c.researchSteps()[0].stopIf({}), null);
rc(undefined);
console.log('test_scout_brief_v2: ok');

// Four production agents: v2 personas only under the flag.
{
  const pcmod = () => { delete require.cache[require.resolve('../lib/product_chain')]; return require('../lib/product_chain'); };
  const cfgs = (v) => { if (v === undefined) delete process.env.GF_SCOUT_PROMPT; else process.env.GF_SCOUT_PROMPT = v; return pcmod().productSteps({ packagesDir: require('os').tmpdir() }); };
  const names = ['finance_pricing', 'design_brief', 'builder_outline', 'publisher_listing'];
  const off = cfgs(undefined), on = cfgs('v2');
  for (const n of names) {
    assert.ok(!/Galaxy Forge sells Excel workbooks/.test(off.find((s) => s.id === n).config.system), n + ' default stays v1');
    assert.ok(/Galaxy Forge sells Excel workbooks/.test(on.find((s) => s.id === n).config.system), n + ' flag selects v2 persona');
  }
  delete process.env.GF_SCOUT_PROMPT;
  console.log('test_scout_brief_v2 personas: ok');
}
