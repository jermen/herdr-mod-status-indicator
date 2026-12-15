import test from 'node:test';
import assert from 'node:assert/strict';
import { fields, showsCost, byHost, workingChildren, modelLook, tabIcons } from '../mods/status-indicator/metrics.js';

test('exact thresholds, expiry and freshness', () => {
  const now = 2000;
  const [h,w,c] = fields({h:{used:40,at:1100},w:{used:80,at:1099},ctx:80.01},now);
  assert.deepEqual([h.tone,h.stale,w.tone,w.stale,c.tone], ['muted',false,'ansi3',true,'ansi1']);
  assert.equal(fields({h:{used:0,reset:2000,at:1100}},now)[0].text,'—');
  assert.equal(fields({w:{used:0}},now)[1].text,'0%');
  assert.equal(fields({w:{used:0}},now)[1].stale,true);
});
test('unknown is not zero or imaginary spending', () => {
  assert.deepEqual(fields({}).map(f=>f.text), ['—','—','—']);
  assert.deepEqual(fields({cost:2.45,ctx:0}).map(f=>f.text), ['$2.45','0%']);
});
test('a session without a quota shows its cost; one with a quota keeps its gauges', () => {
  const text = (s) => fields(s, 1000).map(f => (f.name ? `${f.name} ` : '') + f.text);
  const week = {used:32, at:990};
  // No quota: the amount, a zero included, and a placeholder until the first one arrives.
  assert.deepEqual(text({ctx:12, cost:12.214}), ['$12.21', 'ctx 12%']);
  assert.deepEqual(text({ctx:0, cost:0, h:null, w:null}), ['$0.00', 'ctx 0%']);
  assert.deepEqual(fields({ctx:5, cost:null}), [{name:'', text:'USD —', tone:'dim'}, fields({ctx:5})[2]]);
  for (const odd of [-1, '3', NaN, Infinity, true, {}]) assert.equal(text({cost:odd})[0], 'USD —', String(odd));
  // A quota, its own or an account's: the gauges, whatever the session has cost.
  assert.deepEqual(text({ctx:30, cost:3.75, w:week}), ['5h —', 'wk 32%', 'ctx 30%']);
  assert.deepEqual(text({ctx:30, cost:null, h:{used:7, at:990}}), ['5h 7%', 'wk —', 'ctx 30%']);
  assert.deepEqual(text({cost:3.75, w:{...week, reset:900}}), ['5h —', 'wk —', 'ctx —'], 'an expired window is still a quota');
  // Agents that report no cost at all (Codex, unmatched rows) keep their gauges.
  assert.deepEqual(text({ctx:9, h:null, w:null}), ['5h —', 'wk —', 'ctx 9%']);
  assert.deepEqual([{}, {h:null}, {cost:undefined}, {cost:1, w:week}, undefined, null, 5, 'x'].map(showsCost), Array(8).fill(false));
  assert.deepEqual([{cost:1}, {cost:null}, {cost:0, h:null, w:null}].map(showsCost), [true, true, true]);
});
test('only working direct child agents count', () => {
  const t = {state:'live',status:'working',program:{agent:true},parent:'vps/t1'};
  assert.deepEqual([...workingChildren([t,t,{...t,status:'done'},{...t,program:{}},{...t,state:'finished'}])], [['vps/t1',2]]);
});
test('identical terminal IDs on different hosts stay separate', () => {
  assert.deepEqual([...byHost(['t1','vps/t1','vps/t2','bad'].map(address=>({address})))], [['',['t1']],['vps',['t1','t2']]]);
});
test('tab icons: only where the model\'s maker looks different from the program, per machine', () => {
  const codex = { key: 'codex', icon: 'icons/codex.svg', tint: false };
  const lumoCode = { key: 'agent', icon: 'icons/agent.svg', tint: true };
  const list = [{ address: 't1', app: 'codex', program: codex }, { address: 'gw/t1', app: 'codex', program: codex },
    { address: 't2', app: 'lumo', program: lumoCode }, { address: 't3', app: 'claude-code', program: { icon: 'icons/claude.svg', tint: false } }];
  const samples = new Map([['', { t1: { model: 'gpt-6.2-sol' }, t3: { model: 'claude-opus-5-5' } }], ['gw', { t1: {} }]]);
  const icons = tabIcons(list, samples);
  assert.deepEqual(icons, { t1: { icon: 'mods/agents-with-usage/openai.svg', tint: true }, t2: { icon: 'mods/agents-with-usage/lumo.svg', tint: true } });
  icons.t1.icon = 'changed';
  assert.equal(modelLook('gpt-6.2-sol').icon, 'mods/agents-with-usage/openai.svg', 'a copy, not the table\'s own entry');
  assert.deepEqual(modelLook(null, 'claude-code'), null);
});
