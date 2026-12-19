#!/usr/bin/env python3
"""Metric-only bridge for Herdr. Run on the machine that owns the terminal."""
import argparse
import datetime as dt
import functools
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

APP = 'herdr-status-indicator-v2'
TERM = re.compile(r't[0-9a-z]+\Z')
SID = re.compile(r'[a-zA-Z0-9_-]{1,128}\Z')
MODEL = re.compile(r'[a-z0-9][a-z0-9._:/@-]{0,79}\Z')
WINDOWS = {300: 'h', 10080: 'w'}
# Claude Code's names for Anthropic's rate-limit claims: five_hour, seven_day, and the weekly
# per-model bucket (seven_day_overage_included) that it shows as the "Fable limit".
CLAUDE_CLAIMS = {'h': '5h', 'w': '7d'}
CLAUDE_SCOPED = {'7d_oi': 'Fable'}
CLIPROXY = {'anthropic': 'claude', 'openai': 'codex'}  # model provider -> the proxy's account type
# The plan usage Claude Code's own /usage asks for, without its spend lookup.
USAGE_URL = 'https://api.anthropic.com/api/oauth/usage?skip_spend=1'
USAGE_EVERY = 300  # seconds between requests, a failed one included
# A model's name as that answer gives it ("Fable"). It is shown in a tooltip.
SCOPE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,31}\Z')
# Anthropic's prompt-cache lifetimes, as cache_control names them. A marker without one is 5m.
CACHE_TTL = {'5m': 300, '1h': 3600}
# Requests of the conversation itself. Subagents keep their own transcripts; classifiers and
# other side requests carry other sources and other prefixes.
MAIN_THREAD = {None, 'repl_main_thread', 'sdk'}
LOOPBACK = ('127.0.0.1', 'localhost', '::1')


def version():
    try:
        return (Path(__file__).resolve().parents[1]/'VERSION').read_text(encoding='utf-8').strip()
    except OSError:
        return 'unknown'  # the helper copied without its release


def state_dir():
    return Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state') / APP


def config_dir():
    return Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config') / APP


def obj(x):
    return x if isinstance(x, dict) else {}


def read(path):
    try:
        return obj(json.loads(path.read_bytes()))
    except (OSError, ValueError):
        return {}


def atomic(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', dir=path.parent, delete=False) as f:
        try:
            json.dump(value, f, allow_nan=False)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def number(x):
    return x if type(x) in (int, float) and math.isfinite(x) and x >= 0 else None


def percent(x):
    n = number(x)
    return n if n is not None and n <= 100 else None


def decimal(x):
    """A response header's value: a number sent as text."""
    try:
        return number(float(x)) if isinstance(x, str) else None
    except ValueError:
        return None


def iso_epoch(value):
    try:
        # Python 3.10 reads no more than microseconds; Go writes nanoseconds.
        return dt.datetime.fromisoformat(
            re.sub(r'(\.\d{6})\d+', r'\1', value.replace('Z', '+00:00'))).timestamp()
    except (ValueError, AttributeError, TypeError, OverflowError, OSError):
        return None


def model_id(value):
    """A model name as an agent reports it, lowercased; None for anything that isn't one."""
    name = value.strip().lower() if isinstance(value, str) else ''
    return name if MODEL.fullmatch(name) else None


def tokens(value):
    return value if type(value) is int and 0 <= value <= 2**53-1 else None


def request_cache(usage, *, claude):
    """Latest request input only. Claude reports disjoint counters; Codex input includes hits."""
    u = obj(usage)
    read = tokens(u.get('cache_read_input_tokens' if claude else 'cached_input_tokens'))
    written = tokens(u.get('cache_creation_input_tokens' if claude else 'cache_write_input_tokens'))
    input_count = tokens(u.get('input_tokens'))
    if read is None or input_count is None or (claude and written is None):
        return None  # Missing instrumentation isn't a 0% hit rate.
    total = input_count + read + written if claude else input_count
    if not total or read > total or total > 2**53-1:
        return None
    result = {'read': read, 'total': total}
    if written is not None:
        result['written'] = written
    return result


def window(raw, at):
    raw = obj(raw)
    used = percent(raw.get('used_percentage', raw.get('used_percent')))
    if used is not None:
        return {'used': used, 'reset': number(raw.get('resets_at')), 'at': number(at)}


def capture(payload, now):
    """Never store the statusLine input itself (it can contain private paths)."""
    sid = payload.get('session_id')
    if not isinstance(sid, str) or not SID.fullmatch(sid):
        return
    path = state_dir()/'sessions'/f'{sid}.json'
    model = str(obj(payload.get('model')).get('id') or '').lower()
    provider = ('anthropic' if model.startswith('claude-') else 'openai' if
                re.match(r'^(gpt-|o[134](?:-|$))', model) else 'unknown')
    sample = {'ctx': percent(obj(payload.get('context_window')).get('used_percentage')),
              'provider': provider, 'at': now, 'model': model_id(model)}
    cache = request_cache(obj(payload.get('context_window')).get('current_usage'), claude=True)
    if cache is not None:
        sample['cache'] = cache
    limits = obj(payload.get('rate_limits'))
    for key, source in [('h', 'five_hour'), ('w', 'seven_day')]:
        sample[key] = window(limits.get(source), now)
    old = read(path)
    # What the session has cost so far at API list prices, across models and whoever pays. A
    # status line without the amount is not a new observation.
    cost = number(obj(payload.get('cost')).get('total_cost_usd'))
    sample['cost'] = cost if cost is not None else number(old.get('cost'))
    last_quota = now if sample['h'] or sample['w'] else (
        number(old.get('last_quota')) if old.get('provider') == provider else None)
    sample['last_quota'] = last_quota
    if old.get('provider') == provider:
        for key in ('h', 'w'):
            prior = obj(old.get(key))
            # An omitted native field is not a new observation. Never resurrect an expired window.
            if sample[key] is None and (number(prior.get('reset')) or 0) > now:
                sample[key] = prior
    # A model ID identifies a model family, not how the request was billed. This marks a session
    # as API-billed, so that no account's or login's quota is shown for it.
    if (os.environ.get('HERDR_CLAUDE_BILLING') == 'api' and provider == 'anthropic'
            and not (sample['h'] or sample['w']) and (last_quota is None or now-last_quota > 31*86400)):
        sample['billing_mode'] = 'api'
    atomic(path, sample)


def statusline(original):
    data = sys.stdin.buffer.read()
    if TERM.fullmatch(os.environ.get('HC_TERMINAL_ID', '')):
        try:
            capture(obj(json.loads(data)), time.time())
        except (ValueError, OSError, RecursionError):
            pass  # Collection must not break the user's visible line.
    if original:
        # This is the user's already configured statusLine command, never input from a session.
        return subprocess.run(original, shell=True, input=data).returncode
    return 0


def read_proxy(config):
    """Opt-in, single-account proxy mapping; import quota only, never another session's context."""
    path, account = config.get('legacy_snapshot'), config.get('openai_quota_account')
    if not isinstance(path, str) or not isinstance(account, str) or not re.fullmatch('[a-f0-9]{64}', account):
        return {}
    snapshot = read(Path(path).expanduser())
    if snapshot.get('schema_version') != 1 or not isinstance(snapshot.get('sessions'), list):
        return {}
    candidates = []
    for session in snapshot['sessions']:
        c = obj(obj(session).get('current'))
        if (c.get('quota_account'), c.get('limits_source'), c.get('limits_scope'), c.get('limits_provider')) != (
                account, 'openai_codex', 'account', 'openai'):
            continue
        at = number(obj(c.get('metric_observed_at')).get('limits'))
        if at is not None:
            candidates.append((at, c))
    if not candidates:
        return {}
    at, c = max(candidates, key=lambda pair: pair[0])
    return quota_fields(c.get('limits') or [], at)


def quota_fields(windows, at):
    result = {}
    if not isinstance(windows, list):
        return result
    for raw in windows:
        raw = obj(raw)
        key = WINDOWS.get(number(raw.get('window_minutes')))
        if key:
            result[key] = window(raw, at)
    return result


def claude_signals(signals, at):
    """Anthropic's unified rate-limit headers, the source of Claude Code's own rate_limits."""
    def claim(name):
        used = decimal(signals.get(f'anthropic-ratelimit-unified-{name}-utilization'))
        if used is not None:
            # Utilization is a fraction of the allowance. At or over it is 100% used, not unknown.
            return {'used': min(100, round(used*100, 2)), 'at': at,
                    'reset': decimal(signals.get(f'anthropic-ratelimit-unified-{name}-reset'))}
    result = {key: w for key, name in CLAUDE_CLAIMS.items() if (w := claim(name))}
    scoped = [{'name': label, 'used': w['used'], 'reset': w['reset']}
              for name, label in CLAUDE_SCOPED.items() if (w := claim(name))]
    if scoped and 'w' in result:
        result['w']['scoped'] = scoped
    return result


def codex_signals(signals, at):
    """Codex's response headers: the windows of its native token_count rate_limits."""
    return quota_fields([{field: decimal(signals.get(f'x-codex-{side}-{header}'))
                          for field, header in (('used_percent', 'used-percent'), ('resets_at', 'reset-at'),
                                                ('window_minutes', 'window-minutes'))}
                         for side in ('primary', 'secondary')], at)


def cliproxy_quota(config):
    """Opt-in: the account quota a local CLIProxyAPI last saw in its providers' responses.

    One request to the proxy's management API. None to a provider, and no provider token is
    read: the proxy keeps those."""
    settings = config.get('cliproxy')
    if settings is None:
        return {}
    url, key_file, providers = (obj(settings).get(k) for k in ('url', 'key_file', 'providers'))
    if (not isinstance(url, str) or not isinstance(key_file, str) or not isinstance(providers, list)
            or not all(isinstance(p, str) and p in CLIPROXY for p in providers)):
        raise ValueError('cliproxy needs url, key_file and providers (anthropic, openai)')
    target = urllib.parse.urlsplit(url)
    if target.scheme not in ('http', 'https') or target.hostname not in LOOPBACK:
        # The management key controls the whole proxy. It doesn't leave this machine.
        raise ValueError('cliproxy url must be on this machine')
    key = Path(key_file).expanduser().read_text(encoding='utf-8').strip()
    if not key:
        raise ValueError('cliproxy key_file is empty')
    request = urllib.request.Request(url.rstrip('/') + '/v8/management/credentials',
                                     headers={'Authorization': 'Bearer ' + key})
    # Not through a proxy named in the environment: this request carries the management key.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=3) as response:
        accounts = obj(json.loads(response.read(8*1024*1024))).get('files')
    if not isinstance(accounts, list):
        raise ValueError('unexpected CLIProxyAPI response')
    result = {}
    for provider in providers:
        found = [a for a in map(obj, accounts) if a.get('type') == CLIPROXY[provider] and not a.get('disabled')]
        if len(found) != 1:
            continue  # None or several: never guess whose quota a session spends.
        quota = obj(found[0].get('quota'))
        signals = {str(k).lower(): v for k, v in obj(quota.get('signals')).items()}
        parse = claude_signals if provider == 'anthropic' else codex_signals
        result[provider] = parse(signals, iso_epoch(quota.get('observed_at')))
    return result


def usage_windows(data, at):
    """A plan-usage answer as this helper's windows: five-hour, weekly, and each model's own
    weekly limit, which Claude Code's status line doesn't report."""
    def used(x):
        n = number(x)  # At or over the allowance is 100% used, not unknown.
        return None if n is None else min(100, n)
    result = {}
    for key, name in (('h', 'five_hour'), ('w', 'seven_day')):
        raw = obj(data.get(name))
        if used(raw.get('utilization')) is not None:
            result[key] = {'used': used(raw['utilization']), 'reset': iso_epoch(raw.get('resets_at')), 'at': at}
    limits = data.get('limits')
    scoped = []
    for limit in map(obj, limits if isinstance(limits, list) else []):
        name = obj(obj(limit.get('scope')).get('model')).get('display_name')
        if (limit.get('kind') == 'weekly_scoped' and isinstance(name, str) and SCOPE_NAME.fullmatch(name)
                and used(limit.get('percent')) is not None):
            scoped.append({'name': name, 'used': used(limit['percent']), 'reset': iso_epoch(limit.get('resets_at')), 'at': at})
    if scoped and 'w' in result:
        result['w']['scoped'] = scoped
    return result


def claude_login(home, now):
    """The access token of this user's claude.ai login, from where Claude Code keeps it."""
    oauth = obj(read(home/'.credentials.json').get('claudeAiOauth'))
    token, expires = oauth.get('accessToken'), number(oauth.get('expiresAt'))
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise ValueError(f'no claude.ai login in {home/".credentials.json"}')
    if expires is not None and expires/1000 <= now:
        # Never renewed here: a renewal replaces the stored login, and that is Claude Code's to do.
        raise ValueError('the claude.ai login has expired; Claude Code renews it with its next request')
    return token


class SameHost(urllib.request.HTTPRedirectHandler):
    """The login token goes to the host it was sent to and nowhere else."""
    def redirect_request(self, *args, **kwargs):
        return None


def claude_usage(config, now, ask=False):
    """Opt-in: the plan usage of this user's claude.ai login, as Claude Code's /usage shows it.

    At most one request per five minutes, to Anthropic, with the access token Claude Code stores.
    The token is read for that request only: never renewed, and never written or sent anywhere
    else. Between requests, and when one fails, the last reading stands and ages like any other.
    `ask` asks now and raises what went wrong."""
    if config.get('claude_usage') is not True:
        return {}
    path = state_dir()/'claude-usage.json'
    cache = read(path)
    reading, asked = obj(cache.get('reading')), number(cache.get('asked'))
    if not ask and asked is not None and abs(now - asked) < USAGE_EVERY:
        return reading
    try:
        atomic(path, {'asked': now, 'reading': reading})  # First: a failing request isn't repeated on every read.
        home = Path(os.getenv('CLAUDE_CONFIG_DIR') or Path.home()/'.claude')
        request = urllib.request.Request(USAGE_URL, headers={
            'Authorization': 'Bearer ' + claude_login(home, now), 'anthropic-beta': 'oauth-2025-04-20',
            'Content-Type': 'application/json', 'User-Agent': 'herdr-status-usage/' + version()})
        with urllib.request.build_opener(SameHost).open(request, timeout=4) as response:
            reading = usage_windows(obj(json.loads(response.read(1024*1024))), now)
        atomic(path, {'asked': now, 'reading': reading})
    except (OSError, ValueError) as error:
        if ask:
            raise
        if isinstance(error, urllib.error.HTTPError):
            error.close()  # the refused request's unread answer
    return reading


def tail_lines(path, budget):
    """Whole lines from the last `budget` bytes. Bounds work and memory even on multi-GB
    transcripts, and drops a partial first or last record."""
    with path.open('rb') as f:
        size = f.seek(0, os.SEEK_END)
        start = max(0, size-budget)
        f.seek(start)
        return f.read(budget).split(b'\n')[int(start > 0):-1], start == 0


def written_ttl(usage):
    """The lifetime the API gave the entries this response wrote; the shorter one when both."""
    created = obj(obj(usage).get('cache_creation'))
    if tokens(created.get('ephemeral_5m_input_tokens')):
        return CACHE_TTL['5m']
    if tokens(created.get('ephemeral_1h_input_tokens')):
        return CACHE_TTL['1h']
    return None


def marker_ttl(markers):
    """The lifetime a request asked for in its cache_control markers; the shortest when mixed."""
    found = [CACHE_TTL.get(obj(obj(m).get('value')).get('ttl', '5m')) for m in markers or []
             if obj(obj(m).get('value')).get('type') == 'ephemeral'] if isinstance(markers, list) else []
    known = [t for t in found if t]
    return min(known) if known else None


def claude_transcript(home, sid):
    found = [p for p in (home/'projects').glob(f'*/{sid}.jsonl') if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def claude_cache_life(path, now, budgets=(256*1024, 4*1024*1024)):
    """How long the conversation's prompt cache has left, and the model of its last request,
    from Claude Code's own transcript.

    Each request restarts the timer of the entries it reads or writes, from the request's start,
    which Claude Code records as an api-request entry. Its response says which lifetime the API
    applied; without writes, the request's cache_control markers say. Only times, markers and
    counters are read here, never messages."""
    for budget in budgets:
        lines, whole = tail_lines(path, budget)
        usage = None  # the newest response after the request being looked at
        for line in reversed(lines):
            if b'"api-request"' not in line and (usage is not None or b'"usage"' not in line):
                continue
            try:
                entry = obj(json.loads(line))
            except (ValueError, RecursionError):
                continue
            if entry.get('type') == 'assistant' and usage is None:
                usage = obj(obj(entry.get('message')).get('usage')) or None
                continue
            if entry.get('type') != 'api-request':
                continue
            if entry.get('querySource') not in MAIN_THREAD:
                usage = None  # that response answered a side request
                continue
            start = iso_epoch(entry.get('timestamp'))
            if start is None:
                return None
            result = {'idle': max(0.0, now - start)}
            model = model_id(obj(entry.get('params')).get('model'))
            if model:
                result['model'] = model
            # Other providers behind a proxy keep their own caches and report no lifetime.
            if (model or '').startswith('claude-'):
                ttl = written_ttl(usage) or marker_ttl(entry.get('cacheControl'))
                if ttl:
                    result.update(ttl=ttl, left=start + ttl - now)
            return result
        if whole:
            return None
    return None


def codex_tail(path, budget=2*1024*1024, now=None):
    lines, _ = tail_lines(path, budget)
    result = {}
    for line in reversed(lines):
        if b'"turn_context"' in line and 'model' not in result:
            try:
                context = obj(json.loads(line))
            except (ValueError, RecursionError):
                continue
            if context.get('type') == 'turn_context' and model_id(obj(context.get('payload')).get('model')):
                result['model'] = model_id(context['payload']['model'])
            continue
        if b'"token_count"' not in line:
            continue
        try:
            event = obj(json.loads(line))
        except (ValueError, RecursionError):
            continue
        payload = obj(event.get('payload'))
        if event.get('type') != 'event_msg' or payload.get('type') != 'token_count':
            continue
        info = obj(payload.get('info'))
        last = info.get('last_token_usage')
        if 'cache' not in result and isinstance(last, dict):
            # Keep explicit unknown for this request rather than borrowing an older hit rate.
            result['cache'] = request_cache(last, claude=False)
            # Codex records no cache lifetime: only how long ago its last request finished.
            at = iso_epoch(event.get('timestamp'))
            if at is not None:
                result['cache'] = {**(result['cache'] or {}), 'idle': max(0.0, (now or time.time()) - at)}
        used = number(obj(last).get('total_tokens'))
        capacity = number(info.get('model_context_window'))
        if 'ctx' not in result and used is not None and capacity:
            result['ctx'] = min(100, 100*used/capacity)
        limits = payload.get('rate_limits')
        if 'h' not in result and isinstance(limits, dict) and limits.get('limit_id') in (None, 'codex'):
            result.update(h=None, w=None)
            result.update(quota_fields([limits.get('primary'), limits.get('secondary')],
                                       iso_epoch(event.get('timestamp'))))
        if 'ctx' in result and 'h' in result and 'model' in result:
            break
    return result


def open_paths(pid):
    if sys.platform == 'darwin':
        r = subprocess.run(['/usr/sbin/lsof', '-nP', '-Fn', '-p', str(pid)],
                           capture_output=True, timeout=2, check=True)
        for row in os.fsdecode(r.stdout).splitlines():
            if row.startswith('n/'):
                yield Path(row[1:])
    else:
        for fd in Path(f'/proc/{pid}/fd').iterdir():
            try:
                yield Path(os.readlink(fd))
            except OSError:
                continue


def codex_file(pid):
    root = (Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')/'sessions').resolve()
    found = {p.resolve() for p in open_paths(pid) if p.match('rollout-*.jsonl') and p.resolve().is_relative_to(root)}
    return found.pop() if len(found) == 1 else None


def opencode_model(ref):
    """A model as OpenCode records it ({providerID, id or modelID}), named so the sidebar can tell
    its maker. A gateway path such as `anthropic/claude-x` keeps its last part; a model served by a
    Lumo provider says so (`lumo/openai/auto`), since its own name may not."""
    ref = obj(ref)
    provider = ref.get('providerID') if isinstance(ref.get('providerID'), str) else ''
    name = model_id(ref.get('id', ref.get('modelID')))
    if not name:
        return None
    if 'lumo' in provider.lower():
        return name if name.startswith('lumo') else model_id('lumo/' + name)
    return name.rsplit('/', 1)[-1] or None


def opencode_current_model(cwd):
    """The model of OpenCode 2's newest top-level session in this folder: the one its TUI shows,
    unless several run there. It changes with the next message after a switch. Without a session
    there, the model OpenCode picked last, which a new TUI starts with."""
    try:
        import sqlite3
    except ImportError:  # a Python built without it
        sqlite3 = None
    db = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/'opencode/opencode.db'
    if sqlite3 and isinstance(cwd, str) and os.path.isabs(cwd) and db.is_file():
        try:
            con = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=1)
            try:
                row = con.execute(
                    'select id, model from session_v2 where directory in (?, ?) and parent_id is null'
                    ' and time_archived is null order by max(time_updated, coalesce(time_viewed, 0)) desc limit 1',
                    (cwd, os.path.realpath(cwd))).fetchone()
                if row:
                    model = opencode_model(json.loads(row[1])) if isinstance(row[1], str) else None
                    if not model:
                        last = con.execute("select data from session_message where session_id = ? and type = 'assistant'"
                                           ' order by seq desc limit 1', (row[0],)).fetchone()
                        model = opencode_model(json.loads(last[0]).get('model')) if last else None
                    if model:
                        return model
            finally:
                con.close()
        except (sqlite3.Error, ValueError, AttributeError, TypeError, OSError):
            pass
    recent = read(Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state')/'opencode/model.json').get('recent')
    return opencode_model(recent[0]) if isinstance(recent, list) and recent else None


def inspect_terminal(address, proxy, login=dict):
    """`login` gives the plan usage of the claude.ai login. It is asked only for its sessions."""
    if not TERM.fullmatch(address):
        return {}
    try:
        r = subprocess.run(['hc','get','--json',address], capture_output=True, timeout=2, check=True)
        t = json.loads(r.stdout)
        app = obj(t.get('status')).get('app')
        pid = obj(t.get('foreground')).get('pid')
        if t.get('state') != 'live' or type(pid) != int or pid <= 0:
            return {}
        if app == 'codex':
            path = codex_file(pid)
            return codex_tail(path) if path else {}
        if app == 'opencode':
            # Only the model, for the row's icon: OpenCode reports no quota here.
            model = opencode_current_model(obj(t.get('foreground')).get('cwd'))
            return {'model': model} if model else {}
        if app not in ('claude', 'claude-code'):
            return {}
        home = Path(os.getenv('CLAUDE_CONFIG_DIR') or Path.home()/'.claude')
        record = read(home/'sessions'/f'{pid}.json')
        sid = record.get('sessionId')
        if record.get('pid') != pid or not isinstance(sid, str) or not SID.fullmatch(sid):
            return {}
        if sys.platform.startswith('linux') and record.get('procStart'):
            # A PID registry file can survive its owner. Field 22 follows the (command) field.
            fields = Path(f'/proc/{pid}/stat').read_text(encoding='utf-8').rsplit(')', 1)[-1].split()
            if len(fields) < 20 or fields[19] != str(record['procStart']):
                return {}
        cached = read(state_dir()/'sessions'/f'{sid}.json')
        subscription = cached.get('billing_mode') != 'api'
        account = obj(proxy.get(str(cached.get('provider'))))
        plan = obj(login()) if subscription and cached.get('provider') == 'anthropic' else {}
        if subscription and not (cached.get('h') or cached.get('w')):
            # An account's reading only fills in for a subscription session that reported no quota:
            # the proxy's account where one is mapped, else the login's own plan.
            cached.update(account or plan)
        elif cached.get('w') and obj(plan.get('w')).get('scoped'):
            # A session reports its windows, but not its model's own weekly limit. The plan has it.
            cached['w'] = {**cached['w'], 'scoped': plan['w']['scoped']}
        result = {k:cached[k] for k in ('ctx','h','w','cache') if k in cached}
        transcript = claude_transcript(home, sid)
        life = claude_cache_life(transcript, time.time()) if transcript else None
        # The status line follows a /model switch at once; the transcript only at the next request.
        model = model_id(cached.get('model')) or (life or {}).pop('model', None)
        if life:
            life.pop('model', None)
            result['cache'] = {**obj(result.get('cache')), **life}
        if model:
            result['model'] = model
        # The sidebar shows the cost for a session without a quota: its own, a mapped account's or
        # the login's. None until the status line has reported an amount.
        result['cost'] = number(cached.get('cost'))
        return result
    except (ValueError, OSError, subprocess.SubprocessError):
        return {}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version='herdr-status-usage ' + version())
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('read').add_argument('terminal', nargs='+')
    sub.add_parser('statusline').add_argument('--original', default='')
    sub.add_parser('quota', help='print the account quota read from CLIProxyAPI and from the claude.ai login')
    args = p.parse_args()
    if args.action == 'statusline':
        return statusline(args.original)
    config = read(config_dir()/'config.json')
    if args.action == 'quota':
        try:
            found = cliproxy_quota(config)
            if config.get('claude_usage') is True:
                found['claude_usage'] = claude_usage(config, time.time(), ask=True)
            print(json.dumps(found, allow_nan=False))
        except (OSError, ValueError) as e:
            return f'herdr-status-usage: {e}'
        return 0
    proxy = {'openai': read_proxy(config)}
    try:
        proxy.update(cliproxy_quota(config))
    except (OSError, ValueError):
        pass  # Without the proxy its quota is unknown. Each session's own metrics still show.
    login = functools.cache(lambda: claude_usage(config, time.time()))
    print(json.dumps({t:inspect_terminal(t, proxy, login) for t in args.terminal if TERM.fullmatch(t)}, allow_nan=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
