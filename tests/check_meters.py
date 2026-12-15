"""Render populated integrated stock rows with Herdr's real native checker (no account data)."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
extend = runpy.run_path(ROOT/'integrate_sidebar.py')['extend_stock']
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--stock', type=Path, default=Path(os.getenv('HERDR_APP_HOME') or Path.home()/'.config/herdr-app')/'mods/agents/main.js')
args = p.parse_args()

with tempfile.TemporaryDirectory() as tmp:
    mod = Path(tmp)/'fixture'
    mod.mkdir()
    usage = ROOT/'mods/status-indicator'
    (mod/'usage-source.js').write_bytes((usage/'main.js').read_bytes())
    (mod/'metrics.js').write_bytes((usage/'metrics.js').read_bytes())
    source = extend(args.stock.read_text())
    needle = 'let list = agents();'
    assert source.count(needle) == 1
    fixture = '''let list = ['remote/t1','t2'].map((address,i) => ({address,status:'working',title:'Example',space_name:'Example',tab:'a',pane:'p'+i,program:{name:'Agent'}}));
    this.samples.set('remote',{t1:{h:{used:0,at:Date.now()/1000},w:{used:83,at:0,scoped:[{name:'Fable',used:47.5}]},ctx:41.5,cache:{read:7500,total:10000,written:500,ttl:300,left:150}}});'''
    (mod/'main.js').write_text(source.replace(needle, fixture))
    r = subprocess.run([os.getenv('HERDR_APP_BIN') or 'herdr-app','check',str(mod),'--print-spec'], capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr+r.stdout)
    for text in ('ag-remote/t1','5-hour quota used: 0%', 'Weekly quota used: 83% · Fable: 52.5% left · stale observation',
                 'Context window used: 41.5%', 'Latest request cache reuse: 75%', '7500 of 10000',
                 '500 written to cache', 'Latest request cache reuse: not reported',
                 'Prompt cache expires in 2 min 30 s · 5-minute TTL', 'Prompt cache TTL: not reported',
                 '83.0000%', '41.5000%', '75.0000%', ':accessibility_label'):
        assert text in r.stdout, text
    for label in ('5h', 'wk', 'ctx', 'cache', 'hit'):
        assert f'text "{label}"' not in r.stdout, f'unexpected visible meter title: {label}'
    assert 'text "—"' not in r.stdout and 'text "*"' in r.stdout
    measured, missing = r.stdout.split('Str("usage-5h-t2")', 1)
    assert 'path fill' not in measured and missing.count('path fill') == 5
    print('Native checker verified patterned tracks only for missing data, plain zero, no dashes, and the stale marker.')
