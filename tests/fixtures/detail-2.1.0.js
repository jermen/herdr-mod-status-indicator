import { Background, PathBuilder } from 'gpui-kit';

const gaugeFace = PathBuilder.fill().add_polygon([[0, 0], ['100%', 0], ['100%', '100%'], [0, '100%']], true).build();
function scopedLeft(w, now = Date.now() / 1000) {
  return (Array.isArray(w?.scoped) ? w.scoped : [])
    .filter(x => typeof x?.name === 'string' && x.name && Number.isFinite(x.used) && x.used >= 0 && x.used <= 100
      && !(x.reset != null && x.reset <= now))
    .map(x => ` · ${x.name}: ${Number((100 - x.used).toFixed(2))}% left`).join('');
}
function usageLine(view, a, t) {
  const i = a.address.lastIndexOf('/');
  const host = i < 0 ? '' : a.address.slice(0, i);
  const s = view.samples.get(host)?.[a.address.slice(i + 1)] ?? {};
  const tight = (find(layout(), 'sidebar')?.size?.px ?? 268) < 210;
  const line = h_flex().id(`agent-usage-${a.address}`).h(18).pl(tight ? 6 : 30).pr(tight ? 4 : 8).gap(tight ? 4 : 7).items_center()
    .cursor_pointer().on_click(() => run('pane.focus', {pane: a.pane}));
  if (view.failed.has(host)) return line.child(div().text_size(11).text_color(t.dim).child('Collector unavailable'));
  function meter(key, title, value, color, stale, extra = '') {
    const known = Number.isFinite(value) && value >= 0 && value <= 100;
    const tip = `${title}: ${known ? `${Number(value.toFixed(2))}%` : 'not reported'}${extra}${stale ? ' · stale observation' : ''}`;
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
    const value = f.text === '—' ? null : ({'5h':s.h?.used, wk:s.w?.used, ctx:s.ctx})[f.name];
    line.child(meter(f.name, labels[f.name], value, t[f.tone], f.stale,
      f.name === 'wk' && value != null ? scopedLeft(s.w) : ''));
  }
  const c = s.cache;
  const valid = Number.isSafeInteger(c?.read) && Number.isSafeInteger(c?.total) && c.total > 0 && c.read >= 0 && c.read <= c.total;
  const extra = valid ? ` · ${c.read} of ${c.total} input tokens from cache` +
    (Number.isSafeInteger(c.written) ? ` · ${c.written} written to cache` : '') : '';
  // A high hit rate is useful, not a capacity warning. Keep it on the theme accent.
  return line.child(meter('cache', 'Latest request cache reuse', valid ? 100*c.read/c.total : null, t.accent, false, extra));
}
