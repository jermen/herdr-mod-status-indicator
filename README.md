# Agent usage for the new Herdr

A sidebar mod for **Herdr App + herdr-core (`hc`)**, based on the behavior of [the old status indicator](https://github.com/jermen/herdr-plugin-status-indicator). It uses the new app’s native view API, not TUI plugins, fonts or sidebar TOML. Click a row to focus that agent’s pane. A `2 sub` badge means two direct `hc` child agents currently report `working`; in-process subagents invisible to Herdr are not counted.

<img src="docs/screenshots/agents-usage.png" width="268" alt="The Agents list with a usage line under each row: model maker's icon, five gauges, a cost for a session without quota"> <img src="docs/screenshots/usage-tooltip.png" width="360" alt="A row with the pointer over its weekly gauge and the gauge's tooltip">

*Rendered from this mod's code applied to Herdr App's own Agents list, with sample agents, not captured from Herdr App: spacing and fonts can differ slightly, and Herdr draws tooltips itself.*

Each row’s icon is the **model’s maker**, not the program running it: a Claude Code session on `gpt-6.2-astra` (through CLIProxyAPI) shows the OpenAI mark, one on `claude-fable-5-2` the Claude mark. It comes from Claude Code’s status line (so it follows `/model` at once), else the session’s last request; for Codex, from its newest turn; for OpenCode 2, from the newest session in the folder it runs in. Claude, Gemini, Grok and Kimi models get Herdr’s own icons for those makers. OpenAI models (`gpt-*`, `o1`–`o9`, `codex-*`) get OpenAI’s one-color mark instead of Herdr’s Codex icon, which is a picture on a white tile: it is installed with the Agents view (`mods/agents-with-usage/openai.svg`, from LobeHub Icons, MIT) and drawn in the theme’s text color, white on a dark theme and dark on a light one. Lumo models (`lumo-thinking`, `lumo/local`, …) get Lumo Code’s pixel cat, which Herdr doesn’t ship: it is installed with the Agents view (`mods/agents-with-usage/lumo.svg`) and drawn in the theme’s text color; Lumo Code itself gets it too when its model isn’t reported. An unknown model, or a host with an older helper, keeps the program’s icon. Claude’s models share one icon.

**The tabs show the same icons.** Herdr’s tab bar draws each tab’s program icon, so the installer adds a copy of it, `mods/tabs-with-model-icons`, with one line changed: an agent’s tab takes the icon its row shows. The rows publish those icons after each poll as the shared value `agent-usage.icons` (terminal address → icon, only where the model’s maker differs from the program), so a tab follows the rows within 15 seconds, and only while the Agents list with usage runs. A pane that no longer runs an agent keeps its program’s icon. `integrate` points the layout’s tab bar at the copy; an upgrade does the same for the layout Herdr App shows, if it has the usage rows, and rebuilds the copy from the Herdr App installed now. herdr-topics’ tab bar with the Topics button (`tabs-with-topics`, 0.3.2 or later) has the same line, so that layout keeps herdr-topics’ copy; the installer makes `tabs-with-model-icons` all the same, and herdr-topics returns the tab bar to it when Topics moves back to the sidebar. A layout drawn with Herdr’s newer `sheet-tabs` keeps program icons.

<img src="docs/screenshots/tab-bar.png" width="760" alt="The tab bar with each agent tab showing its model's maker: Claude, OpenAI, the Lumo cat">

Expanded stock Agents rows use five **unlabeled graphical bars**, left to right: five-hour quota, weekly quota, context used, cache reuse, and the prompt cache’s remaining lifetime (TTL). Hover a bar for its name and value; the same information is available to screen readers. The reuse tooltip also reports input tokens reused, total input tokens and tokens written when available. The weekly tooltip also says what is left of a model’s own weekly share, such as `Fable: 52% left`, when the account reports one. Some plans have no five-hour window. When none is reported, or it has run out, the first bar shows that model limit instead (`Fable weekly limit used: 45%`): the limit of the session’s own model, else the first one reported. A reported five-hour window always keeps its bar, and the standalone list of an install without `integrate` keeps `5h`. The collapsed rail stays unchanged. A diagonal hatch across the track means “not reported”; a measured zero is a plain empty track.

**Cost instead of quota.** A Claude Code session with no quota to show (none of its own, none from a mapped proxy account and none from the claude.ai login, both below) is paid for by use. Its row shows what the session has cost so far in place of the two quota bars: `$12.21`, then context, cache reuse and cache TTL. The amount is Claude Code’s own cumulative `cost.total_cost_usd` from its status line, at API list prices across the models the session used: an **estimate, not a bill**. A reported zero shows as `$0.00`, and `USD —` stands in until the status line has reported an amount. A session with a quota keeps its bars and shows no amount. So a subscription reached through a proxy shows a cost nobody is charged until its account is mapped (see *Claude through CLIProxyAPI*). On a host where other sessions get a mapped account’s or the login’s quota, launch an API-billed one with `HERDR_CLAUDE_BILLING=api claude`: it then shows its cost, not their quota. Codex and other agents report no cost and keep their quota bars.

**Cache reuse** is the fraction of the latest reported request’s input that was read from the prompt cache, not a session-wide hit rate. For Claude it is `cache_read_input_tokens / (input_tokens + cache_creation_input_tokens + cache_read_input_tokens)`; for Codex it is `last_token_usage.cached_input_tokens / last_token_usage.input_tokens` (the latter already includes hits). Output tokens never enter the denominator. Missing counters or no request input produce a hatched gauge.

**Cache TTL** counts down how long the conversation’s prompt cache has left: full right after a request, empty once it has expired (`Prompt cache expires in 3 min 12 s · 5-minute TTL`). Anthropic keeps a cache entry for 5 minutes or 1 hour from the **start** of the last request that read or wrote it, so every request starts the countdown again, and generation time counts against it. A request that starts after it ran out pays to write the whole conversation into the cache again. For Claude the helper takes the start from Claude Code’s own record of each main-conversation request in the session transcript, and the lifetime from that request’s response (`usage.cache_creation`: 5-minute or 1-hour writes), or from its `cache_control` markers when it wrote nothing. Codex, and other providers behind a proxy such as CLIProxyAPI (`gpt-*` models in Claude Code), report no lifetime: their TTL gauge is hatched and its tooltip says how long ago the last request was. Claude Code versions that don’t record requests in the transcript also get a hatched TTL gauge.

Quota and context bars show **percentages used**. Above 40% they use the theme’s yellow, above 80% its red; a stale quota’s `*` is always red. Cache reuse uses the theme accent at every level: a high hit rate is not a capacity warning. The TTL countdown uses the theme accent too, and yellow in its last fifth (the last minute of a 5-minute TTL), when the next request may soon pay for a full write. An expired window is hatched; an undated observation or one older than 15 minutes is marked stale. The pinned OpenAI/Codex allowance is never substituted for a Claude-model subscription.

## Install

The mod has two parts: a helper on each **agent host** (where `hc` and your agents run, Python 3.10+, Linux or macOS) and the view on the **UI computer** (where [Herdr App](https://github.com/herdrdev/herdr-app) runs). On one computer, run both parts there. The same file installs either:

```sh
curl -fLO https://github.com/jermen/herdr-mod-status-indicator/releases/latest/download/herdr-mod-status-indicator.pyz

# on each agent host
python3 herdr-mod-status-indicator.pyz host
python3 herdr-mod-status-indicator.pyz claude      # only for Claude Code: wraps its statusLine

# on the UI computer, with Herdr App open on a personal layout
python3 herdr-mod-status-indicator.pyz client
python3 herdr-mod-status-indicator.pyz integrate
```

**On Windows**, which can be the UI computer, install that part in PowerShell with Herdr App open and Python 3.10+ (`winget install Python.Python.3.13`, for instance):

```powershell
irm https://raw.githubusercontent.com/jermen/herdr-mod-status-indicator/main/install.ps1 | iex
```

[`install.ps1`](install.ps1) downloads the latest release and runs `client` and `integrate`, or `upgrade` once the rows are installed: run it again to upgrade, also after a Herdr App update. When the window shows one of Herdr's own layouts, it installs into the personal layout `personal` (`$env:HERDR_LAYOUT` names another), cloned from Herdr's layout if there is none yet. Since Herdr App 0.1.20, Herdr's layout draws Agents and the tab bar with `sheet-side` and `sheet-tabs`, while the usage rows and the tab icons extend Herdr's classic `agents` and `tabs` mods, so the script switches those two blocks back to them first and keeps the previous layout as a backup.

Steps 1 and 2 below explain each action. To upgrade, download it again and run `python3 herdr-mod-status-indicator.pyz` with no action on each machine. Every [release](https://github.com/jermen/herdr-mod-status-indicator/releases) has that file, the same file with the version in its name, and a `.deb`. GitHub Actions tests and builds them on every push (`.github/workflows/build.yml`) and publishes a release when `VERSION` on `main` has none yet.

A release comes as two packages with the same files. `python3 build.py` writes both to `dist/`:

- **`herdr-mod-status-indicator-<version>.pyz`** is one file for any machine with Python 3.10+ and **needs no root**. `python3 herdr-mod-status-indicator-<version>.pyz <action>` unpacks the release to `~/.local/share/herdr-mod-status-indicator/` and runs the action from there. It writes only under your home directory.
- **`herdr-mod-status-indicator_<version>-1_all.deb`** is for Debian and Ubuntu: `sudo apt install ./herdr-mod-status-indicator_<version>-1_all.deb`. It puts `herdr-status-usage` and `herdr-status-indicator` in `/usr/bin` and changes no user’s settings; each user then runs `herdr-status-indicator <action>`.

The actions are the same in both, and in a source checkout they are `python3 install.py <action>`, as written below. The **agent host** runs `hc` and your agents; the **UI computer** runs `herdr-app`. If they’re the same computer, do both steps there. The actions are separate so installing a UI doesn’t change any Claude settings.

**1. On each agent host** (Python 3.10+, Linux or macOS):

```sh
python3 install.py host      # links ~/.local/bin/herdr-status-usage to host/usage.py
python3 install.py claude    # only for Claude Code; wraps the existing statusLine
```

`hc` and `herdr-status-usage` must be on the host’s PATH. For an SSH-connected host, verify from the UI computer with `hc exec --on MACHINE -- herdr-status-usage --help`. The wrapper preserves the original status line’s input, output, exit code and options, including an old Herdr/OpenViking chain. Outside an `hc` terminal it only passes through. If a running Claude session doesn’t pick up the change, start a new one. Wait for its next status-line update. **Codex needs no settings change.**

**2. On the UI computer** (Herdr App 0.1.16 / core 0.1.21 tested):

```sh
python3 install.py client
herdr-app check "${HERDR_APP_HOME:-$HOME/.config/herdr-app}/mods/status-indicator"
```

**Use one sidebar.** With Herdr App running in a personal layout, run `python3 install.py integrate` on the UI computer. If you already see two sidebars from an earlier install, run this directly; no need to reinstall or clone again. It removes the standalone usage block and adds a usage line underneath each expanded agent row in the existing Agents slot. The stock Spaces list, grouping, pins, focus behavior, subagent tree and collapsed rail remain in place. Nothing is added to the side of the layout. If you are still on the read-only `main` layout, first run `herdr-app do layout.clone '{"name":"main","as":"usage-layout"}'` (or `layout.switch` to an existing personal copy).

**To upgrade**, run the new release on each machine: `python3 herdr-mod-status-indicator-<new version>.pyz` (no action means `upgrade`), or install the new `.deb` and, on a UI computer, run `herdr-status-indicator upgrade`. `upgrade` installs nothing new. On an agent host it points an earlier copy’s helper link at this release, for instance after moving from the `.pyz` to the `.deb`. On the UI computer it regenerates the usage rows in Agents from any earlier release’s rows, has `herdr-app check` them, backs up the earlier view and atomically replaces its files in place; the existing single-sidebar layout is not rewritten. The rows are rebuilt on the Agents list of the Herdr App installed now, so an app update that changed Herdr’s own Agents code (0.1.17 did) doesn’t block the upgrade. The usage code in the view must be exactly what a release shipped: a view whose usage code was edited by hand is reported and left alone. Herdr’s own part of the view can’t be told apart from an older Herdr release, so it is rebuilt too, with the previous view kept as the printed backup. The usage mod’s own files (`mods/status-indicator`) are replaced when they are exactly what an earlier release installed, and the copies of them in the Agents view follow. A helper link that belongs to something else or a locally edited usage mod is reported and left alone. `herdr-status-usage --version` names the release an agent host runs. The `.pyz` removes only files that an earlier release unpacked; anything else in its folder stays. Cache becomes available on the next Claude status-line update or a Codex token-count event.

For a new layout, the integration uses a private copy of the locally installed Agents code, checks it with the native renderer, then backs up and atomically edits only the selected personal layout. It refuses unknown Agents source shapes, ambiguous slots or a conflicting destination. `integrate --layout NAME` selects an explicit personal layout. The backup path is printed; to undo, copy that backup back over the same layout JSON. Shipped files are never edited and the host helper is unchanged.

### A model’s weekly limit from the claude.ai login

Claude Code’s status line reports the five-hour and weekly windows, but not the weekly limit some plans put on one model, which its `/usage` shows as the “Fable limit”. Without it the first bar of a plan with no five-hour window stays hatched. To read it, opt in on the agent host:

```sh
python3 install.py claude-usage
```

The helper then asks Anthropic for the login’s plan usage the way `/usage` does: `GET https://api.anthropic.com/api/oauth/usage`, with the access token Claude Code keeps in `${CLAUDE_CONFIG_DIR:-~/.claude}/.credentials.json`. Setup asks once and writes `"claude_usage": true` to `${XDG_CONFIG_HOME:-~/.config}/herdr-status-indicator-v2/config.json` only if that shows something; remove the key to turn it off.

- **At most one request every five minutes**, and only while a subscription session on an Anthropic model is being shown. Between requests, and when one fails, the last reading stands and is marked stale after 15 minutes, like any other observation.
- **The token is only read**, for that request. It is never renewed (an expired login waits for Claude Code’s next request), never written to the helper’s files, and sent to no other host: a redirect is refused. Only the windows are kept, in `${XDG_STATE_HOME:-~/.local/state}/herdr-status-indicator-v2/claude-usage.json`.
- A session that reports its own windows keeps them and gains the model limit. A session that has reported none yet shows the login’s windows.
- This assumes the host’s Anthropic-model sessions use this login. One that reaches **another account** through a proxy or gateway would be shown this login’s numbers: map that account with `cliproxy` below, which then comes first for sessions without their own quota, or leave this off. API-billed sessions (`HERDR_CLAUDE_BILLING=api`) are left alone.
- The endpoint is the one Claude Code uses, not a documented API. If it stops answering, the gauges show what the status line reports, as before. Where Claude Code keeps the login somewhere else (the macOS Keychain), there is no such file and this source reads nothing.

### Claude through CLIProxyAPI

Claude Code reports quota only when it is signed in to a claude.ai subscription itself. A session that reaches a subscription through a proxy (`ANTHROPIC_BASE_URL`) supplies context and its cost but **no provider quotas**, so by default its row shows the cost at list prices. There is no credential lookup or outbound provider request.

A local [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) keeps the rate-limit headers of the last response for each of its accounts: the headers Claude Code builds its own quota from. If **all proxied sessions on this host use one account per model provider**, opt in on the agent host with the file that holds the proxy’s management key:

```sh
python3 install.py cliproxy ~/.cli-proxy-api/management.key                       # Anthropic models
python3 install.py cliproxy ~/.cli-proxy-api/management.key --provider anthropic --provider openai
```

`--url` defaults to `http://127.0.0.1:8317` (CLIProxyAPI 8.0.77 tested). Setup asks the proxy once and refuses unless it has exactly one enabled account for each chosen provider. It writes `cliproxy` (`url`, `key_file`, `providers`) to `${XDG_CONFIG_HOME:-~/.config}/herdr-status-indicator-v2/config.json` and won’t overwrite a different mapping; edit or remove it there. On each read the helper makes one request to the proxy’s management API, **none to a provider, and reads no provider token**. The management key controls the whole proxy, so it stays in your file, is sent only to a loopback address, never through a proxy named in the environment, and nothing the proxy returns is written to disk.

- **Anthropic models:** the five-hour and weekly windows fill their gauges; an account without a five-hour window keeps that gauge hatched. The weekly per-model share that Claude Code calls the “Fable limit” is reported in the weekly tooltip as what is left of it.
- **OpenAI models** (`--provider openai`): the Codex account’s 300- and 10,080-minute windows. This replaces the old collector mapping below.
- A reading is as old as the account’s last response through the proxy. It updates with the next request and is marked stale after 15 minutes without one, like any other observation. Usage of the same account elsewhere is not seen until then.
- Sessions that report their own quota, and API-billed ones (`HERDR_CLAUDE_BILLING=api`), are left alone. With no enabled account of a type, or several, that provider’s sessions show their cost, as without the mapping. **Do not use this with rotating accounts.**

### OpenAI-backed Claude from the old collector

If you’re migrating from `jermen.agent-usage` and **all OpenAI-backed Claude sessions on this host use the same proxy account**, you can instead opt into its existing account-quota feed:

```sh
python3 install.py proxy ~/.local/state/herdr-agent-usage/<endpoint>/snapshot.json
```

Replace `<endpoint>` with the directory for your running collector. Setup pins its single account fingerprint and refuses ambiguous snapshots. With multiple fingerprints, manually specify `legacy_snapshot` (absolute filename) and `openai_quota_account` (the matching `current.quota_account` fingerprint) in `${XDG_CONFIG_HOME:-~/.config}/herdr-status-indicator-v2/config.json`. **Do not enable this mapping for rotating/multiple accounts on the same host.** Only 300- and 10,080-minute account windows are imported. On a weekly-only plan, the five-hour gauge remains hatched. If the old collector stops updating, its quota goes stale and then expires; native Claude/Codex readings do not depend on it.

## Data and limits

- With Herdr App 0.1.19 or later each agent's usage line is a view of its own: its texts are worked out when a reading arrives, and Herdr redraws it only when what it shows changed, within a render budget of its own. A redraw of the Agents list, which follows every hover and state change, only places the lines, so it costs about what Herdr's own list does. An older Herdr App draws the lines in the list's redraw, as does a new agent until the next reading.
- The view gets state, icon, pane title and focus from Herdr. Every 15 seconds it asks one helper per represented machine for numerical usage, with local terminal IDs. `t1` and `workstation/t1` are different. A helper launch/connection failure is shown on that host’s rows. There is no daemon, provider login, model call or pane renaming.
- **Claude Code:** the helper uses `hc get`’s foreground PID and Claude’s `sessions/<pid>.json` registry to identify the precise session, checking process start time on Linux when reported. The wrapper saves only normalized metrics (percentages, token counters, the model’s name and the session’s cost) in private files under `${XDG_STATE_HOME:-~/.local/state}/herdr-status-indicator-v2/sessions/`. No commands, prompts, transcripts or credentials are retained in those files. For the cache lifetime, each read looks at the end of that session’s transcript (`projects/*/<session>.jsonl`, at most the last 4 MiB) for request start times, `cache_control` markers and usage counters only; no message text is read into the result or sent to the UI. The countdown runs on the UI computer from when each reading arrived, so the two computers’ clocks need not agree. Claude builds without that PID registry, or foreground processes that cannot be matched, display unknown usage rather than using another session’s data.
- **Codex:** the helper requires exactly one `rollout-*.jsonl` open by the foreground process under `$CODEX_HOME/sessions` (default `~/.codex/sessions`). Discovery uses `/proc` on Linux, `lsof` on macOS. It reads at most the last 2 MiB, extracts only native `token_count` fields, and never sends transcript text to the UI. Context is the last request’s token count divided by the reported context window, not cumulative lifetime usage. Daemonized Codex, inaccessible logs, an ambiguous match or no recent metric record give unknown values. Run Codex with `--no-daemon` under `hc`.
- **OpenCode 2:** only the model, for the icon. The helper reads `${XDG_DATA_HOME:-~/.local/share}/opencode/opencode.db` read-only: the newest top-level session whose folder is the TUI's (last sent to or looked at), its model, else its newest answer's; with no session there, the model OpenCode picked last (`${XDG_STATE_HOME:-~/.local/state}/opencode/model.json`), which a new TUI starts with. A model switch shows with the next message. A model served by a provider whose name contains `lumo` counts as Lumo (`lumo/openai/auto`); a gateway path such as `anthropic/claude-sonnet-5-5` counts by its last part. Two OpenCode TUIs in one folder show the same model. OpenCode 1 reports no status, so its terminals aren't agents in Herdr at all.
- Other agents still get a state/title row; this port doesn’t infer their usage or implement the old collector’s historical spending modes. The UI can be remote; the host helper doesn’t support Windows process discovery. For nondefault config/state roots, give the helper and the agent the same `XDG_*`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME` settings.

## Verify, update or remove

```sh
# On the agent host, substitute a live ID from hc ls:
herdr-status-usage read t1
# {"t1":{"ctx":31.5,"h":...,"w":...,"cost":3.75}} for Claude Code ("cost":null before its first
# status line), or {"t1":{}} when nothing matches
herdr-status-usage quota
# what the CLIProxyAPI mapping reads now, or why it can't: {"anthropic":{"w":...}}. A provider is
# missing without exactly one enabled account, and empty before that account's first response.
# With claude-usage it also asks Anthropic now: {"claude_usage":{"w":{...,"scoped":[{"name":"Fable",...}]}}}.

python3 -B -m unittest discover -s tests -v
node --test tests/metrics.test.mjs tests/rows.test.mjs tests/tabs.test.mjs     # Node 18+, no npm install
python3 tests/check_render.py         # native checker + populated sample rows
python3 tests/check_meters.py         # native checker + the integrated gauges and their tooltips
```

`tests/fixtures/tabs-0.1.20/` is Herdr App’s own tab bar from [herdrdev/herdr-app](https://github.com/herdrdev/herdr-app) v0.1.20 (Apache-2.0, the same in 0.1.16 to 0.1.20), unchanged.

`install.py client` refuses to overwrite a different mod: move the installed `mods/status-indicator` aside, then run it again. The helper link follows the copy it points to: the next `.pyz` or `.deb` release, or a source checkout’s edits. The unit tests build both packages and install them into a temporary home.

To undo Claude integration, run **`python3 install.py restore-claude` before removing the helper**. It restores only the saved `statusLine`, keeps other settings changes, and refuses to undo a subsequently edited status line. Then unlink `~/.local/bin/herdr-status-usage` and remove `~/.local/share/herdr-mod-status-indicator` or the `.deb`. On the UI computer switch back to the original layout if necessary and remove only `mods/status-indicator`. The mod’s own state/config directories can then be removed; the legacy plugins, data and configuration are independent.
