import { Background, PathBuilder } from 'gpui-kit';

const gaugeFace = PathBuilder.fill().add_polygon([[0, 0], ['100%', 0], ['100%', '100%'], [0, '100%']], true).build();
// When each cache reading arrived here: every poll brings new objects.
const cacheSeen = new WeakMap();
function scopedLeft(w, now = Date.now() / 1000) {
  return (Array.isArray(w?.scoped) ? w.scoped : [])
    .filter(x => typeof x?.name === 'string' && x.name && Number.isFinite(x.used) && x.used >= 0 && x.used <= 100
      && !(x.reset != null && x.reset <= now))
    .map(x => ` · ${x.name}: ${Number((100 - x.used).toFixed(2))}% left`).join('');
}
function modelLimit(s, now = Date.now() / 1000) {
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
function cacheLife(c, elapsed = 0) {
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
const LUMO = { icon: 'mods/agents-with-usage/lumo.svg', tint: true };
// One color, like Lumo's: Herdr's Codex icon is a picture on a white tile.
const OPENAI = { icon: 'mods/agents-with-usage/openai.svg', tint: true };
const MAKERS = [
  [/^claude-/, { icon: 'icons/claude.svg', tint: false }],
  [/^(gpt-|o[1-9](-|$)|codex-)/, OPENAI],
  [/^gemini-/, { icon: 'icons/gemini.svg', tint: true }],
  [/^grok-/, { icon: 'icons/grok.svg', tint: true }],
  [/^kimi-/, { icon: 'icons/kimi.svg', tint: false }],
  [/^lumo([-/:._@]|$)/, LUMO],
];
function modelIcon(view, a) {
  const i = a.address.lastIndexOf('/');
  const model = view.samples?.get(i < 0 ? '' : a.address.slice(0, i))?.[a.address.slice(i + 1)]?.model;
  const maker = typeof model === 'string' ? MAKERS.find(([pattern]) => pattern.test(model))?.[1] : null;
  const look = maker ?? (/^lumo/i.test(a.app ?? a.program?.key ?? '') ? LUMO : null);
  return look ? { ...a, program: { ...a.program, ...look } } : a;
}
// Read once per render, not per row: every read of the layout copies all of it into the script,
// and Herdr stops a render that takes 50 ms.
const sidebarTight = () => (find(layout(), 'sidebar')?.size?.px ?? 268) < 210;
function usageLine(view, a, t, tight) {
  const i = a.address.lastIndexOf('/');
  const host = i < 0 ? '' : a.address.slice(0, i);
  const s = view.samples.get(host)?.[a.address.slice(i + 1)] ?? {};
  const line = h_flex().id(`agent-usage-${a.address}`).h(18).pl(tight ? 6 : 30).pr(tight ? 4 : 8).gap(tight ? 4 : 7).items_center()
    .cursor_pointer().on_click(() => run('pane.focus', {pane: a.pane}));
  if (view.failed.has(host)) return line.child(div().text_size(11).text_color(t.dim).child('Collector unavailable'));
  function meter(key, tip, value, color, stale) {
    const known = Number.isFinite(value) && value >= 0 && value <= 100;
    return h_flex().id(`usage-${key}-${a.address}`).flex_1().min_w(0).h(18).items_center().gap(1)
      .tooltip(tip).accessibility_label(tip)
      .child(div().flex_1().min_w(0).h(4).rounded(2).overflow_hidden().bg(t.input)
        .when(!known, el => el.child(globalThis.window.paint_path(gaugeFace, Background.pattern_slash(t.dim, 1, 4)).w_full().h(4)))
        .when(known && value > 0, el => el.child(div().h(4).w(`${value.toFixed(4)}%`).rounded(2).bg(color))))
      .child(div().w(7).flex_none().text_size(10).text_color(t.ansi1).when(!!stale, el => el.child('*')));
  }
  const labels = { '5h': '5-hour quota used', wk: 'Weekly quota used', ctx: 'Context window used' };
  for (const f of fields(s)) {
    if (!f.name) { // Explicit API list-price estimate has no percentage denominator.
      line.child(div().text_size(11).text_color(t.muted).tooltip('Session estimate at list price').child(f.text));
      continue;
    }
    // No five-hour window to show: its gauge goes to a model's own weekly limit, when one is reported.
    const limit = f.name === '5h' && f.text === '—' ? modelLimit(s) : null;
    if (limit) {
      line.child(meter('5h', `${limit.name} weekly limit used: ${Number(limit.used.toFixed(2))}%` +
        `${limit.stale ? ' · stale observation' : ''}`, limit.used, t[limit.tone], limit.stale));
      continue;
    }
    const value = f.text === '—' ? null : ({'5h':s.h?.used, wk:s.w?.used, ctx:s.ctx})[f.name];
    const known = Number.isFinite(value) && value >= 0 && value <= 100;
    const tip = `${labels[f.name]}: ${known ? `${Number(value.toFixed(2))}%` : 'not reported'}` +
      `${f.name === 'wk' && known ? scopedLeft(s.w) : ''}${f.stale ? ' · stale observation' : ''}`;
    line.child(meter(f.name, tip, value, t[f.tone], f.stale));
  }
  const c = s.cache !== null && typeof s.cache === 'object' ? s.cache : null;
  // Reuse: the share of the latest request's input read from the cache. A high hit rate is
  // useful, not a capacity warning: the theme accent at every level.
  const valid = Number.isSafeInteger(c?.read) && Number.isSafeInteger(c?.total) && c.total > 0 && c.read >= 0 && c.read <= c.total;
  const reuse = valid ? 100 * c.read / c.total : null;
  const counts = valid ? ` · ${c.read} of ${c.total} input tokens from cache` +
    (Number.isSafeInteger(c.written) && c.written >= 0 ? ` · ${c.written} written to cache` : '') : '';
  line.child(meter('cache', `Latest request cache reuse: ${valid ? `${Number(reuse.toFixed(2))}%` : 'not reported'}${counts}`,
    reuse, t.accent, false));
  // TTL: the accent while there is time; yellow in the last fifth, when the next request may soon
  // pay to write the whole conversation again.
  if (c && !cacheSeen.has(c)) cacheSeen.set(c, Date.now() / 1000);
  const life = cacheLife(c, c ? Date.now() / 1000 - cacheSeen.get(c) : 0);
  return line.child(meter('ttl', life.tip, life.value, life.warn ? t.ansi3 : t.accent, false));
}
