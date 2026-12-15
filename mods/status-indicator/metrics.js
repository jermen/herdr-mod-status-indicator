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
// The model's maker picks an agent's icon, not the program that runs the model: Claude Code can
// run a GPT model through a proxy, OpenCode a Lumo one. Herdr's own icons, and two that ship with
// the Agents view. A model this doesn't know keeps the program's icon; Lumo Code without a
// reported model gets the cat.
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
/** `{icon, tint}` for a reported model and the agent's app (or program key), or null. */
export function modelLook(model, app) {
  const maker = typeof model === 'string' ? MAKERS.find(([pattern]) => pattern.test(model))?.[1] : null;
  return maker ?? (/^lumo/i.test(app ?? '') ? LUMO : null);
}
// Herdr's tab bar draws the program's icon. Copies of it with a hook (tabs-with-model-icons, made
// by integrate, and herdr-topics' tabs-with-topics) read this shared value instead: the icon of
// each agent terminal whose model's maker differs from its program, by terminal address.
export const TAB_ICONS = 'agent-usage.icons';
export function tabIcons(agents, samples) {
  const icons = {};
  for (const a of agents) {
    const i = a.address.lastIndexOf('/');
    const model = samples.get(i < 0 ? '' : a.address.slice(0, i))?.[a.address.slice(i + 1)]?.model;
    const look = modelLook(model, a.app ?? a.program?.key);
    if (look && (look.icon !== a.program?.icon || look.tint !== a.program?.tint)) icons[a.address] = { ...look };
  }
  return icons;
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
