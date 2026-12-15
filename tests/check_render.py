"""Use the real Herdr checker with synthetic, populated agent rows (no core access)."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    mod = Path(tmp)/'mods/status-indicator'
    shutil.copytree(ROOT/'mods/status-indicator', mod)
    # Subclass the actual view. Only replace its data sources, not its row rendering code.
    (mod/'main.js').rename(mod/'indicator.js')
    (mod/'main.js').write_text('''
import Indicator from './indicator.js';
import { v_flex } from 'gpui-base';
import { theme } from 'herdr';
export default class Fixture extends Indicator {
  render() {
    const now = Date.now()/1000;
    this.samples.set('remote', {t1: {ctx: 83, h: {used: 0, at: now}, w: {used: 42, at: now-902}}, t2: {cost: 2.45, ctx: 18}});
    this.samples.set('', {t4: {ctx: null, h: {used:99, reset:now-1, at:now}}});
    this.failed.add('offline');
    return v_flex().children(['remote/t1','remote/t2','offline/t3','t4'].map((address,i) =>
      this.row({address, title:'Example', pane:'p'+i, status:['working','done','blocked','idle'][i]}, theme())));
  }
}''')
    res = subprocess.run([os.getenv('HERDR_APP_BIN','herdr-app'), 'check', str(mod),'--print-spec'],
                         capture_output=True, text=True)
    if res.returncode: raise SystemExit(res.stdout+res.stderr)
    for text in ('5h 0%', 'wk 42%', 'ctx 83%', '"*"', '$2.45', 'Collector unavailable', '5h —'):
        assert text in res.stdout, (text, res.stdout)
    print('Herdr rendered quota, stale, cost, missing-data and offline rows.')
