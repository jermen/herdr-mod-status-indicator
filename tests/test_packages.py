"""Build both packages and install them the way a person would, in a throwaway home."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build', ROOT/'build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
NAME, VERSION = build.NAME, build.version()


class Packages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='package tests ')
        self.addCleanup(tmp.cleanup)
        self.tmp, self.home = Path(tmp.name), Path(tmp.name)/'home'
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('XDG_', 'HERDR_', 'HC_'))} | {'HOME': str(self.home)}

    def run_(self, *command):
        return subprocess.run([str(c) for c in command], env=self.env, capture_output=True, text=True)

    def test_pyz_installs_for_one_user_and_mirrors_only_its_own_files(self):
        pyz, copy = build.build_pyz(self.tmp), self.home/'.local/share'/NAME
        for flag in ('--version', '--help'):
            self.assertIn(f'{NAME} {VERSION}' if flag == '--version' else 'without root', self.run_(sys.executable, pyz, flag).stdout)
        self.assertFalse(self.home.exists())  # asking is not installing
        first = self.run_(sys.executable, pyz)
        self.assertEqual((first.returncode, first.stdout.splitlines()[0]), (0, f'{NAME} {VERSION} is in {copy}'))
        self.assertIn('Nothing of this mod is installed', first.stdout)
        self.assertEqual(self.run_(sys.executable, pyz, 'host').returncode, 0)
        link = self.home/'.local/bin/herdr-status-usage'
        self.assertEqual(link.resolve(), copy/'host/usage.py')
        self.assertEqual(self.run_(link, '--version').stdout, f'herdr-status-usage {VERSION}\n')
        self.assertEqual(sorted(str(p.relative_to(copy)) for p in copy.rglob('*') if p.is_file()),
                         sorted(build.PAYLOAD + ['.release.json']))
        # The next release: a file it dropped goes, the person's own file stays, a damaged one is restored.
        receipt = copy/'.release.json'
        receipt.write_text(json.dumps({'files': json.loads(receipt.read_text())['files'] + ['mods/dropped.js', '../outside']}))
        for name in ('mods/dropped.js', 'notes.txt', 'host/usage.py'):
            (copy/name).write_text('x')
        (self.home/'.local/share/outside').write_text('x')
        again = self.run_(sys.executable, pyz)
        self.assertIn(f'Host helper: current ({link})', again.stdout)
        self.assertEqual([(copy/n).exists() for n in ('mods/dropped.js', 'notes.txt')], [False, True])
        self.assertTrue((self.home/'.local/share/outside').exists())
        self.assertEqual((copy/'host/usage.py').read_bytes(), (ROOT/'host/usage.py').read_bytes())
        self.assertTrue(os.access(copy/'host/usage.py', os.X_OK))
        (copy/'.git').mkdir()
        refused = self.run_(sys.executable, pyz)
        self.assertEqual((refused.returncode, 'source checkout' in refused.stderr), (1, True))

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'needs dpkg-deb')
    def test_deb_puts_both_commands_on_the_path_and_touches_no_home(self):
        deb = build.build_deb(self.tmp, 'Example Person <person@example.invalid>')
        fields = self.run_('dpkg-deb', '-f', deb, 'Package', 'Version', 'Architecture', 'Depends').stdout
        self.assertEqual(fields.split('\n')[:4], [f'Package: {NAME}', f'Version: {VERSION}-1', 'Architecture: all',
                                                  'Depends: python3 (>= 3.10)'])
        listing = self.run_('dpkg-deb', '-c', deb).stdout
        self.assertNotIn('home', listing)
        self.assertTrue(all(' root/root ' in line for line in listing.splitlines()))
        self.assertEqual(self.run_('dpkg-deb', '-x', deb, self.tmp/'root').returncode, 0)
        share = self.tmp/'root/usr/share'/NAME
        self.assertEqual(sorted(str(p.relative_to(share)) for p in share.rglob('*') if p.is_file()), sorted(build.PAYLOAD))
        self.assertEqual(self.run_(self.tmp/'root/usr/bin/herdr-status-usage', '--version').stdout, f'herdr-status-usage {VERSION}\n')
        self.assertEqual(self.run_(self.tmp/'root/usr/bin/herdr-status-indicator', '--version').stdout, f'{NAME} {VERSION}\n')
        # A user who had the per-user copy moves to the package's helper with one command.
        link = self.home/'.local/bin/herdr-status-usage'
        link.parent.mkdir(parents=True)
        link.symlink_to(self.home/'.local/share'/NAME/'host/usage.py')
        moved = self.run_(self.tmp/'root/usr/bin/herdr-status-indicator', 'upgrade')
        self.assertEqual((moved.returncode, link.resolve()), (0, (share/'host/usage.py').resolve()))
        self.assertFalse(self.home.joinpath('.local/share').exists())
