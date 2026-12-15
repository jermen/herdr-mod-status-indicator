import contextlib
import datetime
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result

u = module(ROOT/'host/usage.py')
installer = module(ROOT/'install.py')

# As CLIProxyAPI 8.0.77 lists them: response headers last seen for each account.
CLAUDE = {'type':'claude', 'disabled':False, 'quota':{'observed_at':'2026-11-23T01:01:44.292662161+01:00', 'signals':{
    'Anthropic-Ratelimit-Unified-7d-Utilization':'0.26', 'Anthropic-Ratelimit-Unified-7d-Reset':'1795644000',
    'Anthropic-Ratelimit-Unified-7d_oi-Utilization':'0.48', 'Anthropic-Ratelimit-Unified-7d_oi-Reset':'1795644000',
    'Anthropic-Ratelimit-Unified-Representative-Claim':'seven_day', 'Anthropic-Ratelimit-Unified-Status':'allowed'}}}
CODEX = {'type':'codex', 'quota':{'observed_at':'2026-11-23T00:46:22.320204816+01:00', 'signals':{
    'X-Codex-Primary-Used-Percent':'56', 'X-Codex-Primary-Window-Minutes':'10080', 'X-Codex-Primary-Reset-At':'1795604619',
    'X-Codex-Secondary-Used-Percent':'0', 'X-Codex-Secondary-Window-Minutes':'0', 'X-Codex-Plan-Type':'example'}}}
SEEN = datetime.datetime(2026, 11, 23, 0, 1, 44, 292662, datetime.timezone.utc).timestamp()
WEEK = {'used':26.0, 'at':SEEN, 'reset':1795644000.0, 'scoped':[{'name':'Fable', 'used':48.0, 'reset':1795644000.0}]}
# The windows of a plan-usage answer, as api.anthropic.com gave them to a Max login on 2026-11-29:
# no five-hour window, the weekly one, and Fable's own weekly limit.
PLAN = {'five_hour':None, 'seven_day':{'utilization':28.0, 'resets_at':'2026-12-02T22:00:00.197237+00:00'},
        'seven_day_opus':None, 'seven_day_sonnet':None, 'extra_usage':None, 'limits':[
            {'kind':'weekly_all', 'group':'weekly', 'percent':28, 'severity':'normal',
             'resets_at':'2026-12-02T22:00:00.197237+00:00', 'scope':None, 'is_active':False},
            {'kind':'weekly_scoped', 'group':'weekly', 'percent':45, 'severity':'normal',
             'resets_at':'2026-12-02T22:00:00.197360+00:00',
             'scope':{'model':{'id':None, 'display_name':'Fable'}, 'surface':None}, 'is_active':True}]}
RESET = u.iso_epoch('2026-12-02T22:00:00.197237+00:00')
FABLE = {'name':'Fable', 'used':45, 'reset':u.iso_epoch('2026-12-02T22:00:00.197360+00:00')}


@contextlib.contextmanager
def management(accounts, key='k3y'):
    """A CLIProxyAPI management API that lists these accounts to the holder of this key."""
    requests = []
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get('Authorization')))
            allowed = requests[-1] == ('/v8/management/credentials', 'Bearer ' + key)
            body = json.dumps({'files':accounts} if allowed else {}).encode()
            self.send_response(200 if allowed else 401)
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *args): pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown(); server.server_close()


@contextlib.contextmanager
def plan_usage(token='t0ken'):
    """Anthropic's plan-usage endpoint, answering the holder of this login token. `served` changes
    what it answers: `answer`, `status`, and where a 3xx `status` points (`location`)."""
    requests, served = [], {'answer':PLAN, 'status':200, 'location':None}
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get('Authorization'), self.headers.get('anthropic-beta')))
            allowed = requests[-1][1] == 'Bearer ' + token
            body = json.dumps(served['answer'] if allowed else {}).encode()
            self.send_response(served['status'] if allowed else 401)
            if served['location']: self.send_header('Location', served['location'])
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *args): pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with patch.dict(os.environ, {'no_proxy':'127.0.0.1'}):
            yield f'http://127.0.0.1:{server.server_port}/api/oauth/usage?skip_spend=1', requests, served
    finally:
        server.shutdown(); server.server_close()


class Host(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='usage tests ')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.claude = self.home/'.claude'
        self.env = {'HOME':str(self.home), 'CLAUDE_CONFIG_DIR':str(self.claude),
                    'XDG_STATE_HOME':str(self.home/'state'), 'XDG_CONFIG_HOME':str(self.home/'config'),
                    'HC_TERMINAL_ID':'t1', 'HERDR_APP_HOME':str(self.home/'client'), 'HERDR_CLAUDE_BILLING':''}
        ctx = patch.dict(os.environ, self.env)
        ctx.start(); self.addCleanup(ctx.stop)

    def payload(self, **extra):
        return {'session_id':'s-1', 'model':{'id':'claude-sonnet'}, 'context_window':{'used_percentage':31.5},
                'cost':{'total_cost_usd':2.45}, **extra}

    def sample(self):
        return u.read(u.state_dir()/'sessions/s-1.json')

    def test_session_cost_is_kept_for_every_session_whoever_pays(self):
        with patch.dict(os.environ, {'ANTHROPIC_BASE_URL':'http://localhost:8317'}):
            u.capture(self.payload(), 10)  # a subscription behind a proxy: no quota reported
        self.assertEqual((self.sample()['cost'], self.sample()['ctx']), (2.45, 31.5))
        self.assertNotIn('billing_mode', self.sample())  # a missing quota is not evidence of API billing
        limits = {'five_hour':{'used_percentage':0},'seven_day':{'used_percentage':47,'resets_at':2000}}
        u.capture(self.payload(rate_limits=limits, cost={'total_cost_usd':3.5}), 20)
        s = self.sample()
        self.assertEqual((s['cost'], s['h']['used'], s['w']['reset']), (3.5, 0, 2000))
        u.capture(self.payload(model={'id':'gpt-example'}, cost={'total_cost_usd':0}), 30)  # across models; zero is an amount
        self.assertEqual(self.sample()['cost'], 0)
        # A status line without a usable amount is not a new observation.
        for missing in ({}, None, {'total_cost_usd':None}, {'total_cost_usd':-1}, {'total_cost_usd':'4'}, {'total_cost_usd':True}):
            u.capture(self.payload(cost={'total_cost_usd':4.25}), 40)
            u.capture(self.payload(cost=missing), 50)
            self.assertEqual(self.sample()['cost'], 4.25, missing)
        u.capture(self.payload(session_id='s-2', cost={}), 60)
        self.assertIsNone(u.read(u.state_dir()/'sessions/s-2.json')['cost'])  # nothing reported yet

    @patch.dict(os.environ, {'HERDR_CLAUDE_BILLING':'api'})
    def test_api_billing_is_an_explicit_mark_on_a_session_without_quota(self):
        u.capture(self.payload(), 10)
        self.assertEqual((self.sample()['cost'], self.sample()['billing_mode']), (2.45, 'api'))
        u.capture(self.payload(rate_limits={'five_hour':{'used_percentage':0},'seven_day':{'used_percentage':47,'resets_at':2000}}), 20)
        s = self.sample()
        self.assertEqual((s['ctx'],s['h']['used'],s['w']['reset']), (31.5,0,2000))
        self.assertNotIn('billing_mode', s)  # it reports a quota: a subscription after all
        u.capture(self.payload(), 30)
        self.assertNotIn('billing_mode', self.sample())
        u.capture(self.payload(model={'id':'gpt-example'}), 40)
        self.assertNotIn('billing_mode', self.sample())

    def test_no_paths_or_prompts_in_cache(self):
        u.capture(self.payload(transcript_path='/private/path', cwd='secret', unknown='secret'), 10)
        self.assertNotIn('secret',str(self.sample()))
        p = u.state_dir()/'sessions/s-1.json'
        self.assertEqual(p.stat().st_mode & 0o777,0o600)
        u.capture(self.payload(session_id='../outside'), 30)
        self.assertFalse((u.state_dir()/'outside.json').exists())

    def test_claude_cache_share_uses_all_request_input_not_output(self):
        counters = {'input_tokens':20,'cache_read_input_tokens':70,'cache_creation_input_tokens':10,'output_tokens':1000}
        def frame(values):
            u.capture(self.payload(context_window={'used_percentage':31,'current_usage':values}), 10)
            return self.sample().get('cache')
        self.assertEqual(frame(counters), {'read':70,'total':100,'written':10})
        self.assertEqual(frame({**counters,'cache_read_input_tokens':0}), {'read':0,'total':30,'written':10})
        self.assertIsNone(frame({'input_tokens':20}))  # no cache counter: do not reuse last request
        self.assertIsNone(frame({k:0 for k in counters}))
        self.assertIsNone(frame({**counters,'cache_creation_input_tokens':True}))

    def test_codex_cache_included_in_input_and_scoped_to_last_request(self):
        p = self.home/'log.jsonl'
        def append(usage):
            row = {'type':'event_msg','payload':{'type':'token_count','info':{'last_token_usage':usage,
                   'total_token_usage':{'input_tokens':5000,'cached_input_tokens':5000}, 'model_context_window':1000}}}
            with p.open('a') as f: f.write(json.dumps(row)+'\n')
        append({'total_tokens':230,'input_tokens':200,'cached_input_tokens':150,'cache_write_input_tokens':10})
        self.assertEqual(u.codex_tail(p)['cache'], {'total':200,'read':150,'written':10})
        # Codex reports no cache lifetime, only when its last request finished.
        timed = {'timestamp':'2026-10-01T00:00:00Z','type':'event_msg','payload':{'type':'token_count','info':{
                 'last_token_usage':{'total_tokens':230,'input_tokens':200,'cached_input_tokens':150}}}}
        q = self.home/'timed.jsonl'; q.write_text(json.dumps(timed)+'\n')
        self.assertEqual(u.codex_tail(q, now=u.iso_epoch('2026-10-01T00:02:00Z'))['cache'], {'total':200,'read':150,'idle':120})
        append({'total_tokens':200,'input_tokens':180})
        self.assertIsNone(u.codex_tail(p)['cache'])
        self.assertIsNone(u.request_cache({'input_tokens':30,'cached_input_tokens':31},claude=False))
        self.assertEqual(u.request_cache({'input_tokens':30,'cached_input_tokens':0},claude=False),{'total':30,'read':0})

    def transcript(self, *entries, sid='s-1'):
        path = self.claude/'projects/-home-example'/f'{sid}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(e)+'\n' for e in entries))
        return path

    @staticmethod
    def request(at, model='claude-opus-5-5', ttl=None, source='repl_main_thread'):
        value = {'type':'ephemeral', **({'ttl':ttl} if ttl else {})}
        return {'type':'api-request', 'timestamp':at, 'querySource':source, 'params':{'model':model},
                'cacheControl':[{'path':['system',0],'value':value}, {'path':['messages',3,'content',0],'value':value}]}

    @staticmethod
    def answer(five=0, hour=0, read=1000):
        return {'type':'assistant', 'message':{'usage':{'input_tokens':3, 'cache_read_input_tokens':read,
                'cache_creation_input_tokens':five+hour, 'cache_creation':{'ephemeral_5m_input_tokens':five,
                'ephemeral_1h_input_tokens':hour}}}}

    def test_claude_cache_life_from_the_last_request_start(self):
        start = u.iso_epoch('2026-11-23T21:00:00.000Z')
        user = {'type':'user', 'message':{'content':'the text "api-request" in a message'}}
        def life(*entries, at=start+100):
            found = u.claude_cache_life(self.transcript(*entries), at)
            return found and {k: v for k, v in found.items() if k != 'model'}
        # The response says which lifetime the API applied, also against the markers.
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z'), self.answer(five=10)), {'idle':100,'ttl':300,'left':200})
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z'), self.answer(hour=10)), {'idle':100,'ttl':3600,'left':3500})
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z', ttl='1h'), self.answer(five=10, hour=10))['ttl'], 300)
        # Nothing written, or no answer yet: the markers say. A read restarts the timer too.
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z', ttl='1h'), self.answer()), {'idle':100,'ttl':3600,'left':3500})
        self.assertEqual(life(self.answer(five=9), self.request('2026-11-23T21:00:00.000Z'), user), {'idle':100,'ttl':300,'left':200})
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z'), self.answer(five=1), at=start+400)['left'], -100)  # expired
        # A side request and its answer don't restart the conversation's cache.
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z', ttl='1h'), self.answer(hour=5),
                              self.request('2026-11-23T21:01:00.000Z', source='classifier'), self.answer(five=7)),
                         {'idle':100,'ttl':3600,'left':3500})
        # Another provider behind a proxy reports no lifetime, whatever the markers asked for.
        self.assertEqual(life(self.request('2026-11-23T21:00:00.000Z', 'gpt-6.2-astra', ttl='1h'), self.answer()), {'idle':100})
        self.assertIsNone(life(self.answer(five=5), user))  # an older Claude Code without request entries
        self.assertEqual(u.claude_cache_life(self.transcript(self.request('2026-11-23T21:00:00.000Z', 'GPT-6.2-Astra')), start)['model'],
                         'gpt-6.2-astra')
        self.assertIsNone(life({**self.request('2026-11-23T21:00:00.000Z'), 'timestamp':'soon'}))

    def test_claude_cache_life_reads_further_back_only_when_needed(self):
        start = u.iso_epoch('2026-11-23T21:00:00.000Z')
        filler = {'type':'user', 'message':{'content':'x'*2000}}
        path = self.transcript(self.request('2026-11-23T21:00:00.000Z'), self.answer(five=10), *[filler]*20)
        self.assertEqual(u.claude_cache_life(path, start, budgets=(1000, 100000))['ttl'], 300)
        self.assertIsNone(u.claude_cache_life(path, start, budgets=(1000, 5000)))
        with path.open('a') as f: f.write('{"type":"api-requ')  # a record still being written
        self.assertEqual(u.claude_cache_life(path, start, budgets=(1000, 100000))['ttl'], 300)

    def test_read_adds_the_cache_lifetime_to_the_counters(self):
        u.capture(self.payload(context_window={'used_percentage':31,'current_usage':
                  {'input_tokens':20,'cache_read_input_tokens':70,'cache_creation_input_tokens':10}}), 10)
        pid = os.getpid()
        u.atomic(self.claude/f'sessions/{pid}.json', {'pid':pid,'sessionId':'s-1'})
        terminal = {'state':'live','status':{'app':'claude-code'},'foreground':{'pid':pid}}
        with patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))):
            self.assertEqual(u.inspect_terminal('t1', {})['cache'], {'read':70,'total':100,'written':10})
            self.transcript(self.request('2026-11-23T21:00:00.000Z'), self.answer(five=10))
            self.transcript(self.request('2026-11-23T21:00:00.000Z'), self.answer(hour=10), sid='s-2')  # another session
            with patch.object(u.time, 'time', return_value=u.iso_epoch('2026-11-23T21:01:00.000Z')):
                self.assertEqual(u.inspect_terminal('t1', {})['cache'],
                                 {'read':70,'total':100,'written':10,'idle':60,'ttl':300,'left':240})

    def test_model_from_the_status_line_else_the_last_request(self):
        pid = os.getpid()
        u.atomic(self.claude/f'sessions/{pid}.json', {'pid':pid,'sessionId':'s-1'})
        terminal = {'state':'live','status':{'app':'claude-code'},'foreground':{'pid':pid}}
        self.transcript(self.request('2026-11-23T21:00:00.000Z', 'gpt-6.2-astra'), self.answer())
        with patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))):
            u.capture(self.payload(model={'id':'claude-fable-5-2'}), 10)  # switched with /model, no request yet
            self.assertEqual(u.inspect_terminal('t1', {})['model'], 'claude-fable-5-2')
            self.assertNotIn('model', u.inspect_terminal('t1', {})['cache'])
            u.atomic(u.state_dir()/'sessions/s-1.json', {'ctx':5})  # captured before this release
            self.assertEqual(u.inspect_terminal('t1', {})['model'], 'gpt-6.2-astra')
        for odd in [None, 5, '', ' ', 'x'*81, 'claude opus', '<script>', '../etc', 'a\x1b[2J']:
            self.assertIsNone(u.model_id(odd), odd)
        self.assertEqual(u.model_id(' Claude-Opus-5-5 '), 'claude-opus-5-5')

    def test_codex_model_from_its_newest_turn(self):
        p = self.home/'rollout-model.jsonl'
        rows = [{'type':'turn_context','payload':{'model':'gpt-6-astra'}},
                {'type':'event_msg','payload':{'type':'token_count','info':{'last_token_usage':{'total_tokens':5},'model_context_window':100}}},
                {'type':'turn_context','payload':{'model':'GPT-6.2-Astra'}},
                {'type':'event_msg','payload':{'type':'token_count','info':{'last_token_usage':{'total_tokens':9},'model_context_window':100},
                 'rate_limits':{'secondary':{'used_percent':1,'window_minutes':10080}}}}]
        p.write_text(''.join(json.dumps(r)+'\n' for r in rows))
        result = u.codex_tail(p)
        self.assertEqual((result['model'], result['ctx']), ('gpt-6.2-astra', 9))
        p.write_text(''.join(json.dumps(r)+'\n' for r in rows[1:2]))
        self.assertNotIn('model', u.codex_tail(p))

    def test_opencode_model_names_say_who_made_them(self):
        cases = [({'providerID':'lumo','id':'lumo-thinking'}, 'lumo-thinking'),
                 ({'providerID':'lumo','id':'openai/auto'}, 'lumo/openai/auto'),  # a Lumo gateway's own name
                 ({'providerID':'Proton-Lumo','id':'Auto'}, 'lumo/auto'),
                 ({'providerID':'openrouter','id':'anthropic/claude-sonnet-5-5'}, 'claude-sonnet-5-5'),
                 ({'providerID':'zz','modelID':'GPT-6.2'}, 'gpt-6.2'),  # as model.json names it
                 ({'id':'kimi-k3'}, 'kimi-k3'),
                 ({'providerID':'x','id':'a/'}, None), ({'providerID':'lumo','id':'bad name'}, None),
                 ({'providerID':'lumo','id':5}, None), ({}, None), (None, None), ('lumo', None)]
        for ref, expected in cases:
            self.assertEqual(u.opencode_model(ref), expected, ref)

    def opencode_db(self, sessions, messages=()):
        """OpenCode 2.4.4's session tables, with the columns the helper reads."""
        import sqlite3
        db = self.home/'data/opencode/opencode.db'
        db.parent.mkdir(parents=True, exist_ok=True)
        db.unlink(missing_ok=True)
        con = sqlite3.connect(db)
        con.execute('create table session_v2 (id text primary key, directory text not null, parent_id text,'
                    ' time_archived integer, time_updated integer not null, time_viewed integer, model text)')
        con.execute('create table session_message (id text primary key, session_id text not null,'
                    ' type text not null, seq integer not null, data text not null)')
        for s in sessions:
            s = {'parent_id':None, 'time_archived':None, 'time_viewed':None, 'model':None, **s}
            con.execute('insert into session_v2 values (?,?,?,?,?,?,?)', (s['id'], s['directory'], s['parent_id'],
                        s['time_archived'], s['time_updated'], s['time_viewed'], s['model'] and json.dumps(s['model'])))
        for i, (sid, kind, seq, data) in enumerate(messages):
            con.execute('insert into session_message values (?,?,?,?,?)', (f'm{i}', sid, kind, seq, json.dumps(data)))
        con.commit(); con.close()
        return db

    def test_opencode_model_of_the_newest_session_in_its_folder(self):
        work = str(self.home/'work'); os.makedirs(work); os.symlink(work, self.home/'link')
        lumo = {'providerID':'lumo','id':'lumo-thinking'}
        recent = self.home/'state/opencode/model.json'
        with patch.dict(os.environ, {'XDG_DATA_HOME':str(self.home/'data')}):
            self.assertIsNone(u.opencode_current_model(work))  # no OpenCode here at all
            u.atomic(recent, {'recent':[{'providerID':'zz','modelID':'claude-sonnet-5-5'}, lumo]})
            self.assertEqual(u.opencode_current_model(work), 'claude-sonnet-5-5')  # what a new TUI starts with
            sessions = [
                {'id':'old', 'directory':work, 'time_updated':10, 'model':{'providerID':'zz','id':'claude-sonnet-5-5'}},
                {'id':'seen', 'directory':work, 'time_updated':20, 'time_viewed':50, 'model':lumo},
                {'id':'sent', 'directory':work, 'time_updated':40, 'model':{'providerID':'openai','id':'gpt-6.2'}},
                {'id':'child', 'directory':work, 'parent_id':'seen', 'time_updated':90, 'model':{'id':'kimi-k3'}},
                {'id':'gone', 'directory':work, 'time_updated':95, 'time_archived':96, 'model':{'id':'grok-5'}},
                {'id':'other', 'directory':str(self.home), 'time_updated':99, 'model':{'id':'gemini-4'}}]
            self.opencode_db(sessions)
            self.assertEqual(u.opencode_current_model(work), 'lumo-thinking')  # looked at last
            self.assertEqual(u.opencode_current_model(str(self.home/'link')), 'lumo-thinking')
            self.assertEqual(u.opencode_current_model(str(self.home)), 'gemini-4')
            self.assertEqual(u.opencode_current_model(str(self.home/'elsewhere')), 'claude-sonnet-5-5')
            for odd in ('work', '', None, 5):
                self.assertEqual(u.opencode_current_model(odd), 'claude-sonnet-5-5', odd)
            # A session without a model of its own: its newest answer's.
            self.opencode_db([{'id':'s', 'directory':work, 'time_updated':10}], [
                ('s', 'assistant', 1, {'model':{'providerID':'zz','id':'gpt-6.2'}}), ('s', 'user', 3, {'text':'hi'}),
                ('s', 'assistant', 2, {'model':lumo}), ('x', 'assistant', 9, {'model':{'id':'grok-5'}})])
            self.assertEqual(u.opencode_current_model(work), 'lumo-thinking')
            self.opencode_db([{'id':'s', 'directory':work, 'time_updated':10}], [('s', 'assistant', 1, ['odd'])])
            self.assertEqual(u.opencode_current_model(work), 'claude-sonnet-5-5')
            (self.home/'data/opencode/opencode.db').write_text('not a database')
            self.assertEqual(u.opencode_current_model(work), 'claude-sonnet-5-5')
            u.atomic(recent, {'recent':'lumo'})
            self.assertIsNone(u.opencode_current_model(work))

    def test_read_gives_an_opencode_row_its_model_only(self):
        work = str(self.home/'work'); os.makedirs(work)
        terminal = {'state':'live','status':{'app':'opencode'},'foreground':{'pid':os.getpid(),'cwd':work}}
        with patch.dict(os.environ, {'XDG_DATA_HOME':str(self.home/'data')}), \
             patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))):
            self.assertEqual(u.inspect_terminal('t1', {}), {})
            self.opencode_db([{'id':'s', 'directory':work, 'time_updated':1, 'model':{'providerID':'lumo','id':'auto'}}])
            self.assertEqual(u.inspect_terminal('t1', {}), {'model':'lumo/auto'})

    def test_invalid_numbers_are_unknown(self):
        for value in [None, -1, 101, True, float('nan'), '0']:
            self.assertIsNone(u.percent(value))

    def test_exact_session_not_terminal_or_folder(self):
        u.capture(self.payload(),10)
        pid = os.getpid()
        path = self.claude/f'sessions/{pid}.json'
        u.atomic(path, {'pid':pid,'sessionId':'different'})
        terminal = {'state':'live','status':{'app':'claude-code'},'foreground':{'pid':pid}}
        with patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))) as run:
            self.assertEqual(u.inspect_terminal('t1', {}), {'cost':None})  # its own session: nothing reported yet
            u.atomic(path, {'pid':pid,'sessionId':'s-1'})
            self.assertEqual(u.inspect_terminal('t1', {})['ctx'], 31.5)
            if sys.platform.startswith('linux'):
                u.atomic(path, {'pid':pid,'sessionId':'s-1','procStart':'-1'})
                self.assertEqual(u.inspect_terminal('t1', {}), {})
            run.reset_mock()
            self.assertEqual(u.inspect_terminal('other/t1',{}), {})
            run.assert_not_called()

    def test_read_reports_cost_with_whatever_quota_applies_without_mixing_accounts(self):
        pid = os.getpid()
        u.atomic(self.claude/f'sessions/{pid}.json', {'pid':pid,'sessionId':'s-1'})
        path = u.state_dir()/'sessions/s-1.json'
        proxy = {'w':{'used':31,'at':100,'reset':1000}}
        terminal = {'state':'live','status':{'app':'claude-code'},'foreground':{'pid':pid}}
        with patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))):
            def check(cache):
                u.atomic(path, cache)
                return u.inspect_terminal('t1', {'openai':proxy, 'anthropic':{'w':WEEK}})
            old = {'provider':'anthropic','ctx':24,'cost':2.45}
            paid = {'ctx':24,'cost':2.45}
            self.assertEqual(check(old), {**paid,'w':WEEK})  # a subscription: its mapped account's quota
            self.assertEqual(check({**old,'billing_mode':'api'}), paid)  # API-billed: no account's quota
            self.assertEqual(check({**old,'h':{'used':0}}), {**paid,'h':{'used':0}})  # its own reading
            self.assertEqual(check({**old,'provider':'openai'}), {**paid,**proxy})
            self.assertEqual(check({**old,'provider':'unknown'}), paid)
            self.assertEqual(check({**old,'provider':['anthropic']}), paid)
            # No amount yet, or one that isn't a number: null, with any quota as before.
            self.assertEqual(check({'provider':'anthropic','ctx':24}), {'ctx':24,'w':WEEK,'cost':None})
            for odd in (-1, '2.45', True, None, [2.45]):
                self.assertIsNone(check({'provider':'unknown','ctx':24,'cost':odd})['cost'], odd)

    def test_proxy_matches_only_pinned_account_and_observation(self):
        def item(acct, val, at):
            return {'current': {'limits_scope':'account','quota_account':acct,'limits_provider':'openai',
                    'limits_source':'openai_codex','metric_observed_at':{'limits':at},
                    'context':{'used_percent':99}, 'limits':[{'used_percent':val,'window_minutes':10080,'resets_at':1200}]}}
        path=self.home/'legacy.json'; a='a'*64; b='b'*64
        u.atomic(path,{'schema_version':1,'sessions':[item(a,30,33),item(b,90,55),item(a,10,22)]})
        with self.assertRaises(ValueError): installer.configure_proxy(self.home,path)
        cfg={'legacy_snapshot':str(path),'openai_quota_account':a}
        self.assertEqual(u.read_proxy(cfg), {'w':{'used':30,'reset':1200,'at':33}})
        self.assertEqual(u.read_proxy({'legacy_snapshot':str(path)}), {})
        u.atomic(path,{'schema_version':1,'sessions':[item(a,30,33)]})
        self.assertEqual(u.read(installer.configure_proxy(self.home,path)),cfg)

    def cliproxy(self, url, providers=('anthropic','openai')):
        key = self.home/'management.key'
        key.write_text('k3y\n')
        return {'url':url, 'key_file':str(key), 'providers':list(providers)}

    def test_cliproxy_reads_one_account_per_provider_from_the_proxy_alone(self):
        accounts = [CLAUDE, CODEX, {**CLAUDE, 'disabled':True, 'quota':{}}]
        with management(accounts) as (url, requests), patch.dict(os.environ, {'http_proxy':'http://192.0.2.1:9'}):
            cfg = {'cliproxy':self.cliproxy(url)}
            self.assertEqual(u.cliproxy_quota(cfg), {'anthropic':{'w':WEEK}, 'openai':{'w':{
                'used':56.0, 'reset':1795604619.0,
                'at':datetime.datetime(2026, 11, 22, 23, 46, 22, 320204, datetime.timezone.utc).timestamp()}}})
            self.assertEqual(requests, [('/v8/management/credentials','Bearer k3y')])
            accounts.append({**CLAUDE, 'quota':{}})  # a second enabled account: whose quota is it?
            self.assertEqual(list(u.cliproxy_quota(cfg)), ['openai'])
            del accounts[:]
            self.assertEqual(u.cliproxy_quota(cfg), {})
            (self.home/'management.key').write_text('other')
            with self.assertRaises(OSError) as refused: u.cliproxy_quota(cfg)
            refused.exception.close()
            self.assertEqual(u.cliproxy_quota({}), {})
            self.assertEqual(len(requests), 4)

    def test_cliproxy_windows_over_limit_unknown_and_undated(self):
        def read(**signals):
            headers = {f'anthropic-ratelimit-unified-{k.replace("__","-")}':v for k, v in signals.items()}
            return u.claude_signals(headers, None)
        self.assertEqual(read(**{'5h__utilization':'1.07', '5h__reset':'2000', '7d__utilization':'0'}),
                         {'h':{'used':100,'at':None,'reset':2000.0}, 'w':{'used':0.0,'at':None,'reset':None}})
        self.assertEqual(read(**{'7d__utilization':'soon', '7d_oi__utilization':'0.5', '5h__utilization':0.5}), {})
        self.assertEqual(read(**{'7d__utilization':'0.07'})['w']['used'], 7.0)
        self.assertEqual(u.codex_signals({'x-codex-primary-used-percent':'12', 'x-codex-primary-window-minutes':'300',
                                          'x-codex-secondary-used-percent':'101', 'x-codex-secondary-window-minutes':'10080'}, 5),
                         {'h':{'used':12.0,'reset':None,'at':5}, 'w':None})
        self.assertIsNone(u.iso_epoch('yesterday'))

    def test_cliproxy_key_stays_on_this_machine_and_bad_settings_are_refused(self):
        with management([CLAUDE]) as (url, requests):
            good = self.cliproxy(url, ['anthropic'])
            for change in ({'url':'http://192.0.2.1:8317'}, {'url':'file:///etc'}, {'providers':['claude']},
                           {'providers':'anthropic'}, {'key_file':None}):
                with self.assertRaises(ValueError): u.cliproxy_quota({'cliproxy':{**good, **change}})
            (self.home/'management.key').write_text('\n')
            with self.assertRaises(ValueError): u.cliproxy_quota({'cliproxy':good})
            self.assertEqual(requests, [])

    def test_read_shows_sessions_when_the_proxy_is_unreachable(self):
        u.atomic(u.config_dir()/'config.json', {'cliproxy':self.cliproxy('http://127.0.0.1:1')})
        for action, expected in (('read', {'t1':{'openai':{}}}), ('quota', None)):
            out = io.StringIO()
            with patch.object(sys,'argv',['usage',action]+['t1']*(action=='read')), contextlib.redirect_stdout(out), \
                    patch.object(u,'inspect_terminal',side_effect=lambda terminal, proxy, login: proxy):
                code = u.main()
            if expected: self.assertEqual((code, json.loads(out.getvalue())), (0, expected))
            else: self.assertIn('herdr-status-usage: ', code)

    def test_cliproxy_setup_checks_the_proxy_and_keeps_other_settings(self):
        config = u.config_dir()/'config.json'
        u.atomic(config, {'legacy_snapshot':'/kept'})
        with management([CLAUDE]) as (url, _):
            key = Path(self.cliproxy(url)['key_file'])
            with self.assertRaises(ValueError): installer.configure_cliproxy(self.home, key, url, ['anthropic','openai'])
            self.assertEqual(u.read(config), {'legacy_snapshot':'/kept'})
            self.assertEqual(installer.configure_cliproxy(self.home, key, url, ['anthropic']), config)
            installer.configure_cliproxy(self.home, key, url, ['anthropic'])
            self.assertEqual(u.read(config), {'legacy_snapshot':'/kept', 'cliproxy':self.cliproxy(url, ['anthropic'])})
            self.assertEqual(u.cliproxy_quota(u.read(config)), {'anthropic':{'w':WEEK}})
        with management([CLAUDE]) as (url, _):  # another port
            with self.assertRaises(ValueError): installer.configure_cliproxy(self.home, key, url, ['anthropic'])

    def login(self, token='t0ken', expires=4102444800):
        """The claude.ai login as Claude Code stores it; by default one that is good until 2100."""
        u.atomic(self.claude/'.credentials.json', {'claudeAiOauth':{
            'accessToken':token, 'refreshToken':'r3fresh', 'expiresAt':expires*1000, 'subscriptionType':'max'}})

    def test_plan_usage_gives_the_windows_and_each_models_own_weekly_limit(self):
        week = {'used':28.0, 'reset':RESET, 'at':5}
        self.assertEqual(u.usage_windows(PLAN, 5), {'w':{**week, 'scoped':[{**FABLE, 'at':5}]}})
        both = u.usage_windows({**PLAN, 'five_hour':{'utilization':107, 'resets_at':'2026-11-29T20:00:00Z'}}, 5)
        self.assertEqual(both['h'], {'used':100, 'reset':u.iso_epoch('2026-11-29T20:00:00Z'), 'at':5})  # over the allowance
        fable = PLAN['limits'][1]
        odd = [{**fable, 'kind':'weekly_all'}, {**fable, 'percent':'45'}, {**fable, 'percent':None}, {**fable, 'scope':None},
               {**fable, 'scope':{'surface':'cowork'}}, {**fable, 'scope':{'model':{'display_name':'<b>Fable</b>'}}},
               {**fable, 'scope':{'model':{'display_name':'x'*33}}}, {**fable, 'scope':{'model':{'display_name':5}}}, None, 5]
        self.assertEqual(u.usage_windows({**PLAN, 'limits':odd}, 5), {'w':week})
        self.assertEqual(u.usage_windows({**PLAN, 'limits':'weekly'}, 5), {'w':week})
        self.assertEqual(u.usage_windows({**PLAN, 'seven_day':None}, 5), {})  # no weekly window to hold a model's limit
        self.assertEqual(u.usage_windows({'seven_day':{'utilization':True}, 'five_hour':'soon'}, 5), {})

    def test_plan_usage_is_off_unless_opted_in(self):
        self.login()
        with plan_usage() as (url, requests, _), patch.object(u, 'USAGE_URL', url):
            for config in ({}, {'claude_usage':False}, {'claude_usage':'yes'}, {'claude_usage':1}, {'claude_usage':{}}):
                self.assertEqual(u.claude_usage(config, 1000, ask=True), {})
            self.assertEqual(requests, [])
        self.assertFalse((u.state_dir()/'claude-usage.json').exists())

    def test_plan_usage_asks_anthropic_at_most_every_five_minutes_with_the_stored_login(self):
        self.login()
        config, cache = {'claude_usage':True}, u.state_dir()/'claude-usage.json'
        with plan_usage() as (url, requests, served), patch.object(u, 'USAGE_URL', url):
            first = u.claude_usage(config, 1000)
            self.assertEqual(first, {'w':{'used':28.0, 'reset':RESET, 'at':1000, 'scoped':[{**FABLE, 'at':1000}]}})
            self.assertEqual(requests, [('/api/oauth/usage?skip_spend=1', 'Bearer t0ken', 'oauth-2025-04-20')])
            served['answer'] = {**PLAN, 'seven_day':{'utilization':30}}
            self.assertEqual(u.claude_usage(config, 1299), first)  # the last reading, not another request
            self.assertEqual(u.claude_usage(config, 999), first)   # nor when the clock stepped back a little
            self.assertEqual(len(requests), 1)
            self.assertEqual(u.claude_usage(config, 1300)['w']['used'], 30)
            # A failure keeps the last reading, with the time it was read, and isn't retried at once.
            served['status'] = 500
            kept = u.claude_usage(config, 1600)
            self.assertEqual((kept['w']['used'], kept['w']['at'], len(requests)), (30, 1300, 3))
            self.assertEqual((u.claude_usage(config, 1700), len(requests)), (kept, 3))
            with self.assertRaises(OSError) as failed: u.claude_usage(config, 1700, ask=True)  # asked for: says why
            failed.exception.close()
            self.assertEqual(len(requests), 4)
            # Only the reading is kept: not the token, and not for other users.
            self.assertEqual(u.read(cache), {'asked':1700, 'reading':kept})
            self.assertEqual(cache.stat().st_mode & 0o777, 0o600)
            for secret in ('t0ken', 'r3fresh'):
                self.assertNotIn(secret, cache.read_text())

    def test_plan_usage_never_renews_or_guesses_a_login(self):
        config = {'claude_usage':True}
        with plan_usage() as (url, requests, _), patch.object(u, 'USAGE_URL', url):
            with self.assertRaisesRegex(ValueError, 'no claude.ai login'): u.claude_usage(config, 1000, ask=True)
            self.login(expires=999)
            with self.assertRaisesRegex(ValueError, 'expired'): u.claude_usage(config, 1000, ask=True)
            self.assertEqual(u.claude_usage(config, 2000), {})
            for token in ('', 'two\nlines', None):
                self.login(token=token)
                with self.assertRaises(ValueError): u.claude_usage(config, 3000, ask=True)
            self.assertEqual(requests, [])
            self.login(token='another')  # a login the endpoint refuses
            with self.assertRaises(OSError) as refused: u.claude_usage(config, 4000, ask=True)
            refused.exception.close()
            self.assertEqual(requests, [('/api/oauth/usage?skip_spend=1', 'Bearer another', 'oauth-2025-04-20')])
        self.assertEqual(json.loads((self.claude/'.credentials.json').read_text())['claudeAiOauth']['refreshToken'], 'r3fresh')

    def test_the_login_token_does_not_follow_a_redirect(self):
        self.login()
        with plan_usage() as (elsewhere, seen, _), plan_usage() as (url, requests, served), patch.object(u, 'USAGE_URL', url):
            served.update(status=302, location=elsewhere)
            with self.assertRaises(OSError) as refused: u.claude_usage({'claude_usage':True}, 1000, ask=True)
            refused.exception.close()
            self.assertEqual(u.claude_usage({'claude_usage':True}, 2000), {})
            self.assertEqual((len(requests), seen), (2, []))

    def test_read_adds_a_models_limit_from_the_plan_and_fills_in_a_session_without_quota(self):
        pid = os.getpid()
        u.atomic(self.claude/f'sessions/{pid}.json', {'pid':pid,'sessionId':'s-1'})
        path = u.state_dir()/'sessions/s-1.json'
        fable = [{**FABLE, 'at':150}]
        plan, own, asked = {'w':{'used':28,'reset':2000,'at':150,'scoped':fable}}, {'used':26,'reset':2000,'at':100}, []
        def login():
            asked.append(1)
            return plan
        terminal = {'state':'live','status':{'app':'claude-code'},'foreground':{'pid':pid}}
        with patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(terminal))):
            def check(cache, proxy={}):
                u.atomic(path, {'ctx':24, **cache})
                found = u.inspect_terminal('t1', proxy, login)
                self.assertEqual(found.pop('cost'), cache.get('cost'))  # reported either way
                return found
            claude = {'provider':'anthropic'}
            self.assertEqual(check({**claude,'w':own}), {'ctx':24,'w':{**own,'scoped':fable}})  # its own window, the plan's limit
            self.assertEqual(check(claude), {'ctx':24,'w':plan['w']})  # no quota of its own yet
            self.assertEqual(check(claude, {'anthropic':{'w':WEEK}}), {'ctx':24,'w':WEEK})  # a mapped proxy account comes first
            self.assertEqual(check({**claude,'h':{'used':3}}), {'ctx':24,'h':{'used':3}})  # no weekly window to hold it
            self.assertEqual(len(asked), 4)
            self.assertEqual(check({**claude,'billing_mode':'api','cost':2.45}), {'ctx':24})
            self.assertEqual(check({'provider':'openai'}, {'openai':{'w':own}}), {'ctx':24,'w':own})
            for other in ({'provider':'unknown'}, {'provider':['anthropic']}, {}):
                self.assertEqual(check(other), {'ctx':24})
            self.assertEqual(len(asked), 4, 'asked only for subscription sessions on an Anthropic model')
            plan = {'w':{'used':28}}  # a plan without any model limit changes nothing
            self.assertEqual(check({**claude,'w':own}), {'ctx':24,'w':own})
            self.assertEqual(u.inspect_terminal('t1', {}), {'ctx':24,'w':own,'cost':None})  # and without the option, as before

    def test_read_asks_for_the_plan_once_and_only_when_a_session_needs_it(self):
        u.atomic(u.config_dir()/'config.json', {'claude_usage':True})
        calls = []
        def usage(config, now):
            calls.append(config)
            return {'w':{'used':1}}
        for needs, expected in ((('t1','t3'), 1), ((), 0)):
            out = io.StringIO()
            with patch.object(sys,'argv',['usage','read','t1','t2','t3']), contextlib.redirect_stdout(out), \
                    patch.object(u,'claude_usage',side_effect=usage), \
                    patch.object(u,'inspect_terminal',side_effect=lambda terminal, proxy, login: login() if terminal in needs else {}):
                self.assertEqual(u.main(), 0)
            self.assertEqual(json.loads(out.getvalue()), {t:({'w':{'used':1}} if t in needs else {}) for t in ('t1','t2','t3')})
            self.assertEqual(calls, [{'claude_usage':True}]*expected)
            calls.clear()

    def test_quota_prints_the_plan_usage_or_why_it_cant(self):
        u.atomic(u.config_dir()/'config.json', {'claude_usage':True})
        with plan_usage() as (url, _, _), patch.object(u, 'USAGE_URL', url), patch.object(sys,'argv',['usage','quota']):
            self.assertIn('no claude.ai login', u.main())
            self.login()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), patch.object(u.time, 'time', return_value=1000):
                self.assertEqual(u.main(), 0)
            self.assertEqual(json.loads(out.getvalue()), {'claude_usage':{'w':{
                'used':28.0, 'reset':RESET, 'at':1000, 'scoped':[{**FABLE, 'at':1000}]}}})

    def test_claude_usage_setup_asks_first_and_keeps_other_settings(self):
        config = u.config_dir()/'config.json'
        u.atomic(config, {'legacy_snapshot':'/kept'})
        with plan_usage() as (url, requests, served), patch.object(u, 'USAGE_URL', url), \
                patch.object(installer.runpy, 'run_path', return_value={'claude_usage':u.claude_usage}):
            with self.assertRaisesRegex(ValueError, 'no claude.ai login'): installer.configure_claude_usage(self.home)
            self.login()
            served['answer'] = {'five_hour':None, 'seven_day':None}
            with self.assertRaisesRegex(ValueError, 'no plan usage'): installer.configure_claude_usage(self.home)
            self.assertEqual(u.read(config), {'legacy_snapshot':'/kept'})
            served['answer'] = PLAN
            self.assertEqual(installer.configure_claude_usage(self.home), config)
            self.assertEqual(u.read(config), {'legacy_snapshot':'/kept', 'claude_usage':True})
            self.assertEqual(len(requests), 2)

    def test_codex_tail_uses_current_not_cumulative_tokens(self):
        ts='2026-10-01T00:00:00Z'
        def event(info=None, limits=None):
            return json.dumps({'timestamp':ts,'type':'event_msg','payload':{'type':'token_count','info':info,'rate_limits':limits}}).encode()+b'\n'
        p=self.home/'rollout-sample.jsonl'
        p.write_bytes(b'x'*2000+b'\n'+event(limits={'secondary':{'used_percent':0,'window_minutes':10080}})+
                      event({'last_token_usage':{'total_tokens':50},'model_context_window':200,'total_token_usage':{'total_tokens':9000}})+b'{"type":')
        result=u.codex_tail(p, 1000)
        self.assertEqual((result['w']['used'],result['ctx']), (0,25))
        self.assertNotIn('cost', result)  # Codex keeps its quota gauges
        self.assertIsNone(result['h'])
        self.assertIsNotNone(result['w']['at'])
        with p.open('ab') as f: f.write(b'\n'+event(limits={'primary':None,'secondary':None}))
        self.assertIsNone(u.codex_tail(p)['w'])

    def test_codex_discovery_requires_one_owned_rollout(self):
        root=self.home/'.codex/sessions'; p=root/'rollout-a.jsonl'; q=root/'rollout-b.jsonl'
        with patch.dict(os.environ, {'CODEX_HOME':str(root.parent)}):
            with patch.object(u,'open_paths',return_value=[p,p,self.home/'rollout-no.jsonl']):
                self.assertEqual(u.codex_file(10),p)
            with patch.object(u,'open_paths',return_value=[p,q]):
                self.assertIsNone(u.codex_file(10))

    def test_original_statusline_passthrough_restore_and_conflict(self):
        installer.install_host(self.home)
        script=self.home/'display.py'
        script.write_text('import sys;sys.stdout.buffer.write(sys.stdin.buffer.read());sys.exit(7)')
        original={'type':'command','command':shlex.join([sys.executable,str(script)]),'padding':2}
        cfg=self.claude/'settings.json'
        u.atomic(cfg,{'statusLine':original,'other':1})
        installer.claude_settings(self.home,False)
        installer.claude_settings(self.home,False)
        installed=u.read(cfg); line=installed['statusLine']; self.assertEqual(line['padding'],2)
        data=json.dumps(self.payload()).encode()
        r=subprocess.run(line['command'],shell=True,input=data,capture_output=True)
        self.assertEqual((r.stdout,r.returncode),(data,7))
        self.assertEqual(self.sample()['ctx'],31.5)
        u.atomic(cfg,{'statusLine':original,'other':2})
        with self.assertRaises(ValueError): installer.claude_settings(self.home,True)
        u.atomic(cfg,{'statusLine':line,'other':2})
        installer.claude_settings(self.home,True)
        self.assertEqual(u.read(cfg),{'statusLine':original,'other':2})

    def test_absent_statusline_and_non_herdr_no_capture(self):
        installer.install_host(self.home); installer.claude_settings(self.home,False)
        cfg=self.claude/'settings.json'; command=u.read(cfg)['statusLine']['command']
        env={**os.environ,'HC_TERMINAL_ID':''}
        subprocess.run(command,shell=True,input=json.dumps(self.payload()).encode(),env=env,check=True)
        self.assertEqual(self.sample(),{})
        installer.claude_settings(self.home,True)
        self.assertNotIn('statusLine',u.read(cfg))

    def test_upgrade_takes_over_only_an_earlier_copy_of_the_helper(self):
        self.assertIn('Nothing of this mod is installed', installer.upgrade(self.home)[0])
        link, other = self.home/'.local/bin/herdr-status-usage', self.home/'another tool/host/usage.py'
        link.parent.mkdir(parents=True)
        link.symlink_to(other)
        self.assertIn('left alone', installer.upgrade(self.home)[0])
        self.assertEqual(Path(os.readlink(link)), other)
        link.unlink(); link.symlink_to(self.home/'gone/herdr-mod-status-indicator/host/usage.py')  # even a removed copy
        self.assertIn('now runs', installer.upgrade(self.home)[0])
        self.assertEqual(link.resolve(), ROOT/'host/usage.py')
        self.assertEqual(installer.upgrade(self.home), [f'Host helper: current ({link})'])

    def test_upgrade_refreshes_the_agents_rows_through_the_checker(self):
        installer.install_client(self.home)
        view = self.home/'client/mods/agents-with-usage/main.js'
        view.parent.mkdir(); view.write_text('earlier')
        with patch.object(installer.shutil,'which',return_value=None), self.assertRaises(ValueError):
            installer.upgrade(self.home)
        calls = []
        def install_mod(app, checker):
            calls.append((app, checker)); view.write_text('this release')
        tabs = lambda app, checker: calls.append(('tabs', app, checker)) or 'Tabs: ...'
        with patch.object(installer.shutil,'which',return_value='/bin/herdr-app'), \
                patch.object(installer.runpy,'run_path',return_value={'install_mod':install_mod, 'upgrade_tabs':tabs}):
            self.assertEqual(installer.upgrade(self.home), ['Usage mod: current', 'Agents usage rows: updated', 'Tabs: ...'])
            self.assertEqual(installer.upgrade(self.home), ['Usage mod: current', 'Agents usage rows: current', 'Tabs: ...'])
            (self.home/'client/mods/status-indicator/main.js').write_text('// mine')
            self.assertEqual(installer.upgrade(self.home)[0], 'Usage mod: differs from this release; left alone')
        self.assertEqual(calls, [(self.home/'client', '/bin/herdr-app'), ('tabs', self.home/'client', '/bin/herdr-app')]*3)
        self.assertEqual((self.home/'client/mods/status-indicator/main.js').read_text(), '// mine')

    def test_install_does_not_clobber_mod(self):
        target=installer.install_client(self.home)
        self.assertEqual(installer.install_client(self.home),target)
        (target/'main.js').write_text('// mine')
        with self.assertRaises(ValueError): installer.install_client(self.home)
        self.assertEqual((target/'main.js').read_text(),'// mine')

    def test_install_updates_the_usage_mod_of_earlier_releases_only_as_they_shipped_it(self):
        source, fixtures = ROOT/'mods/status-indicator', ROOT/'tests/fixtures'
        mods = self.home/'client/mods'
        for earlier in ('2.6.0', '2.6.0-cost-patch', '2.10.0', '2.11.0'):
            target = mods/'status-indicator'
            target.mkdir(parents=True)
            for name in ('main.js', 'metrics.js'):
                shipped = fixtures/f'usage-mod-{earlier}'/name
                if not shipped.exists():  # unchanged since that release
                    (target/name).write_bytes((source/name).read_bytes())
                    continue
                (target/name).write_bytes(shipped.read_bytes())
                self.assertNotEqual((target/name).read_bytes(), (source/name).read_bytes(), name)
            (target/'mod.json').write_text('{"place":"left","size":268}')  # as the first installer docked it
            (target/'gpui-kit.d.ts').write_text('// written by the app')
            seen = []
            real = installer.os.replace
            def replace(a, b):
                seen.append(sorted(p.name for p in mods.iterdir()))  # what the app's watcher could see
                real(a, b)
            with patch.object(installer.os, 'replace', replace):
                self.assertEqual(installer.install_client(self.home), target)
            for name in ('main.js', 'metrics.js'):
                self.assertEqual((target/name).read_bytes(), (source/name).read_bytes(), (earlier, name))
                if (fixtures/f'usage-mod-{earlier}'/name).exists():  # replaced, not left as it was
                    self.assertEqual((target/name).stat().st_mode & 0o777, 0o644)
            self.assertEqual(json.loads((target/'mod.json').read_text()), {'place':'none'})
            self.assertEqual((target/'gpui-kit.d.ts').read_text(), '// written by the app')
            self.assertEqual(sorted(p.name for p in target.iterdir()), ['gpui-kit.d.ts', 'main.js', 'metrics.js', 'mod.json'])
            # Staged beside mods/, never as a new folder in it, and nothing left behind.
            self.assertTrue(seen and all(names == ['status-indicator'] for names in seen), seen)
            self.assertEqual(sorted(p.name for p in (self.home/'client').iterdir()), ['mods'])
            shutil.rmtree(target)

    def test_install_checks_every_file_before_it_writes_one(self):
        source, earlier = ROOT/'mods/status-indicator', ROOT/'tests/fixtures/usage-mod-2.6.0'
        target = self.home/'client/mods/status-indicator'
        def state(main, metrics, manifest='{"place":"none"}'):
            shutil.rmtree(target.parent, ignore_errors=True); target.mkdir(parents=True)
            (target/'main.js').write_bytes(main); (target/'metrics.js').write_bytes(metrics)
            (target/'mod.json').write_text(manifest)
            return {p.name: p.read_bytes() for p in target.iterdir()}
        old_main, old_metrics = (earlier/'main.js').read_bytes(), (earlier/'metrics.js').read_bytes()
        for files in ((old_main, b'// my metrics'),                        # the second file is edited
                      (old_main + b'\n', old_metrics),                     # a shipped file with one more byte
                      (old_main, old_metrics, '{"place":"right"}'),        # docked somewhere on purpose
                      ((source/'main.js').read_bytes(), b'')):
            before = state(*files)
            with self.assertRaisesRegex(ValueError, 'exists and differs'):
                installer.install_client(self.home)
            self.assertEqual({p.name: p.read_bytes() for p in target.iterdir()}, before, files[1:])
        state(old_main, old_metrics); (target/'metrics.js').unlink()
        with self.assertRaises(ValueError): installer.install_client(self.home)
        self.assertEqual((target/'main.js').read_bytes(), old_main)
        state(old_main, old_metrics)
        elsewhere = self.home/'elsewhere.js'; elsewhere.write_bytes(old_metrics)
        (target/'metrics.js').unlink(); (target/'metrics.js').symlink_to(elsewhere)
        with self.assertRaises(ValueError): installer.install_client(self.home)
        self.assertEqual((elsewhere.read_bytes(), (target/'main.js').read_bytes()), (old_metrics, old_main))

    def test_upgrade_says_what_it_updated_when_only_the_usage_files_changed(self):
        earlier = ROOT/'tests/fixtures/usage-mod-2.6.0'
        client = self.home/'client'
        usage, view = client/'mods/status-indicator', client/'mods/agents-with-usage'
        usage.mkdir(parents=True); view.mkdir()
        for name in ('main.js', 'metrics.js'):
            (usage/name).write_bytes((earlier/name).read_bytes())
        (usage/'mod.json').write_text('{"place":"none"}')
        (view/'main.js').write_text('rows'); (view/'metrics.js').write_bytes((earlier/'metrics.js').read_bytes())
        (view/'gpui-kit.d.ts').write_text('1')
        def install_mod(app, checker):  # as the real one: the rows stay, the copy of metrics.js follows
            (view/'metrics.js').write_bytes((usage/'metrics.js').read_bytes())
            (view/'gpui-kit.d.ts').write_text('2')  # the app rewrites its typings whenever it likes
        tabs = lambda app, checker: 'Tabs: (what upgrade_tabs says)'
        with patch.object(installer.shutil,'which',return_value='/bin/herdr-app'), \
                patch.object(installer.runpy,'run_path',return_value={'install_mod':install_mod, 'upgrade_tabs':tabs}):
            self.assertEqual(installer.upgrade(self.home), ['Usage mod: updated', 'Agents usage rows: updated',
                                                            'Tabs: (what upgrade_tabs says)'])
            self.assertEqual(installer.upgrade(self.home), ['Usage mod: current', 'Agents usage rows: current',
                                                            'Tabs: (what upgrade_tabs says)'])
        self.assertEqual((view/'main.js').read_text(), 'rows')
