import io
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('sidebar', Path(__file__).resolve().parents[1]/'integrate_sidebar.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def block(name, id):
    return {'type':'block', 'id':id, 'content':{'mod':name}}


class Sidebar(unittest.TestCase):
    def test_two_sidebars_become_one_and_keep_slots(self):
        agents = block('agents', 'agents')
        agents.update(size={'weight':1}, min=90)
        agents['content']['props'] = {'compact':True}
        original = {'type':'row', 'children':[block('status-indicator','b42'),
                    {'type':'column', 'id':'sidebar','size':{'px':300}, 'children':[block('spaces','spaces'),agents]},
                    block('tabs','tabs')], 'background':'canvas'}
        with tempfile.TemporaryDirectory() as d:
            app = Path(d); (app/'layouts').mkdir(); path = app/'layouts/mine.json'; path.write_text(json.dumps(original))
            manifest=app/'mods/status-indicator/mod.json'; manifest.parent.mkdir(parents=True)
            manifest.write_text('{"place":"left","size":268}')
            with patch.object(m,'install_mod'):
                m.activate(app,'mine','herdr-app'); m.activate(app,'mine','herdr-app')
            self.assertEqual(json.loads(manifest.read_bytes()), {'place':'none'})
            backups = list(path.parent.glob('*.bak'))
            self.assertEqual(len(backups),1); self.assertEqual(json.loads(backups[0].read_bytes()),original)
            del original['children'][0]
            agents['content']['mod'] = m.EXTENDED
            self.assertEqual(json.loads(path.read_bytes()),original)

    def test_ambiguous_and_missing_agent_slot_leave_layout_alone(self):
        with tempfile.TemporaryDirectory() as d:
            app=Path(d); (app/'layouts').mkdir(); path=app/'layouts/mine.json'
            for count in (0,2):
                text=json.dumps({'type':'row','children':[block('agents',str(i)) for i in range(count)]+[block('status-indicator','b')]})
                path.write_text(text)
                with self.assertRaises(ValueError): m.activate(app,'mine','unused')
                self.assertEqual(path.read_text(),text)

    def test_meter_upgrade_only_replaces_recognized_generated_view(self):
        stock = '\n'.join(['export default class Agents extends View {','    if (props()?.sortMenu) return;',
                            '    const collapsed = narrow();','      const r = row(a, i, subs);','}'])
        with tempfile.TemporaryDirectory() as d:
            app=Path(d); mods=app/'mods'; src=mods/'agents'; usage=mods/m.STANDALONE; dest=mods/m.EXTENDED
            for p in (src,usage,dest): p.mkdir(parents=True)
            (src/'main.js').write_text(stock); (src/'mod.json').write_text('{}')
            for name, data in [('main.js','collector'), ('metrics.js','format')]:
                (usage/name).write_text(data); (dest/('usage-source.js' if name=='main.js' else name)).write_text(data)
            (dest/'mod.json').write_text('{"place": "none"}\n'); live=dest/'main.js'; old=m.extend_stock(stock,m.LEGACY_DETAIL,m.CHANGES_BEFORE_2_4)
            live.write_text(old)
            with patch.object(m.subprocess,'run'):
                m.install_mod(app,'checker'); m.install_mod(app,'checker'); self.assertEqual(live.read_text(),m.extend_stock(stock))
                backups=list(app.glob('*.bak')); self.assertEqual([b.read_text() for b in backups],[old]); live.write_text('// custom')
                with self.assertRaises(ValueError): m.install_mod(app,'checker')
                self.assertEqual(live.read_text(),'// custom')

    @unittest.skipUnless(shutil.which('node'), 'needs Node')
    def test_weekly_hint_names_what_is_left_of_a_model_share(self):
        cases = [{'used':26,'scoped':[{'name':'Fable','used':48,'reset':2000}, {'name':'Opus','used':99.5}]},
                 {'scoped':[{'name':'Fable','used':0,'reset':1000}, {'name':'','used':5}, {'name':'Fable','used':101},
                            {'used':5}, None, {'name':'Fable','used':'5'}]},
                 {'used':26}, {'scoped':'Fable'}, None]
        script = m.SCOPED + f'console.log(JSON.stringify({json.dumps(cases)}.map(w => scopedLeft(w, 1000))))'
        out = subprocess.run(['node','-e',script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [' · Fable: 52% left · Opus: 0.5% left', '', '', '', ''])
        self.assertEqual(m.DETAIL.count(m.SCOPED), 1)

    def test_released_rows_upgrade_in_place(self):
        for version in ('2.1.0', '2.2.0', '2.3.0', '2.4.0', '2.5.0', '2.6.0', '2.9.0', '2.10.0', '2.11.0'):
            release = tuple(int(x) for x in version.split('.'))
            with self.subTest(version=version):
                self.released_rows_upgrade((Path(__file__).parent/f'fixtures/detail-{version}.js').read_text(),
                                           m.CHANGES_BEFORE_2_4 if release < (2, 4) else
                                           m.CHANGES_BEFORE_2_10 if release < (2, 10) else m.CHANGES_BEFORE_2_12)

    def test_every_released_row_is_one_an_upgrade_recognizes(self):
        fixtures = {p.stem.removeprefix('detail-'): p.read_text() for p in (Path(__file__).parent/'fixtures').glob('detail-*.js')}
        self.assertEqual(len(fixtures), 9)
        self.assertIn('function usageLine(view, a, t, tight) {', fixtures['2.11.0'])  # drawn in the list's render
        for version, text in fixtures.items():
            self.assertIn(hashlib.sha256(text.encode()).hexdigest(), m.SHIPPED, version)
        self.assertNotIn('modelLimit(', fixtures['2.5.0'])  # 2.5.0 had no model limit in the first gauge
        self.assertIn('icons/codex.svg', fixtures['2.6.0'])  # 2.6.0 to 2.8.0 drew OpenAI models on Codex's tile
        self.assertIn("find(layout(), 'sidebar')?.size?.px ?? 268) < 210;\n  const line", fixtures['2.9.0'])  # read per row
        self.assertEqual(m.DETAIL.count(m.MODEL_LIMIT), 1)

    def test_rows_read_the_sidebar_width_once_per_render(self):
        # Every layout() read copies the whole layout into the script: one per row made a long list
        # overrun the 50 ms Herdr gives a render.
        self.assertEqual(m.DETAIL.count('layout()'), 1)
        self.assertIn("const sidebarTight = () => (find(layout(), 'sidebar')?.size?.px ?? 268) < 210;", m.DETAIL)
        stock = '\n'.join(['export default class Agents extends View {', '    if (props()?.sortMenu) return;',
                           '    const collapsed = narrow();', '      const r = row(a, i, subs);', '}'])
        view = m.extend_stock(stock)
        self.assertIn('    const collapsed = narrow();\n    const tight = sidebarTight(), placed = new Set();\n', view)
        self.assertIn('.child(usageRow(this, a, t, tight, placed));', view)
        self.assertEqual(m.our_view(view), (m.DETAIL, stock))

    def test_the_lines_are_views_of_their_own_made_outside_the_render(self):
        # Herdr refuses cx.new during a render: the views are made in init and after each reading.
        stock = '\n'.join(['export default class Agents extends View {', '    if (props()?.sortMenu) return;',
                           '    const collapsed = narrow();', '      const r = row(a, i, subs);', '}'])
        view = m.extend_stock(stock)
        self.assertIn('    if (props()?.sortMenu) return;\n    this.samplesChanged = (list, cx) => syncLines(this, list, cx);\n'
                      '    super.init(_props, cx);\n    syncLines(this, agents(), cx);\n', view)
        self.assertEqual(m.DETAIL.count('cx.new('), 1)
        self.assertIn('class UsageLine extends View {', m.DETAIL)
        usage = (Path(__file__).resolve().parents[1]/'mods/status-indicator/main.js').read_text()
        self.assertEqual(usage.count('this.samplesChanged?.(list, cx);'), 1)

    def released_rows_upgrade(self, released, changes):
        stock = '\n'.join(['export default class Agents extends View {','    if (props()?.sortMenu) return;',
                            '    const collapsed = narrow();','      const r = row(a, i, subs);','}'])
        with tempfile.TemporaryDirectory() as d:
            app=Path(d); mods=app/'mods'; src=mods/'agents'; usage=mods/m.STANDALONE; dest=mods/m.EXTENDED
            for p in (src,usage,dest): p.mkdir(parents=True)
            (src/'main.js').write_text(stock); (src/'mod.json').write_text('{}')
            for name, data in [('main.js','collector'), ('metrics.js','format')]:
                (usage/name).write_text(data); (dest/('usage-source.js' if name=='main.js' else name)).write_text(data)
            (dest/'mod.json').write_text('{"place": "none"}\n'); live=dest/'main.js'
            live.write_text(m.extend_stock(stock, released, changes))
            with patch.object(m.subprocess,'run') as run:
                m.install_mod(app,'checker')
            self.assertEqual(live.read_text(), m.extend_stock(stock))
            self.assertIn('cacheLife(', live.read_text())
            self.assertIn('modelLimit(s, now)', live.read_text())
            self.assertIn('row(modelIcon(this, a), i, subs)', live.read_text())
            self.assertIn('usageRow(this, a, t, tight, placed)', live.read_text())
            self.assertIn('syncLines(this, agents(), cx);', live.read_text())
            self.assertEqual(run.call_args.args[0][:2], ['checker', 'check'], 'checked before it replaced the rows')

    def herdr_updated_app(self, d, rows):
        """An app home whose Agents rows were made on an older Herdr's Agents list."""
        older = '\n'.join(['const clean = (s) => s.trim();', 'export default class Agents extends View {',
                            '    if (props()?.sortMenu) return;', '    const collapsed = narrow();', '      const r = row(a, i, subs);', '}'])
        newer = older.replace('s.trim()', 's.replace(/^x/, "").trim()')  # what Herdr App 0.1.17 did, in small
        app=Path(d); mods=app/'mods'; src=mods/'agents'; usage=mods/m.STANDALONE; dest=mods/m.EXTENDED
        for p in (src,usage,dest): p.mkdir(parents=True)
        (src/'main.js').write_text(newer); (src/'mod.json').write_text('{"title": "Agents"}')
        for name, data in [('main.js','collector'), ('metrics.js','format')]:
            (usage/name).write_text(data); (dest/('usage-source.js' if name=='main.js' else name)).write_text(data)
        (dest/'mod.json').write_text(json.dumps({'title':'Agents','place':'none'})+'\n')
        (dest/'main.js').write_text(m.extend_stock(older, rows, m.CHANGES_BEFORE_2_4))
        return app, newer

    def test_rows_made_on_an_older_herdr_agents_list_still_upgrade(self):
        released = (Path(__file__).parent/'fixtures/detail-2.1.0.js').read_text()
        with tempfile.TemporaryDirectory() as d:
            app, newer = self.herdr_updated_app(d, released)
            live = app/'mods'/m.EXTENDED/'main.js'; old = live.read_text()
            self.assertEqual(m.our_view(old)[0], released)
            out = io.StringIO()
            with patch.object(m.subprocess,'run'), contextlib.redirect_stdout(out):
                m.install_mod(app,'checker')
            self.assertEqual(live.read_text(), m.extend_stock(newer))
            self.assertIn('on the Agents list of the Herdr App now installed', out.getvalue())
            self.assertEqual([b.read_text() for b in app.glob('*.bak')], [old])

    def test_hand_edited_usage_code_is_left_alone(self):
        released = (Path(__file__).parent/'fixtures/detail-2.2.0.js').read_text()
        for edit in (lambda t: t.replace('5-minute', '5 minute'), lambda t: t.replace('import UsageView', '// mine\nimport UsageView'),
                     lambda t: t.replace('    super.init(_props, cx);\n', '')):
            with tempfile.TemporaryDirectory() as d:
                app, _ = self.herdr_updated_app(d, released)
                live = app/'mods'/m.EXTENDED/'main.js'; live.write_text(edit(live.read_text())); before = live.read_text()
                with patch.object(m.subprocess,'run') as run, self.assertRaisesRegex(ValueError, 'not an Agents view this mod made'):
                    m.install_mod(app,'checker')
                run.assert_not_called()
                self.assertEqual(live.read_text(), before)
                self.assertEqual(list(app.glob('*.bak')), [])

    def test_an_edit_in_herdrs_part_reads_as_an_older_herdr_and_is_backed_up(self):
        # Herdr's own code in the view can't be told from an older Herdr release: it is rebuilt from
        # the installed Agents list, and the previous view is kept.
        released = (Path(__file__).parent/'fixtures/detail-2.2.0.js').read_text()
        with tempfile.TemporaryDirectory() as d:
            app, newer = self.herdr_updated_app(d, released)
            live = app/'mods'/m.EXTENDED/'main.js'; live.write_text(live.read_text() + '\n// my note'); before = live.read_text()
            with patch.object(m.subprocess,'run'), contextlib.redirect_stdout(io.StringIO()):
                m.install_mod(app,'checker')
            self.assertEqual(live.read_text(), m.extend_stock(newer))
            self.assertEqual([b.read_text() for b in app.glob('*.bak')], [before])

    def test_current_rows_with_an_older_helper_file_are_refreshed_not_refused(self):
        released = (Path(__file__).parent/'fixtures/detail-2.1.0.js').read_text()
        with tempfile.TemporaryDirectory() as d:
            app, newer = self.herdr_updated_app(d, released)
            dest = app/'mods'/m.EXTENDED
            with patch.object(m.subprocess,'run'), contextlib.redirect_stdout(io.StringIO()):
                m.install_mod(app,'checker')
            for name in ('lumo.svg', 'openai.svg'):
                self.assertEqual((dest/name).read_bytes(), (Path(__file__).resolve().parents[1]/'assets'/name).read_bytes())
            (app/'mods'/m.STANDALONE/'metrics.js').write_text('format 3')
            (dest/'lumo.svg').unlink(); (dest/'openai.svg').unlink()
            with patch.object(m.subprocess,'run'), contextlib.redirect_stdout(io.StringIO()):
                m.install_mod(app,'checker')
            self.assertEqual((dest/'metrics.js').read_text(), 'format 3')
            self.assertTrue((dest/'lumo.svg').is_file() and (dest/'openai.svg').is_file())
            self.assertEqual((dest/'main.js').read_text(), m.extend_stock(newer))

    def test_copies_of_the_usage_files_follow_the_installed_ones(self):
        released = (Path(__file__).parent/'fixtures/detail-2.1.0.js').read_text()
        with tempfile.TemporaryDirectory() as d:
            app, _ = self.herdr_updated_app(d, released)
            dest = app/'mods'/m.EXTENDED
            (app/'mods'/m.STANDALONE/'metrics.js').write_text('format 2')
            (app/'mods/agents/mod.json').write_text('{"title": "Agents", "size": 3}')
            with patch.object(m.subprocess,'run'), contextlib.redirect_stdout(io.StringIO()):
                m.install_mod(app,'checker')
            self.assertEqual((dest/'metrics.js').read_text(), 'format 2')
            self.assertEqual(json.loads((dest/'mod.json').read_text()), {'title':'Agents','size':3,'place':'none'})
            self.assertEqual((dest/'usage-source.js').read_text(), 'collector')
            self.assertEqual(sorted(b.name.split('.before-')[0] for b in app.glob('*.bak')),
                             ['agents-with-usage', 'agents-with-usage.metrics.js', 'agents-with-usage.mod.json'])
            self.assertEqual(next(app.glob('agents-with-usage.metrics.js.*')).read_text(), 'format')

    @unittest.skipUnless(shutil.which('node'), 'needs Node')
    def test_cache_gauge_counts_down_the_reported_ttl(self):
        counts = {'read':7500,'total':10000,'written':500}
        cases = [({**counts,'ttl':300,'left':150}, 0), ({**counts,'ttl':300,'left':150}, 100),
                 ({**counts,'ttl':300,'left':150}, 200), ({'ttl':3600,'left':3600}, 0), ({'ttl':3600,'left':3000.4}, -5),
                 ({'ttl':600,'left':100,'idle':30}, 0), ({'idle':125}, 10), (None, 0), ({'ttl':300,'left':'150'}, 0),
                 ({'ttl':300,'left':1e9,'idle':-1}, 0), ({'read':5,'total':4}, 0)]
        script = m.CACHE_LIFE + f'console.log(JSON.stringify({json.dumps(cases)}.map(([c, e]) => cacheLife(c, e))))'
        out = json.loads(subprocess.run(['node','-e',script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], {'value':50,'warn':False,'tip':'Prompt cache expires in 2 min 30 s · 5-minute TTL, restarted by every request'})
        self.assertEqual((round(out[1]['value'],2), out[1]['warn']), (16.67, True))  # the last fifth
        self.assertEqual(out[2], {'value':0,'warn':False,'tip':'Prompt cache expired 50 s ago · 5-minute TTL; the next request writes it again'})
        self.assertEqual((out[3]['value'], out[3]['tip']), (100, 'Prompt cache expires in 1 h · 1-hour TTL, restarted by every request'))
        self.assertEqual(out[4]['tip'], 'Prompt cache expires in 50 min · 1-hour TTL, restarted by every request')  # no negative elapsed
        not_reported = {'value':None,'warn':False}
        self.assertEqual(out[5], {**not_reported,'tip':'Prompt cache TTL: not reported · last request 30 s ago'})
        self.assertEqual(out[6], {**not_reported,'tip':'Prompt cache TTL: not reported · last request 2 min 15 s ago'})
        for case in out[7:]:
            self.assertEqual(case, {**not_reported,'tip':'Prompt cache TTL: not reported'})
        self.assertEqual(m.DETAIL.count(m.CACHE_LIFE), 1)

    def test_shipped_layout_and_unknown_source_refused(self):
        with self.assertRaises(ValueError): m.activate(Path('/unused'),'main','unused')
        with self.assertRaises(ValueError): m.extend_stock('export default class Other {}')


TABS_FIXTURE = Path(__file__).parent/'fixtures/tabs-0.1.20'


def tabs_app(d, source=None):
    """An app home with Herdr's tab bar (0.1.16 to 0.1.20 shipped the same one)."""
    app = Path(d); stock = app/'mods/tabs'; stock.mkdir(parents=True); (app/'layouts').mkdir()
    (stock/'main.js').write_text(source if source is not None else (TABS_FIXTURE/'main.js').read_text())
    (stock/'mod.json').write_text((TABS_FIXTURE/'mod.json').read_text())
    return app


def tab_layout(bar='tabs', rows=m.EXTENDED):
    return {'type':'row', 'children':[{'type':'column', 'id':'sidebar', 'children':[block('spaces','spaces'), block(rows,'agents')]},
                                      {'type':'column', 'children':[block(bar,'tabs'), block('pane','body')]}]}


class Tabs(unittest.TestCase):
    def test_the_copy_of_the_tab_bar_takes_the_rows_icons(self):
        with tempfile.TemporaryDirectory() as d:
            app = tabs_app(d); dest = app/'mods'/m.TABS
            with patch.object(m.subprocess, 'run') as run:
                self.assertEqual(m.install_tabs(app, 'checker'), 'made')
                checked = Path(run.call_args.args[0][2])
                self.assertEqual((run.call_args.args[0][:2], checked.name), (['checker', 'check'], m.TABS))
                self.assertNotEqual(checked.parent, app/'mods', 'checked outside mods/, where a failed check changes nothing')
                main = (dest/'main.js').read_text()
                self.assertTrue(main.startswith(m.TABS_HEADER))
                self.assertEqual(main.count(m.TAB_HOOK_MARK), 1)
                self.assertNotIn(m.TAB_HOOK[0] + '\n', main)
                self.assertEqual(main.removeprefix(m.TABS_HEADER).replace(m.TAB_HOOK[1], m.TAB_HOOK[0]),
                                 (TABS_FIXTURE/'main.js').read_text(), 'nothing else of Herdr\'s tab bar changes')
                self.assertEqual(json.loads((dest/'mod.json').read_text()), {'place':'none', 'title':'Tabs'})
                run.reset_mock()
                self.assertEqual(m.install_tabs(app, 'checker'), 'current')
                run.assert_not_called()
                # A Herdr App update changed its tab bar: the copy follows it.
                (app/'mods/tabs/main.js').write_text((TABS_FIXTURE/'main.js').read_text() + '// newer\n')
                self.assertEqual(m.install_tabs(app, 'checker'), 'updated')
                self.assertTrue((dest/'main.js').read_text().endswith('// newer\n'))
                self.assertEqual(sorted(p.name for p in app.iterdir()), ['layouts', 'mods'], 'no stage left behind')
                (dest/'main.js').write_text('// my own tab bar')
                with self.assertRaisesRegex(ValueError, 'not a tab bar this mod made'):
                    m.install_tabs(app, 'checker')
                self.assertEqual((dest/'main.js').read_text(), '// my own tab bar')

    def test_a_failed_check_registers_no_tab_bar(self):
        with tempfile.TemporaryDirectory() as d:
            app = tabs_app(d)
            with patch.object(m.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'check')):
                with self.assertRaises(subprocess.CalledProcessError):
                    m.install_tabs(app, 'checker')
            self.assertFalse((app/'mods'/m.TABS).exists())

    def test_integrate_gives_herdrs_tab_bar_the_rows_icons_in_the_same_layout_write(self):
        with tempfile.TemporaryDirectory() as d:
            app = tabs_app(d); path = app/'layouts/mine.json'
            original = tab_layout(rows='agents'); path.write_text(json.dumps(original))
            out = io.StringIO()
            with patch.object(m, 'install_mod'), patch.object(m.subprocess, 'run'), contextlib.redirect_stdout(out):
                m.activate(app, 'mine', 'herdr-app'); m.activate(app, 'mine', 'herdr-app')
            tree = json.loads(path.read_text())
            self.assertEqual(tree['children'][0]['children'][1]['content'], {'mod': m.EXTENDED})
            self.assertEqual(tree['children'][1]['children'][0]['content'], {'mod': m.TABS})
            self.assertEqual([json.loads(b.read_text()) for b in app.glob('layouts/*.bak')], [original])
            self.assertIn(f"Tabs: the rows' icons ({m.TABS}: made).", out.getvalue())
            self.assertIn(f"Tabs: the rows' icons ({m.TABS}: current).", out.getvalue())

    def test_tab_bars_this_mod_cannot_change_are_left_alone(self):
        topics = 'const program = lead?.program;'
        cases = [  # (tab bar block, Herdr's tab bar source, herdr-topics' copy or None, what it says)
            ('tabs', 'export default class Tabs {}', None, "keep the program's icons, this Herdr App's tab bar has no one"),
            ('tabs-with-topics', None, f'      {topics}', 'Upgrade herdr-topics to 0.3.2 or later'),
            ('tabs-with-topics', None, m.TAB_HOOK[1], "herdr-topics' tab bar shows the rows' icons"),
            ('sheet-tabs', None, None, 'no Herdr tab bar'),
        ]
        for bar, source, copy, says in cases:
            with self.subTest(bar=bar, says=says), tempfile.TemporaryDirectory() as d:
                app = tabs_app(d, source)
                if copy is not None:
                    (app/'mods/tabs-with-topics').mkdir(); (app/'mods/tabs-with-topics/main.js').write_text(copy)
                layout = tab_layout(bar)
                with patch.object(m.subprocess, 'run') as run:
                    self.assertIn(says, m.use_tabs(app, layout, 'checker'))
                self.assertEqual(layout, tab_layout(bar))
                # Beside herdr-topics' tab bar the copy is made all the same, for when Topics
                # leaves the side panel; nothing shows it until then.
                topics = bar == 'tabs-with-topics'
                self.assertEqual(run.call_count, int(topics))
                self.assertEqual((app/'mods'/m.TABS).exists(), topics)

    def test_upgrade_gives_the_shown_layouts_tab_bar_the_rows_icons_once(self):
        with tempfile.TemporaryDirectory() as d:
            app = tabs_app(d); path = app/'layouts/mine.json'; path.write_text(json.dumps(tab_layout()))
            status = lambda name: patch.object(m.subprocess, 'check_output', return_value=json.dumps({'layout': name}).encode())
            with status('mine'), patch.object(m.subprocess, 'run'):
                said = m.upgrade_tabs(app, 'checker')
                self.assertIn(f"Tabs: the rows' icons ({m.TABS}: made).\nUpdated the tab bar in {path}.", said)
                self.assertEqual(json.loads(path.read_text())['children'][1]['children'][0]['content'], {'mod': m.TABS})
                self.assertEqual(m.upgrade_tabs(app, 'checker'), f"Tabs: the rows' icons ({m.TABS}: current).")
            self.assertEqual([json.loads(b.read_text()) for b in app.glob('layouts/*.bak')], [tab_layout()])
            # Herdr App updated, the window shows a shipped layout: the copy is still rebuilt.
            (app/'mods/tabs/main.js').write_text((TABS_FIXTURE/'main.js').read_text() + '// newer\n')
            with status('main'), patch.object(m.subprocess, 'run'):
                self.assertEqual(m.upgrade_tabs(app, 'checker'), f'Tabs: {m.TABS} updated.')
            # A layout without the usage rows is not changed.
            other = app/'layouts/plain.json'; other.write_text(json.dumps(tab_layout(rows='agents')))
            with status('plain'), patch.object(m.subprocess, 'run'):
                self.assertEqual(m.upgrade_tabs(app, 'checker'), f'Tabs: {m.TABS} current.')
            self.assertEqual(json.loads(other.read_text()), tab_layout(rows='agents'))

    def test_upgrade_without_a_window_to_ask_leaves_the_tabs(self):
        with tempfile.TemporaryDirectory() as d:
            app = tabs_app(d)
            with patch.object(m.subprocess, 'check_output', side_effect=subprocess.CalledProcessError(1, 'status')), \
                    patch.object(m.subprocess, 'run') as run:
                self.assertIn('run this again with Herdr App open', m.upgrade_tabs(app, 'checker'))
            run.assert_not_called()
            self.assertFalse((app/'mods'/m.TABS).exists())
