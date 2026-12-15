// The tabs' icons, end to end under Node with stand-ins for Herdr and GPUI: the usage source
// publishes them after a poll, and Herdr's own tab bar (tests/fixtures/tabs-0.1.20, as 0.1.16 to
// 0.1.20 ship it) with the line the installer changes draws them. Element methods are accepted by
// name, so this catches JavaScript errors, not GPUI ones.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import * as metrics from '../mods/status-indicator/metrics.js';

const root = fileURLToPath(new URL('..', import.meta.url));
const [line, hook] = JSON.parse(execFileSync('python3', ['-I', '-c',
  'import json, runpy, sys; sys.stdout.write(json.dumps(runpy.run_path("integrate_sidebar.py")["TAB_HOOK"]))'],
  { cwd: root, encoding: 'utf8' }));

// A module as a function of what it imports: the import lines go, the rest runs as it is.
function load(file, names, values, edit = (s) => s) {
  const source = edit(readFileSync(new URL(file, import.meta.url), 'utf8'))
    .replace(/^import .*\n/gm, '').replace('export default class', 'class');
  const name = source.match(/^class (\w+)/m)[1];
  return new Function(...names, `${source}\nreturn ${name};`)(...values);
}

function element(drawn = null) {
  const el = { ids: [], kids: [], drawn };
  const proxy = new Proxy(el, {
    get(target, name) {
      if (name in target) return target[name];
      return (...args) => {
        if (name === 'when') return args[0] ? args[1](proxy) : proxy;
        if (name === 'id') target.ids.push(args[0]);
        if (name === 'child') target.kids.push(args[0]);
        if (name === 'children') target.kids.push(...args[0]);
        return proxy;
      };
    },
  });
  return proxy;
}
const find = (el, id) => (el?.ids?.includes(id) ? el : (el?.kids ?? []).map((k) => find(k, id)).find(Boolean));

const program = {
  opencode: { key: 'opencode', name: 'OpenCode', icon: 'icons/opencode.svg', tint: true, agent: true },
  claude: { key: 'claude', name: 'Claude Code', icon: 'icons/claude.svg', tint: false, agent: true },
  shell: { key: 'shell', name: 'bash', icon: 'icons/shell.svg', tint: true, agent: false },
  codex: { key: 'codex', name: 'Codex', icon: 'icons/codex.svg', tint: false, agent: true },
};

function tabBar(paneList, store) {
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  const Tabs = load('fixtures/tabs-0.1.20/main.js',
    ['View', 'div', 'svg', 'image', 'h_flex', 'ScrollHandle', 'spaces', 'panes', 'run', 'openOverlay', 'theme', 'window', 'shared', 'layout', 'settings'],
    [class {}, () => element(), (path) => element({ svg: path }), (path) => element({ image: path }), () => element(),
      { new: () => ({ scroll_to_item() {} }) },
      () => [{ id: 's1', active: true, tabs: paneList.map((p, i) => ({ id: p.tab, name: '', named: false, active: i === 0, status: 'idle' })) }],
      () => paneList, () => null, () => null, () => new Proxy({}, { get: (_t, k) => `#${String(k)}` }),
      () => ({ platform: 'linux' }), (key) => store[key] ?? null, () => ({ id: 'root', children: [] }), () => ({ zoom: 1 })],
    (s) => s.replace(line, hook));
  const bar = new Tabs();
  bar.init();
  const drawn = bar.render();
  // The first child of a tab is its icon, when it has one.
  return Object.fromEntries(paneList.map((p) => [p.tab, find(drawn, `tab-${p.tab}`)?.kids.find((k) => k.drawn)?.drawn ?? null]));
}

test('the hook replaces exactly the line that picks the tab\'s program', () => {
  const stock = readFileSync(new URL('fixtures/tabs-0.1.20/main.js', import.meta.url), 'utf8');
  assert.equal(stock.split(line).length, 2);
  assert.equal(stock.includes('shared, layout'), true, 'the tab bar imports shared() already');
});

test('a tab draws the icon its agent row shows', () => {
  const agents = [
    { address: 'devbox/t12', app: 'opencode', program: program.opencode },   // OpenCode on Lumo
    { address: 't1', app: 'claude-code', program: program.claude },          // Claude Code on Claude
    { address: 't2', app: 'claude-code', program: program.claude },          // Claude Code on GPT
    { address: 'devbox/t13', app: 'opencode', program: program.opencode },   // OpenCode, model unknown
    { address: 't4', app: 'codex', program: program.codex },                 // Codex on Claude: a picture
  ];
  const samples = new Map([['devbox', { t12: { model: 'lumo/openai/auto' }, t13: { model: 'mystery-1' } }],
    ['', { t1: { model: 'claude-fable-5-2' }, t2: { model: 'gpt-6.2-astra' }, t3: { model: 'lumo-thinking' }, t4: { model: 'claude-opus-5-5' } }]]);
  // Herdr keeps shared values as JSON.
  const icons = JSON.parse(JSON.stringify(metrics.tabIcons(agents, samples)));
  assert.deepEqual(Object.keys(icons).sort(), ['devbox/t12', 't2', 't4'], 'only where the model\'s maker differs from the program');
  const panes = [
    { pane: 'p1', tab: 'c1', terminal: 'devbox/t12', title: 'Lumo', program: program.opencode, status: 'idle' },
    { pane: 'p2', tab: 'c2', terminal: 't1', title: 'Fable', program: program.claude, status: 'idle' },
    { pane: 'p3', tab: 'c3', terminal: 't2', title: 'Astra', program: program.claude, status: 'idle' },
    { pane: 'p4', tab: 'c4', terminal: 'devbox/t13', title: 'Other', program: program.opencode, status: 'idle' },
    // An entry for a terminal whose agent has ended: its shell keeps the shell's icon.
    { pane: 'p5', tab: 'c5', terminal: 't3', title: 'bash', program: program.shell, status: null },
    { pane: 'p6', tab: 'c6', terminal: 't4', title: 'Opus', program: program.codex, status: 'idle' },
  ];
  const tabs = tabBar(panes, { [metrics.TAB_ICONS]: { ...icons, t3: { icon: 'mods/agents-with-usage/lumo.svg', tint: true } } });
  assert.deepEqual(tabs, {
    c1: { svg: 'mods/agents-with-usage/lumo.svg' },
    c2: { image: 'icons/claude.svg' },
    c3: { svg: 'mods/agents-with-usage/openai.svg' },
    c4: { svg: 'icons/opencode.svg' },
    c5: { svg: 'icons/shell.svg' },
    c6: { image: 'icons/claude.svg' },
  });
});

test('without the usage rows, or with a value it can\'t use, a tab keeps its program\'s icon', () => {
  const panes = [{ pane: 'p1', tab: 'c1', terminal: 't1', title: 'x', program: program.opencode, status: 'idle' },
    { pane: 'p2', tab: 'c2', terminal: null, mod: 'files', title: 'Files', program: program.claude, status: null }];
  for (const value of [undefined, null, 'lumo', [], { t1: null }, { t1: { icon: 5 } }, { t1: 'mods/agents-with-usage/lumo.svg' }])
    assert.deepEqual(tabBar(panes, { [metrics.TAB_ICONS]: value }), { c1: { svg: 'icons/opencode.svg' }, c2: { image: 'icons/claude.svg' } },
      JSON.stringify(value));
});

test('the usage source publishes the icons after each poll', async () => {
  const published = [];
  const list = [{ address: 'devbox/t12', app: 'opencode', program: program.opencode },
    { address: 't1', app: 'claude-code', program: program.claude }];
  const answers = { devbox: JSON.stringify({ t12: { model: 'lumo-thinking' } }), '': JSON.stringify({ t1: { model: 'claude-fable-5-2' } }) };
  let fail = false;
  const Usage = load('../mods/status-indicator/main.js',
    ['View', 'div', 'image', 'svg', 'v_flex', 'h_flex', 'agents', 'terminals', 'checking', 'exec', 'run', 'setShared', 'theme', ...Object.keys(metrics)],
    [class {}, element, element, element, element, element, () => list, () => [], () => false,
      async (_cmd, _args, { on }) => (fail ? { code: 1, stdout: '' } : { code: 0, stdout: answers[on ?? ''] }), () => null,
      (key, value) => published.push([key, JSON.parse(JSON.stringify(value))]), () => ({}), ...Object.values(metrics)]);
  const jobs = [];
  const cx = { spawn: (job) => jobs.push(job(cx)), notify() {}, timer: { every() {} } };
  const view = new Usage();
  const synced = [];
  view.samplesChanged = (agents, ctx) => synced.push([agents, ctx, new Map(view.samples)]);  // the Agents rows' lines
  view.init(null, cx);
  await Promise.all(jobs.splice(0));
  const cat = { 'devbox/t12': { icon: 'mods/agents-with-usage/lumo.svg', tint: true } };
  assert.deepEqual(published.at(-1), [metrics.TAB_ICONS, cat]);
  assert.equal(published.length, 2, 'once per machine polled');
  assert.equal(synced.length, 2, 'the lines follow each reading');
  assert.ok(synced.every(([agents, ctx]) => agents === list && ctx === cx));
  assert.equal(synced.at(-1)[2].size, 2, 'after the reading is stored');
  // A machine whose helper fails loses its icons, as its rows do.
  fail = true;
  view.refresh(cx);
  await Promise.all(jobs.splice(0));
  assert.deepEqual(published.at(-1), [metrics.TAB_ICONS, {}]);
});
