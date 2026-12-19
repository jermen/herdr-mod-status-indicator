"""A release that installs itself for one user, without root: `python3 <this file> [action]`.

It mirrors its files into the user's own copy and hands over to that copy's installer.
With no action, the installer updates what this user already has on this machine."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

NAME = 'herdr-mod-status-indicator'
RECEIPT = '.release.json'


def unpack(archive, target):
    if (target/'.git').exists():
        raise ValueError(f'{target} is a source checkout; run its install.py instead')
    with zipfile.ZipFile(archive) as z:
        files = [i for i in z.infolist() if not i.is_dir() and i.filename != '__main__.py']
        for info in files:
            dest = target/info.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, fresh = tempfile.mkstemp(dir=dest.parent)
            try:
                with os.fdopen(fd, 'wb') as f:
                    f.write(z.read(info))
                os.chmod(fresh, info.external_attr >> 16 & 0o777 or 0o644)
                os.replace(fresh, dest)  # The helper may be running: it never sees half a file.
            finally:
                Path(fresh).unlink(missing_ok=True)
    names = sorted(i.filename for i in files)
    try:
        earlier = json.loads((target/RECEIPT).read_bytes())['files']
    except (OSError, ValueError, KeyError, TypeError):
        earlier = []
    # Remove only what an earlier release put here and this one no longer has.
    for name in earlier if isinstance(earlier, list) else []:
        if isinstance(name, str) and name not in names and not Path(name).is_absolute() and '..' not in Path(name).parts:
            (target/name).unlink(missing_ok=True)
    (target/RECEIPT).write_text(json.dumps({'files': names}) + '\n', encoding='utf-8')


def main():
    archive, actions = Path(__file__).parent, sys.argv[1:]
    with zipfile.ZipFile(archive) as z:
        release = f'{NAME} {z.read("VERSION").decode().strip()}'
    target = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/NAME
    if actions == ['--version']:
        print(release)
        return 0
    if actions in (['-h'], ['--help']):
        print(f'usage: python3 {archive.name} [action ...]\n\n{__doc__}\n\n'
              f'The copy goes to {target}.\nAfter the first run, python3 {target/"install.py"} --help lists the actions.')
        return 0
    try:
        unpack(archive, target)
    except (OSError, ValueError) as e:
        return str(e)
    print(f'{release} is in {target}', flush=True)  # before the installer's own lines, also in a pipe
    return subprocess.run([sys.executable, str(target/'install.py'), *(actions or ['upgrade'])]).returncode


if __name__ == '__main__':
    sys.exit(main())
