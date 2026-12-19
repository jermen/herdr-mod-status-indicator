#!/usr/bin/env python3
"""Install one side at a time; never switch layouts or restart a core."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
NAME = 'herdr-status-indicator-v2'
PROJECT = 'herdr-mod-status-indicator'


def load(p):
    data = json.loads(p.read_bytes()) if p.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f'expected a JSON object in {p}')
    return data


def save(p, data):
    p = p.resolve()  # keep an existing user-managed symlink intact
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', dir=p.parent, delete=False) as f:
        try:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write('\n'); f.close()
            os.replace(f.name, p)
        finally:
            Path(f.name).unlink(missing_ok=True)


def install_host(home):
    script = ROOT/'host/usage.py'
    if not os.access(script, os.X_OK):
        raise ValueError(f'Run chmod +x {shlex.quote(str(script))} first')
    target = home/'.local/bin/herdr-status-usage'
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() and target.resolve() == script:
        return target
    target.symlink_to(script)  # fail rather than replace another install
    return target


# The usage mod's files as earlier releases installed them, by SHA-256. An install replaces only
# these: a file edited on the UI computer is left alone.
SHIPPED_CLIENT = {
    'main.js': {'4c4fe6d6c7ec935a62ba35fa173251c5bbc863267a9340b93b22300d0c1961a1',     # 2.1.0 to 2.6.0
                '86d4dacc2ba037836343d462e33965a0a5970d3ed6713998180feba33f1b47b8',     # 2.6.0 with the cost patch
                '501d0c59f8dc4f95900e54bfc6f0fa28ec159baffaf4d119aaf6455f8c433d0d',     # 2.7.0 to 2.10.0
                '8291ed15e4d9d407984d1e00ca9d5cdfe37cf0f84771f8c3195283950b7309a1'},    # 2.11.0
    'metrics.js': {'402ed13d26aee4ff27dbe53a4d971aacc0c76753414256000974af072c7eeb19',  # 2.1.0 to 2.6.0
                   'daf3496f6e111671c7021842dcb28ec6bd1e892ca5f545da126195c0182e21cc',  # 2.6.0 with the cost patch
                   '31eba90bd7774e8c0ad9e0623f8532a60d2233c7c27f4667d13245afb69f02b9'}, # 2.7.0 to 2.10.0
}


def install_client(home):
    app = Path(os.getenv('HERDR_APP_HOME') or home/'.config/herdr-app')
    target = app/'mods/status-indicator'
    source = ROOT/'mods/status-indicator'
    if not target.exists():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns('*.d.ts','jsconfig.json','node_modules'))
        return target
    # Do not follow a user's edited layout or replace an edited mod. Look at everything before
    # writing anything.
    conflict = f'{target} exists and differs. Move it aside before installing.'
    manifest, wanted = load(target/'mod.json'), load(source/'mod.json')
    if target.is_symlink() or manifest not in (wanted, {'place':'left', 'size':268}):
        raise ValueError(conflict)
    changed = []
    for name, shipped in SHIPPED_CLIENT.items():
        live = target/name
        if live.is_symlink() or not live.is_file():
            raise ValueError(conflict)
        content = live.read_bytes()
        if content != (source/name).read_bytes():
            if hashlib.sha256(content).hexdigest() not in shipped:
                raise ValueError(conflict)
            changed.append(name)
    # Stage beside mods/, not in it: Herdr docks any new folder there that holds a main.js.
    with tempfile.TemporaryDirectory(dir=app) as tmp:
        for name in changed:
            staged = Path(tmp)/name
            shutil.copyfile(source/name, staged)
            staged.chmod(0o644)
            os.replace(staged, target/name)
    if manifest != wanted:
        save(target/'mod.json', wanted)
    return target


def claude_settings(home, remove):
    settings = Path(os.getenv('CLAUDE_CONFIG_DIR') or home/'.claude')/'settings.json'
    backup = Path(os.getenv('XDG_STATE_HOME') or home/'.local/state')/NAME/'statusline-backup.json'
    current = load(settings)
    line = current.get('statusLine')
    if remove:
        if not backup.exists():
            raise ValueError('No saved statusLine to restore')
        before = load(backup)
        if line != before['installed']:
            raise ValueError('statusLine has changed; refusing to overwrite it')
        if before['present']:
            current['statusLine'] = before['original']
        else:
            current.pop('statusLine', None)
        save(settings, current)
        backup.unlink()
        return settings
    if backup.exists():
        if load(backup).get('installed') == line and line is not None:
            return settings
        raise ValueError(f'Existing backup at {backup}; refusing to replace it')
    helper = home/'.local/bin/herdr-status-usage'
    if not helper.is_file():
        raise ValueError('Install the host helper first')
    if line is not None and (not isinstance(line, dict) or line.get('type') != 'command' or not isinstance(line.get('command'), str)):
        raise ValueError('Unsupported existing statusLine; settings unchanged')
    command = shlex.join([str(helper), 'statusline'])
    if line and line['command']:
        command += ' --original=' + shlex.quote(line['command'])
    installed = {**(line or {}), 'type':'command', 'command':command}
    save(backup, {'present':'statusLine' in current,'original':line,'installed':installed})
    current['statusLine'] = installed
    save(settings, current)
    return settings


def configure_proxy(home, snapshot):
    data = load(snapshot)
    if data.get('schema_version') != 1:
        raise ValueError('Expected an agent-usage schema-v1 snapshot')
    accounts = {c['quota_account'] for s in data.get('sessions', []) for c in [s.get('current') or {}]
                if c.get('limits_source') == 'openai_codex' and c.get('limits_scope') == 'account'
                and c.get('limits_provider') == 'openai' and re.fullmatch('[a-f0-9]{64}', c.get('quota_account') or '')}
    if len(accounts) != 1:
        raise ValueError('Cannot select one proxy account; configure the account explicitly (see README).')
    config = Path(os.getenv('XDG_CONFIG_HOME') or home/'.config')/NAME/'config.json'
    current = load(config)
    proposed = {'openai_quota_account': accounts.pop(), 'legacy_snapshot': str(snapshot.resolve())}
    if any(k in current and current[k] != v for k, v in proposed.items()):
        raise ValueError('Existing proxy mapping differs; refusing to overwrite it')
    save(config, {**current, **proposed})
    return config


def configure_cliproxy(home, key_file, url, providers):
    proposed = {'url': url, 'key_file': str(key_file.expanduser().resolve()), 'providers': providers}
    # Ask the proxy now, with the helper's own checks, rather than save a mapping that shows nothing.
    found = runpy.run_path(str(ROOT/'host/usage.py'))['cliproxy_quota']({'cliproxy': proposed})
    missing = [p for p in providers if p not in found]
    if missing:
        raise ValueError('CLIProxyAPI needs exactly one enabled account for: ' + ', '.join(missing))
    config = Path(os.getenv('XDG_CONFIG_HOME') or home/'.config')/NAME/'config.json'
    current = load(config)
    if current.get('cliproxy', proposed) != proposed:
        raise ValueError('Existing CLIProxyAPI mapping differs; refusing to overwrite it')
    save(config, {**current, 'cliproxy': proposed})
    return config


def configure_claude_usage(home):
    # Ask now, with the helper's own checks, rather than save a setting that shows nothing.
    found = runpy.run_path(str(ROOT/'host/usage.py'))['claude_usage']({'claude_usage': True}, time.time(), ask=True)
    if not found:
        raise ValueError('The claude.ai login reports no plan usage; nothing to show')
    config = Path(os.getenv('XDG_CONFIG_HOME') or home/'.config')/NAME/'config.json'
    save(config, {**load(config), 'claude_usage': True})
    return config


def upgrade(home):
    """Bring what this user already has on this machine to this release. Installs nothing new."""
    report = []
    link, script = home/'.local/bin/herdr-status-usage', ROOT/'host/usage.py'
    if link.is_symlink():
        target = link.resolve()
        if target == script:
            report.append(f'Host helper: current ({link})')
        elif target.parts[-3:] == (PROJECT, 'host', 'usage.py'):
            # An earlier copy of this helper, such as the per-user one before a system package.
            fresh = link.with_name(link.name + '.new')
            fresh.unlink(missing_ok=True)
            fresh.symlink_to(script)
            os.replace(fresh, link)
            report.append(f'Host helper: {link} now runs {script} (was {target})')
        else:
            report.append(f'Host helper: {link} runs {target}, not this mod; left alone')
    app = Path(os.getenv('HERDR_APP_HOME') or home/'.config/herdr-app')

    def files(folder):
        """What this mod keeps in a folder; the app writes its own typings there."""
        return {p.name: p.read_bytes() for p in folder.iterdir()
                if p.is_file() and not p.name.endswith('.d.ts') and p.name != 'jsconfig.json'}

    usage = app/'mods/status-indicator'
    if usage.exists():
        try:
            before = files(usage)
            install_client(home)
            report.append('Usage mod: ' + ('current' if files(usage) == before else 'updated'))
        except ValueError:
            report.append('Usage mod: differs from this release; left alone')
    view = app/'mods/agents-with-usage'
    if (view/'main.js').is_file():
        checker = shutil.which('herdr-app')
        if not checker:
            raise ValueError('herdr-app is not on PATH; it checks the Agents rows before they are replaced')
        # The view holds copies of the usage mod's files: a release can change those alone.
        before = files(view)
        sidebar = runpy.run_path(str(ROOT/'integrate_sidebar.py'))
        sidebar['install_mod'](app, checker)
        report.append('Agents usage rows: ' + ('current' if files(view) == before else 'updated'))
        # The tabs show the rows' icons through a copy of Herdr's tab bar (2.11.0).
        report.append(sidebar['upgrade_tabs'](app, checker))
    return report or ['Nothing of this mod is installed for this user here. On an agent host run the'
                      ' host and claude actions; on the UI computer, client and then integrate.']


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=f'{PROJECT} {(ROOT/"VERSION").read_text(encoding="utf-8").strip()}')
    actions = p.add_subparsers(dest='action', required=True)
    for name in ['host', 'client', 'claude', 'restore-claude']:
        actions.add_parser(name)
    actions.add_parser('upgrade', help='Update what this user already has on this machine to this release')
    actions.add_parser('integrate', help='Put the usage line into the Agents list of a personal layout (UI computer)'
                       ).add_argument('--layout', help='personal layout to edit (default: the running window\'s layout)')
    actions.add_parser('proxy', help='Use one explicitly selected proxy account for OpenAI-backed Claude sessions').add_argument('snapshot', type=Path)
    cliproxy = actions.add_parser('cliproxy', help='Read account quota from a local CLIProxyAPI for Claude sessions that use it')
    cliproxy.add_argument('key_file', type=Path, help='file holding the proxy\'s management key')
    cliproxy.add_argument('--url', default='http://127.0.0.1:8317')
    cliproxy.add_argument('--provider', action='append', choices=['anthropic', 'openai'],
                          help='model provider to cover; repeat for both (default: anthropic)')
    actions.add_parser('claude-usage', help='Read the plan usage of the claude.ai login, with the token Claude Code stores '
                       '(adds each model\'s own weekly limit)')
    args = p.parse_args()
    action = args.action
    home = Path.home()
    try:
        if action == 'host': print(install_host(home))
        elif action == 'client':
            target = install_client(home)
            print(f'Mod files installed: {target}')
            print('In a local terminal on the UI computer, with Herdr App running:')
            print(f'  Check:   herdr-app check {shlex.quote(str(target))}')
            print('  If using shipped main, first clone it: herdr-app do layout.clone \'{"name":"main","as":"usage-layout"}\'')
            print(f'  Extend the existing Agents list: python3 {shlex.quote(str(ROOT/"install.py"))} integrate')
        elif action == 'upgrade': print(*upgrade(home), sep='\n')
        elif action == 'integrate':
            sys.argv = [str(ROOT/'integrate_sidebar.py')] + (['--layout', args.layout] if args.layout else [])
            runpy.run_path(sys.argv[0], run_name='__main__')
        elif action == 'proxy': print(configure_proxy(home, args.snapshot))
        elif action == 'cliproxy':
            print(configure_cliproxy(home, args.key_file, args.url, args.provider or ['anthropic']))
        elif action == 'claude-usage': print(configure_claude_usage(home))
        else: print(claude_settings(home, action == 'restore-claude'))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
