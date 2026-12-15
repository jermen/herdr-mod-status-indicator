// The generated Agents-row code, run under Node with stand-ins for GPUI. `herdr-app check`
// draws the Agents list empty, so it never runs this code; here every row kind is drawn.
// Element methods are accepted by name, so this catches JavaScript errors, not GPUI ones.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { fields, modelLook } from '../mods/status-indicator/metrics.js';

const root = fileURLToPath(new URL('..', import.meta.url));
const detail = execFileSync('python3', ['-I', '-c',
  'import runpy, sys; sys.stdout.write(runpy.run_path("integrate_sidebar.py")["DETAIL"])'], { cwd: root, encoding: 'utf8' });

let made = 0;
function element() {
  made++;
  const el = { tips: [], widths: [], colors: [], kids: [], pads: [], hatch: false };
  const proxy = new Proxy(el, {
    get(target, name) {
      if (name in target) return target[name];
      return (...args) => {
        if (name === 'when') return args[0] ? args[1](proxy) : proxy;
        if (name === 'tooltip') target.tips.push(args[0]);
        if (name === 'w' && typeof args[0] === 'string') target.widths.push(args[0]);
        if (name === 'bg') target.colors.push(args[0]);
        if (name === 'pl') target.pads.push(args[0]);
        if (name === 'child') target.kids.push(args[0]);
        if (name === 'children') target.kids.push(...args[0]);
        return proxy;
      };
    },
  });
  return proxy;
}
const all = (el, key) => [...(el[key] ?? []), ...(el.kids ?? []).flatMap((k) => (typeof k === 'object' ? all(k, key) : []))];
const hatches = (el) => (el.hatch ? 1 : 0) + (el.kids ?? []).reduce((n, k) => n + (typeof k === 'object' ? hatches(k) : 0), 0);

// Only the import lines differ from the module the app loads: the rest runs as it is.
const body = detail.replace(/^import .*\n/gm, '');
const sidebar = { px: 268, reads: 0 };
const theme = new Proxy({}, { get: (_t, name) => `#${String(name)}` });
const { usageRow, syncLines, UsageLine, modelIcon, sidebarTight } = new Function('h_flex', 'v_flex', 'div', 'run', 'find', 'layout',
  'theme', 'View', 'fields', 'modelLook', 'Background', 'PathBuilder',
  `${body}\nreturn { usageRow, syncLines, UsageLine, modelIcon, sidebarTight };`)(element, element, element, () => null,
  (layout, id) => (id === 'sidebar' && sidebar.px != null ? { size: { px: sidebar.px } } : null),
  () => { sidebar.reads++; return {}; }, () => theme, class {}, fields, modelLook,
  { pattern_slash: () => 'hatch' }, { fill: () => ({ add_polygon: () => ({ build: () => 'face' }) }) });
globalThis.window = { paint_path: () => Object.assign(element(), { hatch: true }) };

// A row whose line has no view of its own yet: the row draws it, as every row did before 2.12.0.
function row(sample, failed = false, tight = false) {
  const view = { samples: new Map([['', { t1: sample }]]), failed: new Set(failed ? [''] : []) };
  return usageRow(view, { address: 't1', pane: 'p1' }, theme, tight, new Set());
}

// Herdr's nested views, as far as the lines use them: cx.new runs init, set_props runs update.
function nested() {
  const log = { made: [], updated: [], released: [] };
  const cx = {
    new(Class, props) {
      const view = new Class(props);
      view.init?.(props, cx);
      const handle = { view, set_props(p) { log.updated.push(p.address); view.update(p); }, release() { log.released.push(this); return true; } };
      log.made.push(handle);
      return handle;
    },
  };
  return { cx, log };
}

test('cache reuse and the cache TTL are two gauges, in that order, after quota and context', () => {
  const fresh = row({ cache: { read: 7500, total: 10000, written: 500, ttl: 300, left: 150 } });
  const tips = all(fresh, 'tips');
  assert.equal(tips.length, 5);
  assert.equal(tips[3], 'Latest request cache reuse: 75% · 7500 of 10000 input tokens from cache · 500 written to cache');
  assert.equal(tips[4], 'Prompt cache expires in 2 min 30 s · 5-minute TTL, restarted by every request');
  const widths = all(fresh, 'widths');
  assert.equal(widths[0], '75.0000%');
  assert.match(widths[1], /^(49\.99\d\d|50\.0000)%$/);
  assert.deepEqual(all(fresh, 'colors').filter((c) => c === '#accent').length, 2);
  assert.equal(hatches(fresh), 3, 'only the three unreported quota and context gauges are hatched');
});

test('the TTL gauge turns yellow in its last fifth and is empty once expired; reuse stays as it was', () => {
  const late = row({ cache: { read: 90, total: 100, ttl: 3600, left: 600 } });
  assert.deepEqual(all(late, 'colors').filter((c) => c === '#accent' || c === '#ansi3'), ['#accent', '#ansi3']);
  const gone = row({ cache: { read: 90, total: 100, ttl: 300, left: -30 } });
  assert.ok(all(gone, 'tips').includes('Prompt cache expired 30 s ago · 5-minute TTL; the next request writes it again'));
  assert.deepEqual(all(gone, 'widths'), ['90.0000%'], 'expired: a plain empty track, no fill');
  assert.equal(hatches(gone), 3);
});

test('the countdown runs from when the reading arrived, not from the host clock', () => {
  const sample = { cache: { ttl: 300, left: 150 } };
  const real = Date.now;
  try {
    const t0 = real();
    Date.now = () => t0;
    row(sample);
    Date.now = () => t0 + 60_000;
    assert.ok(all(row(sample), 'tips').some((t) => t.startsWith('Prompt cache expires in 1 min 30 s')));
  } finally {
    Date.now = real;
  }
});

test('unreported lifetimes and unusable readings are hatched, never a crash', () => {
  for (const cache of [{ idle: 125 }, null, undefined, 'x', 5, { ttl: 300, left: 'soon' }]) {
    const el = row({ ctx: 10, cache });
    assert.equal(hatches(el), 4, JSON.stringify(cache));  // 5h, weekly, reuse, TTL
    assert.ok(all(el, 'tips').includes('Latest request cache reuse: not reported'));
    assert.ok(all(el, 'tips').some((t) => t.startsWith('Prompt cache TTL: not reported')));
  }
  assert.ok(all(row({ cache: { idle: 125 } }), 'tips').includes('Prompt cache TTL: not reported · last request 2 min 5 s ago'));
  assert.equal(all(row({}, true), 'kids').filter((k) => k === 'Collector unavailable').length, 1);
});

test('the icon follows the model, not the program that runs it', () => {
  const claudeCode = { name: 'Claude Code', icon: 'icons/claude.svg', tint: false, agent: true };
  const view = { samples: new Map([['', { t1: { model: 'gpt-6.2-astra' }, t2: { model: 'claude-fable-5-2' }, t3: { model: 'gemini-3-pro' },
    t4: { model: 'mystery-1' }, t5: { model: 42 }, t6: {} }], ['gw', { t1: { model: 'o4-mini' } }]]) };
  const icon = (address) => modelIcon(view, { address, pane: 'p', program: claudeCode }).program;
  const openai = { icon: 'mods/agents-with-usage/openai.svg', tint: true };
  assert.deepEqual(icon('t1'), { ...claudeCode, ...openai }, 'one color in the theme\'s text color, not Codex\'s white tile');
  assert.equal(icon('t1').name, 'Claude Code', 'the name stays the program\'s');
  assert.equal(icon('t2').icon, 'icons/claude.svg');
  assert.deepEqual([icon('t3').icon, icon('t3').tint], ['icons/gemini.svg', true]);
  assert.deepEqual(icon('gw/t1'), { ...claudeCode, ...openai }, 'per machine, like the gauges');
  for (const t of ['t4', 't5', 't6', 't9', 'other/t1']) assert.equal(icon(t), claudeCode, t);
  const a = { address: 't1', pane: 'p', program: claudeCode, focused: true };
  assert.equal(modelIcon(view, a).focused, true);
  assert.equal(a.program, claudeCode, 'the agent itself is not changed');
});

test('Lumo models and Lumo Code itself get the Lumo cat', () => {
  const claudeCode = { key: 'claude', name: 'Claude Code', icon: 'icons/claude.svg', tint: false };
  const other = { key: 'program', name: 'lumo', icon: 'icons/program.svg', tint: true };
  const view = { samples: new Map([['', { t1: { model: 'lumo-thinking' }, t2: { model: 'lumo/local' }, t3: { model: 'lumos-1' },
    t4: {}, t5: { model: 'gpt-6.2-astra' } }]]) };
  const look = (address, extra = {}) => modelIcon(view, { address, pane: 'p', program: claudeCode, ...extra }).program;
  const cat = { icon: 'mods/agents-with-usage/lumo.svg', tint: true };
  assert.deepEqual(look('t1'), { ...claudeCode, ...cat });
  assert.deepEqual(look('t2'), { ...claudeCode, ...cat });
  assert.equal(look('t3').icon, 'icons/claude.svg', 'only lumo itself, not names that start like it');
  assert.equal(look('t4', { app: 'lumo' }).icon, cat.icon, 'Lumo Code without a reported model');
  assert.equal(look('t4', { app: null, program: other }).icon, 'icons/program.svg', 'a program name alone is not enough');
  assert.equal(look('t5', { app: 'lumo' }).icon, 'mods/agents-with-usage/openai.svg', 'the reported model wins');
});

test('without a five-hour window the first gauge shows a model’s own weekly limit', () => {
  const now = Date.now() / 1000;
  const fable = { name: 'Fable', used: 45, reset: now + 3600, at: now };
  const w = { used: 28, reset: now + 3600, at: now, scoped: [fable] };
  const el = row({ w, ctx: 10, model: 'claude-fable-5-2' });
  const tips = all(el, 'tips');
  assert.equal(tips.length, 5, 'still five gauges');
  assert.equal(tips[0], 'Fable weekly limit used: 45%');
  assert.equal(tips[1], 'Weekly quota used: 28% · Fable: 55% left');
  assert.deepEqual(all(el, 'widths'), ['45.0000%', '28.0000%', '10.0000%']);
  assert.deepEqual(all(el, 'colors').filter((c) => c !== '#input'), ['#ansi3', '#muted', '#muted'], 'yellow above 40%, like any quota');
  assert.equal(hatches(el), 2, 'only cache reuse and its TTL are unreported');
  assert.equal(all(el, 'kids').filter((k) => k === '*').length, 0);

  // A five-hour window that is reported keeps its gauge; one that has run out makes way.
  const five = { used: 12, reset: now + 600, at: now };
  assert.deepEqual(all(row({ h: five, w }), 'tips').slice(0, 2), ['5-hour quota used: 12%', 'Weekly quota used: 28% · Fable: 55% left']);
  assert.equal(all(row({ h: { ...five, reset: now - 1 }, w }), 'tips')[0], 'Fable weekly limit used: 45%');
  assert.equal(all(row({ h: { ...five, used: 0 }, w }), 'tips')[0], '5-hour quota used: 0%', 'an unused window is still a window');
});

test('the model limit shown is the session’s own model’s, else the first reported', () => {
  const now = Date.now() / 1000;
  const scoped = [{ name: 'Opus', used: 90.5, at: now }, { name: 'Fable 5', used: 45, at: now }];
  const first = (sample) => all(row({ w: { used: 28, at: now, scoped }, ...sample }), 'tips')[0];
  assert.equal(first({ model: 'claude-fable-5-2' }), 'Fable 5 weekly limit used: 45%');
  assert.equal(first({ model: 'claude-opus-5-5' }), 'Opus weekly limit used: 90.5%');
  assert.equal(first({ model: 'claude-haiku-5-5' }), 'Opus weekly limit used: 90.5%');
  assert.equal(first({}), 'Opus weekly limit used: 90.5%');
  assert.equal(first({ model: 42 }), 'Opus weekly limit used: 90.5%');
  assert.ok(all(row({ w: { used: 28, at: now, scoped }, model: 'claude-opus-5-5' }), 'colors').includes('#ansi1'), 'red above 80%');
});

test('a model limit is stale by its own time, and unusable ones leave the gauge hatched', () => {
  const now = Date.now() / 1000;
  const old = row({ w: { used: 28, at: now, scoped: [{ name: 'Fable', used: 45, at: now - 901 }] } });
  assert.equal(all(old, 'tips')[0], 'Fable weekly limit used: 45% · stale observation');
  assert.equal(all(old, 'kids').filter((k) => k === '*').length, 1, 'the weekly window itself is fresh');
  // A reading without a time of its own, as the CLIProxyAPI mapping gives it, is as old as its weekly window.
  const undated = [{ name: 'Fable', used: 45 }];
  assert.equal(all(row({ w: { used: 28, at: now, scoped: undated } }), 'tips')[0], 'Fable weekly limit used: 45%');
  assert.equal(all(row({ w: { used: 28, at: now - 901, scoped: undated } }), 'tips')[0], 'Fable weekly limit used: 45% · stale observation');
  assert.equal(all(row({ w: { used: 28, scoped: undated } }), 'tips')[0], 'Fable weekly limit used: 45% · stale observation');
  for (const scoped of [[{ name: 'Fable', used: 45, reset: now - 1 }], [{ name: ' ', used: 5 }], [{ name: 'Fable', used: 101 }],
    [{ name: 'Fable', used: '45' }], [{ used: 5 }], [null, 5, 'x'], [], 'Fable', null, undefined]) {
    const el = row({ w: { used: 28, at: now, scoped } });
    assert.equal(all(el, 'tips')[0], '5-hour quota used: not reported', JSON.stringify(scoped));
    assert.equal(hatches(el), 4, JSON.stringify(scoped));  // 5h, context, reuse, TTL
  }
  assert.equal(all(row({ cost: 2.45, ctx: 5 }), 'tips')[0], 'Session estimate at list price', 'an API estimate has no quota gauges');
});

test('a row without a quota shows the session cost in place of the two quota gauges', () => {
  const cache = { read: 90, total: 100, ttl: 300, left: 150 };
  const texts = (el) => all(el, 'kids').filter((k) => typeof k === 'string');
  const paid = row({ ctx: 12, cost: 12.214, cache });
  assert.deepEqual(texts(paid), ['$12.21']);
  assert.deepEqual(all(paid, 'tips').map((t) => t.split(':')[0].split(' · ')[0]),
    ['Session estimate at list price', 'Context window used', 'Latest request cache reuse', 'Prompt cache expires in 2 min 30 s']);
  assert.equal(hatches(paid), 0);
  assert.deepEqual(texts(row({ cost: 0 })), ['$0.00']);
  const waiting = row({ ctx: 5, cost: null });
  assert.deepEqual(texts(waiting), ['USD —']);
  assert.equal(all(waiting, 'tips').length, 4);
  // A quota keeps its two gauges and the row shows no amount, whatever the session has cost.
  const subscription = row({ ctx: 30, cost: 3.75, model: 'claude-fable-5-2', cache,
    w: { used: 32, at: Date.now() / 1000, scoped: [{ name: 'Fable', used: 53 }] } });
  assert.deepEqual(texts(subscription), []);
  const tips = all(subscription, 'tips');
  assert.deepEqual([tips.length, tips[0], tips[1]], [5, 'Fable weekly limit used: 53%', 'Weekly quota used: 32% · Fable: 47% left']);
  // Codex and unmatched rows report no cost: five gauges as before.
  assert.equal(all(row({ ctx: 9, h: null, w: null }), 'tips').length, 5);
  assert.deepEqual(texts(row({})), []);
});

test('a row reads no layout: the render reads the sidebar width once for all of them', () => {
  const reads = sidebar.reads;
  for (const tight of [false, true]) row({ ctx: 10, cache: { read: 1, total: 2 } }, false, tight);
  row({}, true, true);
  assert.equal(sidebar.reads, reads, 'every layout() read copies the whole layout into the script');
  assert.deepEqual([all(row({}), 'pads')[0], all(row({}, false, true), 'pads')[0]], [30, 6], 'indented under the title unless narrow');
  const tight = (px) => { sidebar.px = px; return sidebarTight(); };
  try {
    assert.deepEqual([tight(268), tight(210), tight(209), tight(44), tight(null)], [false, false, true, true, false]);
  } finally {
    sidebar.px = 268;
  }
  assert.equal(sidebar.reads, reads + 5);
});

const now = () => Date.now() / 1000;
// The TTL gauge counts down from when a reading arrived: hold the clock still where a line view and
// a row drawing the same reading are compared.
function frozen(body) {
  const real = Date.now, t0 = real();
  Date.now = () => t0;
  try { return body(); } finally { Date.now = real; }
}
const samples = () => ({
  t1: { h: { used: 12, at: now() }, w: { used: 28, at: now(), scoped: [{ name: 'Fable', used: 45 }] }, ctx: 30,
    cache: { read: 90, total: 100, written: 5, ttl: 300, left: 150 }, model: 'claude-fable-5-2' },
  t2: { ctx: 12, cost: 3.5 },
  t3: { w: { used: 99, at: now() - 1000 } },
});
const agentsOf = (...ids) => ids.map((id) => ({ address: id, pane: `pane-${id}` }));

test('each line is a view of its own: the list only places it, and builds no gauges', () => {
  const view = { samples: new Map([['', samples()]]), failed: new Set() };
  const { cx, log } = nested();
  syncLines(view, agentsOf('t1', 't2', 't3'), cx);
  assert.equal(log.made.length, 3);
  const placed = new Set();
  const before = made;
  const r = usageRow(view, { address: 't1', pane: 'p0' }, theme, false, placed);
  assert.equal(made - before, 1, 'one wrapper to indent it; the gauges are the line view\'s');
  assert.deepEqual(r.kids, [view.lines.get('t1').view]);
  assert.deepEqual(r.pads, [30]);
  assert.deepEqual(usageRow(view, { address: 't2', pane: 'p1' }, theme, true, placed).pads, [6], 'narrow sidebar');
  // Herdr refuses a view placed twice in one render: a second row with the same agent draws its own.
  const again = usageRow(view, { address: 't1', pane: 'p0' }, theme, false, placed);
  assert.ok(all(again, 'tips').length === 5 && !again.kids.includes(view.lines.get('t1').view));
});

test('a line view draws what the row drew, without the row\'s indent', () => frozen(() => {
  const view = { samples: new Map([['', samples()]]), failed: new Set(['gone']) };
  const { cx, log } = nested();
  syncLines(view, agentsOf('t1', 't2', 't3', 'gone/t1'), cx);
  for (const [i, address] of ['t1', 't2', 't3', 'gone/t1'].entries()) {
    const own = log.made[i].view.render();
    const drawn = usageRow({ ...view, lines: undefined }, { address, pane: `pane-${address}` }, theme, false, new Set());
    for (const key of ['tips', 'widths', 'colors']) assert.deepEqual(all(own, key), all(drawn, key), `${address} ${key}`);
    assert.equal(hatches(own), hatches(drawn), address);
    assert.deepEqual(all(own, 'kids').filter((k) => typeof k === 'string'), all(drawn, 'kids').filter((k) => typeof k === 'string'));
    assert.deepEqual(all(own, 'pads'), [], 'the list indents it');
  }
  assert.ok(all(log.made[3].view.render(), 'kids').includes('Collector unavailable'));
}));

test('a reading updates only the lines whose text or gauges changed, and drops gone agents', () => frozen(() => {
  const data = samples();
  const view = { samples: new Map([['', data]]), failed: new Set() };
  const { cx, log } = nested();
  const reads = sidebar.reads;
  syncLines(view, agentsOf('t1', 't2', 't3'), cx);
  assert.equal(sidebar.reads, reads + 1, 'the sidebar width once per reading, not per line');
  syncLines(view, agentsOf('t1', 't2', 't3'), cx);
  assert.deepEqual(log.updated, [], 'nothing changed: no line is drawn again');
  view.samples.set('', { ...data, t2: { ctx: 13, cost: 3.5 } });
  syncLines(view, agentsOf('t1', 't2', 't3'), cx);
  assert.deepEqual(log.updated, ['t2']);
  assert.ok(all(log.made[1].view.render(), 'tips').includes('Context window used: 13%'));
  syncLines(view, agentsOf('t1', 't3'), cx);
  assert.deepEqual(log.released, [log.made[1]]);
  assert.deepEqual([...view.lines.keys()], ['t1', 't3']);
  syncLines(view, agentsOf('t1', 't3', 't9'), cx);
  assert.equal(log.made.length, 4, 'a new agent gets a view at the next reading');
  sidebar.px = 200;
  try {
    syncLines(view, agentsOf('t1', 't3', 't9'), cx);
  } finally {
    sidebar.px = 268;
  }
  assert.deepEqual(log.updated.slice(1), ['t1', 't3', 't9'], 'a narrower sidebar draws them closer together');
}));

test('without nested views, or after a failure, the rows draw their lines as before', () => {
  const view = { samples: new Map([['', samples()]]), failed: new Set() };
  syncLines(view, agentsOf('t1'), {});  // Herdr App before 0.1.19: no cx.new
  assert.equal(view.lines, undefined);
  assert.equal(all(usageRow(view, { address: 't1', pane: 'p0' }, theme, false, new Set()), 'tips').length, 5);
  const { cx, log } = nested();
  syncLines(view, agentsOf('t1'), cx);
  const error = console.error;
  console.error = () => {};
  try {
    syncLines(view, agentsOf('t1', 't2'), { new() { throw new Error('refused'); } });
  } finally {
    console.error = error;
  }
  assert.equal(view.lines, null);
  assert.deepEqual(log.released, [log.made[0]], 'the views made so far are given back');
  syncLines(view, agentsOf('t1', 't2'), cx);
  assert.equal(log.made.length, 1, 'and none is made again');
  assert.equal(all(usageRow(view, { address: 't1', pane: 'p0' }, theme, false, new Set()), 'tips').length, 5);
});
