import { View, div, image, svg } from 'gpui-kit';
import { v_flex, h_flex } from 'gpui-base';
import { agents, terminals, checking, exec, run, setShared, theme } from 'herdr';
import { fields, showsCost, byHost, workingChildren, tabIcons, TAB_ICONS } from './metrics.js';

export default class StatusIndicator extends View {
  init(_, cx) {
    this.samples = new Map();
    this.failed = new Set();
    this.pending = new Set();
    if (checking()) return;
    this.refresh(cx);
    cx.timer.every(15000, cx => this.refresh(cx));
  }
  refresh(cx) {
    const hosts = byHost(agents());
    for (const host of this.samples.keys()) if (!hosts.has(host)) this.samples.delete(host);
    for (const [host, ids] of hosts) {
      if (this.pending.has(host)) continue;
      this.pending.add(host);
      cx.spawn(async cx => {
        try {
          const r = await exec('herdr-status-usage', ['read', ...ids], {on: host || null, timeout: 12000});
          if (r.code !== 0) throw Error('collector unavailable');
          this.samples.set(host, JSON.parse(r.stdout));
          this.failed.delete(host);
        } catch {
          this.samples.delete(host);
          this.failed.add(host);
        } finally {
          this.pending.delete(host);
          const list = agents();
          // The tab bar copies draw the rows' icons from this. Herdr re-renders only on a change.
          setShared(TAB_ICONS, tabIcons(list, this.samples));
          // The Agents rows with usage (integrate) update their lines' views from here.
          this.samplesChanged?.(list, cx);
          cx.notify();
        }
      });
    }
  }
  row(a, t, kids = 0) {
    const i = a.address.lastIndexOf('/');
    const host = a.address.slice(0, Math.max(0, i)), id = a.address.slice(i + 1);
    const sample = this.samples.get(host)?.[id] ?? {};
    const title = a.pane_name || a.title || a.program?.name || a.address;
    const status = a.status || 'unknown';
    const text = t[status] || t.dim;
    const icon = a.program?.icon;
    const metricRow = h_flex().gap(8).items_center().text_size(11);
    for (const f of fields(sample)) {
      metricRow.child(h_flex().items_center()
        .child(div().text_color(t[f.tone]).child((f.name ? `${f.name} ` : '') + f.text))
        .when(!!f.stale, el => el.child(div().text_color(t.ansi1).child('*'))));
    }
    const source = host || 'local';
    return v_flex().id(`usage-${a.address}`).h(49).flex_none().px(8).justify_center().gap(3).rounded(6)
      .when(a.focused, el => el.bg(t.selected)).cursor_pointer().hover(el => el.bg(t.hover))
      .on_click(() => run('pane.focus', {pane:a.pane}))
      .tooltip(`${title} · ${source}/${id} · ${status}\n` + (this.failed.has(host)
        ? 'Collector unavailable: check herdr-status-usage on this host.'
        : showsCost(sample) ? 'Session cost in USD at API list prices · context used'
        : '5-hour / weekly quota used · context used · * quota older than 15 min or undated'))
      .child(h_flex().gap(6).items_center()
        .when(!!icon, el => el.child(a.program.tint ? svg(icon).size(14).text_color(t.muted) : image(icon).size(14)))
        .child(div().flex_1().min_w(0).truncate().text_color(t.foreground).child(title))
        .child(div().flex_none().text_size(10).text_color(text).child(kids ? `${status} · ${kids} sub` : status)))
      .child(this.failed.has(host) ? div().text_size(11).text_color(t.dim).child(`Collector unavailable · ${source}`) : metricRow);
  }
  render() {
    const t = theme(), list = agents(), kids = workingChildren(terminals());
    return v_flex().size_full().min_h(0).bg(t.chrome).text_size(13)
      .child(div().px(12).py(8).text_size(12).text_color(t.muted).child(`Agent usage · ${list.length}`))
      .child(v_flex().id('usage-list').flex_1().min_h(0).overflow_y_scrollbar().px(4)
        .when(!list.length, el => el.child(div().px(8).text_color(t.dim).child('No agents reporting yet.')))
        .children(list.map(a => this.row(a, t, kids.get(a.address)))));
  }
}
