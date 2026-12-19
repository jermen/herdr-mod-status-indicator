# Changelog

## 2.13.0 (2026-12-19)

- **Every file is read and written as UTF-8.** Python on Windows otherwise uses the system code page (cp1250 on Czech Windows), while Herdr reads mods and layouts as UTF-8. `integrate` wrote the Agents rows in the code page, so Herdr could not load them, and the tab bar copy failed (`'charmap' codec can't decode byte 0x88`). Installed under cp1250, the files are now byte for byte those of a UTF-8 install, with LF line ends. A test checks that every text read and write in the release names UTF-8.
- **`install.ps1` installs on Windows** in one line of PowerShell: `irm https://raw.githubusercontent.com/jermen/herdr-mod-status-indicator/main/install.ps1 | iex`. It downloads the latest release and runs `client` and `integrate`, or `upgrade` once installed. When the window shows one of Herdr's own layouts, it uses the personal layout `personal` (or `$env:HERDR_LAYOUT`), cloned from Herdr's layout if there is none yet. Since Herdr App 0.1.20 that layout draws Agents and the tab bar with `sheet-side` and `sheet-tabs`; the script switches those two blocks back to the classic `agents` and `tabs` mods the rows and tab icons extend, keeping the previous layout as a backup.
- The rows, the usage mod and the host helper work as in 2.12.0: agent hosts need no upgrade.

## 2.12.0 (2026-12-07)

- The Agents list no longer builds its usage gauges when it redraws, which it does on every hover and state change: with many agents that redraw could still run past the 50 ms Herdr allows ("This view could not be re-rendered … interrupted"). Each agent's usage line is now a nested view of its own (Herdr App 0.1.19 and later). Its texts and values are worked out when a reading arrives, and Herdr redraws a line only when what it shows changed, within a budget of its own. The list's redraw only places the lines. Timed in QuickJS with stand-ins for Herdr, a 40-agent list redraws in about 10 ms instead of 15, as fast as Herdr's list without usage (772 elements instead of 1572, against Herdr's 692). Updating the lines after a reading takes about 3 ms, outside any redraw, and a line redraws in about 0.1 ms.
- The cache TTL gauge moves with each reading (every 15 seconds), not with each redraw of the list.
- With an older Herdr App, or if a line view can't be made, the rows draw their lines in the list's redraw as before, and so does a new agent until the next reading.
- Upgrading on the UI computer replaces the Agents rows written by 2.10.0 and 2.11.0 and the usage mod's `main.js` of 2.7.0 to 2.11.0. The host helper is unchanged from 2.8.0.

## 2.11.0 (2026-12-07)

- The tabs show the same icon as the Agents rows: an agent's tab gets the icon of its model's maker (the Lumo cat for OpenCode on Lumo, OpenAI's mark for Claude Code on a GPT model), not its program's. The usage rows publish those icons after each poll (shared value `agent-usage.icons`, only where the maker's icon differs from the program's), and a copy of Herdr's tab bar draws them: `mods/tabs-with-model-icons`, Herdr's `tabs` with one line changed, checked with `herdr-app check` before it is used. herdr-topics' tab bar with the Topics button (`tabs-with-topics`) draws them too from its 0.3.2; that layout keeps herdr-topics' copy, and `tabs-with-model-icons` waits for Topics to move back to the sidebar.
- `integrate`, and an upgrade on the UI computer with Herdr App open on the layout with the usage rows, point that layout's tab bar at the copy (the previous layout is kept as a backup). An upgrade rebuilds the copy from the Herdr App installed now. A layout without Herdr's `tabs` block (`sheet-tabs`) is left alone.
- The model-to-icon table moved into `metrics.js`, shared by the rows and the tabs. Upgrading replaces the Agents rows written by 2.10.0 and the usage mod's files of 2.7.0 to 2.10.0. The host helper is unchanged from 2.8.0.

## 2.10.0 (2026-12-06)

- The Agents list takes less time to render with many agents, where it could exceed the 50 ms Herdr gives a render ("This view could not be re-rendered … interrupted"). Each row read Herdr's whole layout to check the sidebar's width, and every read copies all of it into the script: 41 reads per render with 40 agents. The width is now read once per render, next to Herdr's own read (`const collapsed = narrow();`). Timed in QuickJS with stand-ins for Herdr, a 40-agent list renders about a quarter faster, about twice as long as Herdr's list without usage instead of two and a half times; the rest is the gauges themselves.
- Upgrading on the UI computer replaces the Agents rows written by 2.4.0 to 2.9.0. The host helper is unchanged from 2.8.0.

## 2.9.0 (2026-12-04)

- OpenAI models (`gpt-*`, `o1`–`o9`, `codex-*`) show OpenAI's mark in the theme's text color, white on a dark theme and dark on a light one, instead of Herdr's Codex icon on its white tile. The mark comes from LobeHub Icons (MIT), the set Herdr's own icons are from, and is installed with the Agents view like the Lumo cat. A Codex session whose model isn't reported keeps Herdr's Codex icon.
- Upgrading on the UI computer replaces the Agents rows written by 2.6.0 to 2.8.0. The host helper is unchanged from 2.8.0.

## 2.8.0 (2026-12-04)

- OpenCode 2 rows get the model's icon too: Lumo's cat for a model served by a Lumo provider (`lumo/…`, whatever the model is called there), Claude's or OpenAI's for theirs. The helper reads the model of the newest session in the folder OpenCode runs in from its database, read-only; a model switch shows with the next message. OpenCode reports no usage here, so its gauges stay hatched.
- Only the host helper changed: run the new release on the machine where OpenCode runs. The Agents rows are unchanged from 2.7.0.

## 2.7.0 (2026-11-29)

- A Claude Code session without a quota shows what it has cost so far in place of the two quota bars: `$12.21`, Claude Code's own cumulative estimate at API list prices, and `USD —` until its status line has reported an amount. `HERDR_CLAUDE_BILLING=api` is no longer needed for that; it still keeps a mapped account's or the login's quota off an API-billed session. A session with a quota of its own, a mapped proxy account's or the claude.ai login's keeps its gauges and shows no amount.
- The host helper keeps and reports the cost of every Claude Code session (`"cost"` in `herdr-status-usage read`, `null` before the first amount).
- Upgrading on the UI computer now replaces the usage mod's own files too, when they are exactly what an earlier release installed, and says what it updated. The Agents rows' code is unchanged from 2.6.0; the view's copies of those files are refreshed.
- Mixed versions: with only the helper upgraded, a session without a quota shows its cost once reported and hatched quota bars before that. With only the sidebar upgraded nothing changes.
- This replaces the cost patch that went round as a modified 2.6.0, whose sidebar files upgrade as well. That patch showed the cost on every Claude Code row, also over a known quota.

## 2.6.0 (2026-11-29)

- The first gauge shows a model's own weekly limit (`Fable weekly limit used: 45%`) when no five-hour window is reported or it has run out: the limit of the session's own model, else the first one the account reports. A reported five-hour window keeps its gauge. The standalone list is unchanged.
- `claude-usage` (opt-in, agent host): the plan usage of the claude.ai login, which has each model's weekly limit that Claude Code's status line leaves out. One request to Anthropic at most every five minutes, with the access token Claude Code stores; the token is only read, never renewed or kept. Sessions that have reported no quota yet show the login's windows.
- `herdr-status-usage quota` also prints that reading, or why it can't be read.
- Upgrading replaces the Agents rows written by 2.5.0. The gauge needs the new rows on the UI computer; the limit needs the new helper and `claude-usage` on the agent host. With only the helper upgraded, the limit shows in the weekly tooltip as before.

## 2.5.0 (2026-11-24)

- Lumo icon: Lumo models (`lumo-thinking`, `lumo/local`, …) and Lumo Code sessions without a reported model show Lumo Code's pixel cat, installed with the Agents view.
- An upgrade that only needs to refresh the view's helper files no longer refuses rows that are already current.

## 2.4.0 (2026-11-23)

- The row icon shows the model's maker instead of the program: a Claude Code session on a GPT model through CLIProxyAPI gets the OpenAI icon. The host helper reports each agent's model (Claude Code's status line, else its last request; Codex's newest turn).
- Upgrading no longer fails with "exists and differs" after a Herdr App update changed Herdr's own Agents list (0.1.17 did): the rows are rebuilt on the installed one, the previous view is kept as a backup. The copies of the usage mod's files in the view are refreshed too.
- Upgrades recognise the rows of every earlier release, 2.3.0 included.

## 2.3.0 (2026-11-23)

- Cache reuse is back as its own gauge, and the TTL countdown follows it: five bars, five-hour quota, weekly quota, context, cache reuse, cache TTL. The TTL tooltip no longer repeats the reuse counts.
- Upgrading replaces the Agents rows written by 2.1.0 or 2.2.0. The host helper is unchanged from 2.2.0.

## 2.2.0 (2026-11-23)

- The fourth gauge shows the prompt cache's remaining lifetime instead of the latest request's cache reuse: it counts down the 5-minute or 1-hour TTL from the start of the last request, turns yellow in its last fifth and is empty once the cache has expired. Codex and proxied non-Anthropic models report no lifetime, so theirs is hatched. The tooltip still gives the reuse counts.
- The host helper reads the lifetime from the end of the Claude Code session transcript (request start times, cache markers and usage counters only).
- Upgrading replaces the Agents rows written by 2.1.0.

## 2.1.0 (2026-11-23)

- Account quota for Claude sessions that reach their subscription through a local CLIProxyAPI (`cliproxy`): the weekly and five-hour gauges for Anthropic models and, optionally, the Codex windows for OpenAI models.
- The weekly gauge's tooltip says what is left of the weekly Fable share.
- `herdr-status-usage quota` prints what the proxy mapping reads.
- First packaged release: a `.deb` and a self-installing `.pyz`, `--version` on both commands, and the `upgrade` and `integrate` actions.

Earlier copies had no version number.
