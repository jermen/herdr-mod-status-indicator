// All percentages are used (not remaining). Keep zero distinct from unknown.
const pct = x => Number.isFinite(x) && x >= 0 && x <= 100;
function field(name, x, stale = false) {
  if (!pct(x)) return {name, text: '—', tone: 'dim'};
  return {name, text: `${Math.round(x)}%`, stale,
    tone: x > 80 ? 'ansi1' : x > 40 ? 'ansi3' : 'muted'};
}
// A session without a quota of its own, a mapped account's or the login's is paid for by use:
// its row shows what it has cost so far. The helper sends the cost of every Claude Code session
// (null until the first amount); other agents send none and keep their quota gauges.
export const showsCost = sample => !sample?.h && !sample?.w && sample?.cost !== undefined;
export function fields(sample = {}, now = Date.now() / 1000) {
  function quota(key, name) {
    const w = sample[key];
    if (!w || (w.reset != null && w.reset <= now)) return field(name, null);
    return field(name, w.used, !Number.isFinite(w.at) || now - w.at > 900);
  }
  const ctx = field('ctx', sample.ctx);
  if (showsCost(sample)) {
    const known = Number.isFinite(sample.cost) && sample.cost >= 0;
    return [{name: '', text: known ? `$${sample.cost.toFixed(2)}` : 'USD —', tone: known ? 'muted' : 'dim'}, ctx];
  }
  return [quota('h', '5h'), quota('w', 'wk'), ctx];
}
export function workingChildren(terminals) {
  const counts = new Map();
  for (const t of terminals) {
    if (t.parent && t.state === 'live' && t.status === 'working' && t.program?.agent)
      counts.set(t.parent, (counts.get(t.parent) ?? 0) + 1);
  }
  return counts;
}
export function byHost(agents) {
  const groups = new Map();
  for (const {address} of agents) {
    const i = address.lastIndexOf('/');
    const host = address.slice(0, Math.max(0, i)), id = address.slice(i + 1);
    if (!/^t[0-9a-z]+$/.test(id)) continue;
    if (!groups.has(host)) groups.set(host, []);
    groups.get(host).push(id);
  }
  return groups;
}
