#!/usr/bin/env python3
"""Add usage to the existing Agents list in a personal Herdr layout (on the UI computer)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

EXTENDED = 'agents-with-usage'
STANDALONE = 'status-indicator'
BUILTIN = {'main', 'terminals', 'win98'}

# Use the installed Agents mod for the list and the installed usage mod for its host polling.
# Keep the stock row itself (including hover targets, pin, status, fold and focus controls).
# Recognize exactly the text-only renderer previously generated on this UI computer.
LEGACY_DETAIL = '''function usageLine(view, a, t) {
  const i = a.address.lastIndexOf('/');
  const host = i < 0 ? '' : a.address.slice(0, i);
  const sample = view.samples.get(host)?.[a.address.slice(i + 1)] ?? {};
  const line = h_flex().id(`agent-usage-${a.address}`).h(18).pl(30).gap(7).items_center().text_size(11)
    .cursor_pointer().on_click(() => run('pane.focus', {pane: a.pane}))
    .tooltip('5-hour and weekly quota used · context used · * stale quota');
  if (view.failed.has(host)) return line.child(div().text_color(t.dim).child('Collector unavailable'));
  return line.children(fields(sample).map(f => h_flex().items_center()
    .child(div().text_color(t[f.tone]).child((f.name ? f.name + ' ' : '') + f.text))
    .when(!!f.stale, el => el.child(div().text_color(t.ansi1).child('*')))));
}
'''


# A model's own share of the weekly allowance appears only in the weekly gauge's hint, as what
# is left of it. An expired share is left out, like an expired window.
SCOPED = '''function scopedLeft(w, now = Date.now() / 1000) {
  return (Array.isArray(w?.scoped) ? w.scoped : [])
    .filter(x => typeof x?.name === 'string' && x.name && Number.isFinite(x.used) && x.used >= 0 && x.used <= 100
      && !(x.reset != null && x.reset <= now))
    .map(x => ` · ${x.name}: ${Number((100 - x.used).toFixed(2))}% left`).join('');
}
'''

# A plan without a five-hour window leaves the first gauge to a model's own weekly limit: the
# session's model's, else the first one the account reports. That reading can be newer than the
# weekly window's, so it is stale by its own time when it has one.
MODEL_LIMIT = '''function modelLimit(s, now = Date.now() / 1000) {
  const limits = (Array.isArray(s?.w?.scoped) ? s.w.scoped : [])
    .filter(x => typeof x?.name === 'string' && x.name.trim() && Number.isFinite(x.used) && x.used >= 0 && x.used <= 100
      && !(x.reset != null && x.reset <= now));
  const model = typeof s?.model === 'string' ? s.model.toLowerCase() : '';
  const x = limits.find(x => model.includes(x.name.trim().toLowerCase().split(' ')[0])) ?? limits[0];
  if (!x) return null;
  const at = Number.isFinite(x.at) ? x.at : s.w.at;
  return { name: x.name.trim(), used: x.used, tone: x.used > 80 ? 'ansi1' : x.used > 40 ? 'ansi3' : 'muted',
    stale: !Number.isFinite(at) || now - at > 900 };
}
'''

# The last gauge counts down the prompt cache's lifetime. The agent host reports the seconds
# left when it was asked; this computer counts down from when that reading arrived, so the two
# clocks need not agree. Full right after a request, empty once expired, hatched when the provider
# reports no lifetime (Codex, other providers behind a proxy).
CACHE_LIFE = '''function cacheLife(c, elapsed = 0) {
  const num = x => typeof x === 'number' && Number.isFinite(x);
  const span = x => {
    const n = Math.max(0, Math.round(x)), h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), s = n % 60;
    return h ? (m ? `${h} h ${m} min` : `${h} h`) : m >= 10 ? `${m} min` : m ? `${m} min ${s} s` : `${s} s`;
  };
  const since = Math.max(0, num(elapsed) ? elapsed : 0);
  const ttl = c?.ttl === 300 || c?.ttl === 3600 ? c.ttl : null;
  if (ttl && num(c.left) && Math.abs(c.left) < 1e7) {
    const left = c.left - since, name = ttl === 300 ? '5-minute' : '1-hour';
    if (left <= 0)
      return { value: 0, warn: false, tip: `Prompt cache expired ${span(-left)} ago · ${name} TTL; the next request writes it again` };
    return { value: Math.min(100, 100 * left / ttl), warn: left <= ttl / 5,
      tip: `Prompt cache expires in ${span(left)} · ${name} TTL, restarted by every request` };
  }
  const idle = num(c?.idle) && c.idle >= 0 && c.idle < 1e7 ? ` · last request ${span(c.idle + since)} ago` : '';
  return { value: null, warn: false, tip: `Prompt cache TTL: not reported${idle}` };
}
'''

# The model's maker picks the row's icon, not the program that runs the model (modelLook in
# metrics.js, which also gives the tab bar its icons).
MODEL_ICON = '''function modelIcon(view, a) {
  const i = a.address.lastIndexOf('/');
  const model = view.samples?.get(i < 0 ? '' : a.address.slice(0, i))?.[a.address.slice(i + 1)]?.model;
  const look = modelLook(model, a.app ?? a.program?.key);
  return look ? { ...a, program: { ...a.program, ...look } } : a;
}
'''

DETAIL = '''import { Background, PathBuilder } from 'gpui-kit';
import { modelLook } from './metrics.js';

const gaugeFace = PathBuilder.fill().add_polygon([[0, 0], ['100%', 0], ['100%', '100%'], [0, '100%']], true).build();
// When each cache reading arrived here: every poll brings new objects.
const cacheSeen = new WeakMap();
''' + SCOPED + MODEL_LIMIT + CACHE_LIFE + MODEL_ICON + '''// Read once per render, not per row: every read of the layout copies all of it into the script,
// and Herdr stops a render that takes 50 ms.
const sidebarTight = () => (find(layout(), 'sidebar')?.size?.px ?? 268) < 210;
// What an agent's usage line shows: texts, values and the theme's color names, no elements.
// Worked out when readings arrive (syncLines), not in each render of the list.
function lineSpec(view, a, tight, now = Date.now() / 1000) {
  const i = a.address.lastIndexOf('/');
  const host = i < 0 ? '' : a.address.slice(0, i);
  const spec = { address: a.address, pane: a.pane, tight, failed: view.failed.has(host), items: [] };
  if (spec.failed) return spec;
  const s = view.samples.get(host)?.[a.address.slice(i + 1)] ?? {};
  const known = x => Number.isFinite(x) && x >= 0 && x <= 100;
  const labels = { '5h': '5-hour quota used', wk: 'Weekly quota used', ctx: 'Context window used' };
  for (const f of fields(s, now)) {
    if (!f.name) { // Explicit API list-price estimate has no percentage denominator.
      spec.items.push({ text: f.text });
      continue;
    }
    // No five-hour window to show: its gauge goes to a model's own weekly limit, when one is reported.
    const limit = f.name === '5h' && f.text === '—' ? modelLimit(s, now) : null;
    if (limit) {
      spec.items.push({ key: '5h', tip: `${limit.name} weekly limit used: ${Number(limit.used.toFixed(2))}%` +
        `${limit.stale ? ' · stale observation' : ''}`, value: limit.used, tone: limit.tone, stale: limit.stale });
      continue;
    }
    const value = f.text === '—' ? null : ({'5h':s.h?.used, wk:s.w?.used, ctx:s.ctx})[f.name];
    const tip = `${labels[f.name]}: ${known(value) ? `${Number(value.toFixed(2))}%` : 'not reported'}` +
      `${f.name === 'wk' && known(value) ? scopedLeft(s.w, now) : ''}${f.stale ? ' · stale observation' : ''}`;
    spec.items.push({ key: f.name, tip, value: known(value) ? value : null, tone: f.tone, stale: !!f.stale });
  }
  const c = s.cache !== null && typeof s.cache === 'object' ? s.cache : null;
  // Reuse: the share of the latest request's input read from the cache. A high hit rate is
  // useful, not a capacity warning: the theme accent at every level.
  const valid = Number.isSafeInteger(c?.read) && Number.isSafeInteger(c?.total) && c.total > 0 && c.read >= 0 && c.read <= c.total;
  const reuse = valid ? 100 * c.read / c.total : null;
  const counts = valid ? ` · ${c.read} of ${c.total} input tokens from cache` +
    (Number.isSafeInteger(c.written) && c.written >= 0 ? ` · ${c.written} written to cache` : '') : '';
  spec.items.push({ key: 'cache', tip: `Latest request cache reuse: ${valid ? `${Number(reuse.toFixed(2))}%` : 'not reported'}${counts}`,
    value: reuse, tone: 'accent', stale: false });
  // TTL: the accent while there is time; yellow in the last fifth, when the next request may soon
  // pay to write the whole conversation again.
  if (c && !cacheSeen.has(c)) cacheSeen.set(c, now);
  const life = cacheLife(c, c ? now - cacheSeen.get(c) : 0);
  spec.items.push({ key: 'ttl', tip: life.tip, value: life.value, tone: life.warn ? 'ansi3' : 'accent', stale: false });
  return spec;
}
// The line's elements: drawn by the line's own view, or by its row (padded) until it has one.
function usageLine(spec, t, padded = true) {
  const tight = spec.tight;
  const line = h_flex().id(`agent-usage-${spec.address}`).h(18).gap(tight ? 4 : 7).items_center()
    .when(padded, el => el.pl(tight ? 6 : 30).pr(tight ? 4 : 8)).when(!padded, el => el.w_full())
    .cursor_pointer().on_click(() => run('pane.focus', {pane: spec.pane}));
  if (spec.failed) return line.child(div().text_size(11).text_color(t.dim).child('Collector unavailable'));
  for (const m of spec.items) {
    if (m.key == null) {
      line.child(div().text_size(11).text_color(t.muted).tooltip('Session estimate at list price').child(m.text));
      continue;
    }
    const known = Number.isFinite(m.value) && m.value >= 0 && m.value <= 100;
    line.child(h_flex().id(`usage-${m.key}-${spec.address}`).flex_1().min_w(0).h(18).items_center().gap(1)
      .tooltip(m.tip).accessibility_label(m.tip)
      .child(div().flex_1().min_w(0).h(4).rounded(2).overflow_hidden().bg(t.input)
        .when(!known, el => el.child(globalThis.window.paint_path(gaugeFace, Background.pattern_slash(t.dim, 1, 4)).w_full().h(4)))
        .when(known && m.value > 0, el => el.child(div().h(4).w(`${m.value.toFixed(4)}%`).rounded(2).bg(t[m.tone]))))
      .child(div().w(7).flex_none().text_size(10).text_color(t.ansi1).when(!!m.stale, el => el.child('*'))));
  }
  return line;
}
// An agent's usage line as a view of its own (Herdr App 0.1.19 and later). Herdr runs its render
// only when its readings change, within a 50 ms budget of its own; a render of the list, which
// follows every hover and status change, only places it.
class UsageLine extends View {
  init(spec) { this.spec = spec; }
  update(spec) { this.spec = spec; }
  render() { return usageLine(this.spec, theme(), false); }
}
// Makes, updates and drops the line views: at the start and after each reading (usage-source.js
// calls it). A view is updated only when what it shows changed. Without nested views (Herdr App
// before 0.1.19), or after a failure here, the rows draw their lines themselves, as they do for an
// agent that appeared since the last reading.
function syncLines(view, list, cx) {
  if (typeof cx?.new !== 'function' || view.lines === null) return;
  try {
    if (!view.lines) view.lines = new Map();
    const lines = view.lines, live = new Set();
    const tight = sidebarTight(), now = Date.now() / 1000;
    for (const a of list) {
      if (live.has(a.address)) continue;
      live.add(a.address);
      const spec = lineSpec(view, a, tight, now), key = JSON.stringify(spec);
      const line = lines.get(a.address);
      if (!line) lines.set(a.address, { key, view: cx.new(UsageLine, spec) });
      else if (line.key !== key) { line.key = key; line.view.set_props(spec); }
    }
    for (const [address, line] of lines) {
      if (!live.has(address)) { lines.delete(address); line.view.release(); }
    }
  } catch (e) {
    for (const line of view.lines?.values() ?? []) { try { line.view.release(); } catch {} }
    view.lines = null;
    globalThis.console?.error?.('Agents usage lines:', e);
  }
}
// A row's usage line: its view, indented under the row's title, else drawn here. A view goes into
// one row per render: Herdr refuses a second place, and would fail the whole render.
function usageRow(view, a, t, tight, placed) {
  const line = view.lines?.get(a.address)?.view;
  if (!line || placed.has(line)) return usageLine(lineSpec(view, a, tight), t);
  placed.add(line);
  return v_flex().pl(tight ? 6 : 30).pr(tight ? 4 : 8).child(line);
}
'''


# The usage code each release put into the Agents view, by SHA-256. Upgrades replace only these.
SHIPPED = {
    '277112826a98b864933cc477de32160f41a4dd6f2bb2341e9b8814fb5f179579',  # labeled meters
    '1e79cb928090b2fb1e4bb75a1e5a799589d43a9eb2f802cc15a782d8cd37ad0d',  # dash for unknown
    '265f9122c67af8a070e7db8fe772e402ef051be408875d049b35d7399a267b3f',  # hatched unknown, cache reuse
    '94053aa4dce62c19379effdd3bae369941b32f7d5c0009e98c75192d8ff47477',  # Fable share, cache reuse (2.1.0)
    'bf52d9ca41ba9c07be2e2c511ccd0bd5f4ea58925ab9459c705f4a84f66b8748',  # cache TTL instead of reuse (2.2.0)
    '383ca705245df6b8f2e00769dfccf0b1f852d24469620b8342d2f91abf61976c',  # cache reuse and TTL (2.3.0)
    'fab3a041b646e71eeea776a633e70b90903c57725157e3056f73d7cca3121f3d',  # model icons (2.4.0)
    '3a5bfb20a94ecd8180cb36e1b89c78f92beb6789f8929e0e893486460c326580',  # Lumo icon (2.5.0)
    '797ed052f5951995eb5b7110c1061618f06e7d98eb767b6b3b3a7d84b037a12b',  # model limit gauge (2.6.0 to 2.8.0)
    'bc5df845fa20735d6d38b717a96624fdb0e2cd28b0d3d5aa269b1a848057b6f3',  # OpenAI mark (2.9.0)
    '6ed8d5abffa0e8648fcbf2d3ca894658e5174fa61ff91f850711552200539b7e',  # width read once per render (2.10.0)
    'ae01eda70bc4662d9f9e410eac921e4fcfd597a05343be96a65deaa4a62b2d25',  # model icons from metrics.js (2.11.0)
}
HEADER = 'import UsageView from "./usage-source.js";\nimport { fields } from "./metrics.js";\n'
# Herdr's Agents source as shipped, and what extend_stock makes of it.
CHANGES = [('export default class Agents extends View {', '\nexport default class Agents extends UsageView {'),
           ('    if (props()?.sortMenu) return;', '    if (props()?.sortMenu) return;\n'
            '    this.samplesChanged = (list, cx) => syncLines(this, list, cx);\n'
            '    super.init(_props, cx);\n    syncLines(this, agents(), cx);'),
           ('    const collapsed = narrow();', '    const collapsed = narrow();\n    const tight = sidebarTight(), placed = new Set();'),
           ('      const r = row(a, i, subs);', '      const base = row(modelIcon(this, a), i, subs);\n'
            '      const r = collapsed ? base : v_flex().flex_none().child(base).child(usageRow(this, a, t, tight, placed));')]
# What releases 2.10.0 and 2.11.0 made of it: each row drew its usage line in the list's render.
CHANGES_BEFORE_2_12 = [CHANGES[0], (CHANGES[1][0], CHANGES[1][0] + '\n    super.init(_props, cx);'),
                       (CHANGES[2][0], CHANGES[2][0] + '\n    const tight = sidebarTight();'),
                       (CHANGES[3][0], CHANGES[3][1].replace('usageRow(this, a, t, tight, placed)', 'usageLine(this, a, t, tight)'))]
# What releases 2.4.0 to 2.9.0 made of it: each row read the sidebar's width itself.
CHANGES_BEFORE_2_10 = [CHANGES_BEFORE_2_12[0], CHANGES_BEFORE_2_12[1],
                       (CHANGES_BEFORE_2_12[3][0], CHANGES_BEFORE_2_12[3][1].replace(', tight)', ')'))]
# What releases before 2.4.0 made of it: the program's icon.
CHANGES_BEFORE_2_4 = CHANGES_BEFORE_2_10[:2] + [(CHANGES_BEFORE_2_10[2][0],
                                                 CHANGES_BEFORE_2_10[2][1].replace('row(modelIcon(this, a), i, subs)', 'row(a, i, subs)'))]
DETAIL_STARTS = ("import { Background, PathBuilder } from 'gpui-kit';", 'function usageLine(view, a, t) {')


def extend_stock(source, detail=DETAIL, changes=CHANGES):
    def change(text, old, new):
        if text.count(old) != 1:
            raise ValueError('Unrecognized Agents mod version (expected one ' + repr(old.strip()) + '). Layout unchanged.')
        return text.replace(old, new)

    (cls, subclass), *rest = changes
    source = change(source, cls, detail + subclass)
    for old, new in rest:
        source = change(source, old, new)
    return HEADER + source


def our_view(text):
    """(usage code, Herdr's Agents source) of an Agents view this mod generated, or None.

    The usage code must be one a release shipped, and the view exactly what extend_stock makes of
    that Agents source, which may be an older Herdr's than the one installed now."""
    subclass = CHANGES[0][1]
    if not text.startswith(HEADER) or text.count(subclass) != 1:
        return None
    head, tail = text[len(HEADER):].split(subclass)
    starts = [i for i in (head.find(mark) for mark in DETAIL_STARTS) if i >= 0]
    if not starts:
        return None
    detail = head[min(starts):]
    if detail not in (DETAIL, LEGACY_DETAIL) and hashlib.sha256(detail.encode()).hexdigest() not in SHIPPED:
        return None
    for changes in (CHANGES, CHANGES_BEFORE_2_12, CHANGES_BEFORE_2_10, CHANGES_BEFORE_2_4):
        stock = head[:min(starts)] + changes[0][0] + tail
        for old, new in changes[1:]:
            stock = stock.replace(new, old, 1)
        try:
            if extend_stock(stock, detail, changes) == text:
                return detail, stock
        except ValueError:
            pass
    return None


def integrate_tree(layout):
    """Edit the existing slot, not the sidebar container. Drop only the separate usage block."""
    slots = []
    def walk(node):
        content = node.get('content') or {}
        if node.get('type') == 'block' and content.get('mod') in ('agents', EXTENDED):
            slots.append(content)
        children = node.get('children')
        if children is not None:
            node['children'] = [c for c in children if not (c.get('type') == 'block' and
                                (c.get('content') or {}).get('mod') == STANDALONE)]
            for child in node['children']:
                walk(child)
    walk(layout)
    if len(slots) != 1:
        raise ValueError(f'Expected one existing Agents slot, found {len(slots)}. Layout unchanged.')
    slots[0]['mod'] = EXTENDED
    return layout


def install_mod(app, checker):
    mods = app/'mods'
    stock, usage = mods/'agents', mods/STANDALONE
    stock_js = (stock/'main.js').read_text(encoding='utf-8')
    files = {'main.js': extend_stock(stock_js),
             'metrics.js': (usage/'metrics.js').read_text(encoding='utf-8'), 'usage-source.js': (usage/'main.js').read_text(encoding='utf-8'),
             'mod.json': json.dumps({**json.loads((stock/'mod.json').read_text(encoding='utf-8')), 'place':'none'}) + '\n',
             # Icons Herdr doesn't ship; the view refers to them in its own folder.
             **{k: (Path(__file__).resolve().parent/'assets'/k).read_text(encoding='utf-8') for k in ('lumo.svg', 'openai.svg')}}
    dest = mods/EXTENDED
    previous = None
    if dest.exists():
        if dest.is_symlink() or any((dest/k).is_symlink() for k in files):
            raise ValueError(f'{dest} is or holds a symlink; not overwriting it.')
        current = {k: (dest/k).read_text(encoding='utf-8') for k in files if (dest/k).is_file()}
        if current == files:
            subprocess.run([checker, 'check', str(dest)], check=True)
            return
        previous = current.get('main.js', '')
        ours = our_view(previous)
        if ours is None:
            raise ValueError(f'{dest/"main.js"} is not an Agents view this mod made (edited by hand?). '
                             'Not overwriting it: move the folder aside and run this again to make a new one.')
        # Herdr updates its Agents list (app 0.1.17 did). The rows then move to the current one.
        newer_stock = ours[1] != stock_js
    # Stage on the same filesystem but outside mods/; a failed check never registers a mod.
    with tempfile.TemporaryDirectory(dir=app) as tmp:
        stage = Path(tmp)/EXTENDED
        stage.mkdir()
        for k, v in files.items():
            (stage/k).write_text(v, encoding='utf-8', newline='\n')
        subprocess.run([checker, 'check', str(stage)], check=True)
        if previous is None:
            stage.rename(dest)
        else:
            # Upgrade only our old generated view. Keep the live folder, its watcher and layout slot.
            live = dest/'main.js'
            if live.is_symlink() or live.read_text(encoding='utf-8') != previous:
                raise ValueError('Agents view changed during check; not overwriting it.')
            stamp = time.time_ns()
            backup = app/f'agents-with-usage.before-update-{stamp}.bak'
            shutil.copy2(live, backup)
            # The copies of the usage mod's files and the manifest come from what is installed now.
            # Main last: the app reloads the view on each file, and the last reload sees them all.
            for name in sorted((k for k in files if k != 'main.js' and current.get(k) != files[k])):
                if name in current:
                    shutil.copy2(dest/name, app/f'agents-with-usage.{name}.before-update-{stamp}.bak')
                os.replace(stage/name, dest/name)
            os.replace(stage/'main.js', live)
            print('Updated the usage rows in Agents' + (', on the Agents list of the Herdr App now installed'
                  if newer_stock else '') + f'. Previous view: {backup}')


TABS = 'tabs-with-model-icons'
# herdr-topics' copy of the tab bar, for its Topics button. Since its 0.3.2 it has the same hook.
TOPICS_TABS = 'tabs-with-topics'
# Herdr's tab bar draws each tab's program icon. This line of it (app 0.1.16 to 0.1.20) takes the
# rows' icon instead, from the shared value the usage source publishes (tabIcons in metrics.js).
# Only for an agent: a shell started in the same terminal later keeps its own icon.
TAB_HOOK = ('      const program = lead?.program;',
            "      // An agent's model's maker, as the Agents rows with usage show it (herdr-mod-status-indicator).\n"
            '      const look = lead?.program?.agent ? shared("agent-usage.icons")?.[lead.terminal] : null;\n'
            '      const program = typeof look?.icon === "string" ? { ...lead.program, icon: look.icon, tint: look.tint === true } : lead?.program;')
TAB_HOOK_MARK = 'shared("agent-usage.icons")'
TABS_HEADER = ("// Herdr's tab bar (mods/tabs) with the icons of the Agents usage rows. "
               'Made by herdr-mod-status-indicator; its upgrade rebuilds it.\n')


def tab_bar(app):
    """The files of Herdr's tab bar with the rows' icons, made from the tab bar installed now."""
    stock = app/'mods/tabs'
    try:
        source = (stock/'main.js').read_text(encoding='utf-8')
        manifest = json.loads((stock/'mod.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read Herdr's tab bar: {exc}")
    old, new = TAB_HOOK
    if source.count(old) != 1 or not isinstance(manifest, dict):
        raise ValueError(f"this Herdr App's tab bar has no one {old.strip()!r}")
    return {'main.js': TABS_HEADER + source.replace(old, new),
            'mod.json': json.dumps({**manifest, 'place': 'none'}) + '\n'}


def install_tabs(app, checker):
    """Make or rebuild mods/tabs-with-model-icons: 'made', 'updated' or 'current'."""
    files = tab_bar(app)
    dest = app/'mods'/TABS
    if dest.exists():
        live = dest/'main.js'
        if dest.is_symlink() or any((dest/k).is_symlink() for k in files) or not live.is_file() \
                or not live.read_text(encoding='utf-8').startswith(TABS_HEADER):
            raise ValueError(f'{dest} is not a tab bar this mod made; not overwriting it')
        if {k: (dest/k).read_text(encoding='utf-8') for k in files if (dest/k).is_file()} == files:
            return 'current'
    # Stage outside mods/, as the rows: a failed check never registers a mod.
    with tempfile.TemporaryDirectory(dir=app) as tmp:
        stage = Path(tmp)/TABS
        stage.mkdir()
        for k, v in files.items():
            (stage/k).write_text(v, encoding='utf-8', newline='\n')
        subprocess.run([checker, 'check', str(stage)], check=True)
        if not dest.exists():
            stage.rename(dest)
            return 'made'
        for name in sorted(files, key=lambda k: k == 'main.js'):  # main last, as the rows
            os.replace(stage/name, dest/name)
    return 'updated'


def tab_bars(layout):
    """The contents of the layout's blocks that draw Herdr's tab bar or a copy of it."""
    found = []
    def walk(node):
        content = node.get('content') or {}
        if node.get('type') == 'block' and content.get('mod') in ('tabs', TABS, TOPICS_TABS):
            found.append(content)
        for field in ('children', 'floating'):
            for child in node.get(field) or []:
                walk(child)
    walk(layout)
    return found


def use_tabs(app, layout, checker):
    """Point the layout's tab bar at the copy with the rows' icons. A line for people."""
    bars = tab_bars(layout)
    if not bars:
        return "Tabs: this layout has no Herdr tab bar (mod tabs); they keep the program's icons."
    if any(b['mod'] == TOPICS_TABS for b in bars):
        # Made all the same: herdr-topics returns the tab bar to it when Topics leaves the side
        # panel. A mod no layout shows never starts.
        try:
            install_tabs(app, checker)
        except ValueError:
            pass
        try:
            hooked = TAB_HOOK_MARK in (app/'mods'/TOPICS_TABS/'main.js').read_text(encoding='utf-8')
        except OSError:
            hooked = False
        return ("Tabs: herdr-topics' tab bar shows the rows' icons." if hooked else
                "Tabs: the tab bar is herdr-topics' copy, which shows the program's icons. "
                "Upgrade herdr-topics to 0.3.2 or later for the rows' icons there.")
    try:
        state = install_tabs(app, checker)
    except ValueError as exc:
        return f"Tabs: they keep the program's icons, {exc}."
    for b in bars:
        b['mod'] = TABS
    return f"Tabs: the rows' icons ({TABS}: {state})."


def write_layout(path, before, layout):
    """Replace the layout file, keeping the previous one beside it. The backup's path."""
    if path.read_bytes() != before:
        raise ValueError('Layout changed during the check. Rerun to use the newer version.')
    backup = path.with_suffix(f'.before-agent-usage-{time.time_ns()}.bak')
    with backup.open('xb') as f:
        f.write(before)
    shutil.copymode(path, backup)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', dir=path.parent, delete=False) as f:
        try:
            json.dump(layout, f, ensure_ascii=False, indent=2)
            f.write('\n'); f.close()
            shutil.copymode(path, f.name)
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)
    return backup


def personal_layout(app, layout_name):
    if not layout_name or Path(layout_name).name != layout_name or layout_name in BUILTIN:
        raise ValueError('Use a personal layout. For main: herdr-app do layout.clone \'{"name":"main","as":"usage-layout"}\', then rerun.')
    path = app/'layouts'/(layout_name+'.json')
    if path.is_symlink():
        raise ValueError(f'Not overwriting symlink {path}')
    return path


def upgrade_tabs(app, checker):
    """On upgrade: rebuild the tab bar copy, and give the shown layout's tab bar the rows' icons when
    that layout has the rows. A line for people."""
    try:
        name = json.loads(subprocess.check_output([checker, 'status'], timeout=10, stderr=subprocess.DEVNULL))['layout']
        path = personal_layout(app, name)
        before = path.read_bytes()
        layout = json.loads(before)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        layout = None
    slots = []
    def walk(node):
        if node.get('type') == 'block' and (node.get('content') or {}).get('mod') == EXTENDED:
            slots.append(node)
        for child in node.get('children') or []:
            walk(child)
    if isinstance(layout, dict):
        walk(layout)
    if not slots:
        if (app/'mods'/TABS).exists():
            return f'Tabs: {TABS} {install_tabs(app, checker)}.'
        return ("Tabs: left as they are. For the rows' icons in tabs too, run this again with "
                'Herdr App open on the layout with the usage rows.')
    note = use_tabs(app, layout, checker)
    if layout != json.loads(before):
        note += f'\nUpdated the tab bar in {path}.\nPrevious layout: {write_layout(path, before, layout)}'
    return note


def activate(app, layout_name, checker):
    path = personal_layout(app, layout_name)
    before = path.read_bytes()
    layout = integrate_tree(json.loads(before))
    install_mod(app, checker)
    tabs = use_tabs(app, layout, checker)
    # The first installer requested automatic docking. Retire that hint as well as
    # the existing block so a later rediscovery can't create a second sidebar.
    manifest = app/'mods'/STANDALONE/'mod.json'
    if manifest.is_file() and not manifest.is_symlink() and json.loads(manifest.read_bytes()) == {'place':'left','size':268}:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', dir=manifest.parent, delete=False) as f:
            try:
                f.write('{"place":"none"}\n'); f.close()
                shutil.copymode(manifest, f.name)
                os.replace(f.name, manifest)
            finally:
                Path(f.name).unlink(missing_ok=True)
    print(tabs)
    if layout == json.loads(before):
        print(f'Already integrated in {path}.')
        return
    print(f'Updated the existing Agents slot in {path}.\nPrevious layout: {write_layout(path, before, layout)}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--layout', help='personal layout to edit (default: the running window’s layout)')
    args = p.parse_args()
    checker = shutil.which('herdr-app')
    if not checker:
        raise ValueError('Run this on the UI computer, with herdr-app in PATH.')
    status = {} if args.layout else json.loads(subprocess.check_output([checker, 'status']))
    name = args.layout or status['layout']
    activate(Path(os.getenv('HERDR_APP_HOME') or Path.home()/'.config/herdr-app'), name, checker)
    if STANDALONE in (status.get('overlays') or []):
        subprocess.run([checker, 'do', 'overlay.close', json.dumps({'id':'mod-status-indicator'})], check=True)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))
