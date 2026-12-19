"""Every file the release reads or writes as text is UTF-8, whatever the computer's own encoding.

Python's default is the system code page on Windows (cp1250 on Czech Windows), while Herdr
reads mods and layouts as UTF-8: a mod written in the code page doesn't load, and an upgrade
can't recognise the files an earlier release wrote. The check reads the code, so it holds on
the Linux machines the tests run on too."""
import ast
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {'tests', 'node_modules', 'dist', '.git', '__pycache__'}
MODE = set('rwxabt+')


def sources():
    """The release's Python files: modules and scripts with a python shebang, outside the tests
    and any hidden or generated folder."""
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.'))
        for name in sorted(files):
            path = Path(folder)/name
            first = path.read_bytes().split(b'\n', 1)[0] if '.' not in name else b''
            if name.endswith('.py') or (first.startswith(b'#!') and b'python' in first):
                yield path


def mode(call, position):
    """An open-like call's mode: a string, '' when it isn't a literal mode, None when not given."""
    for keyword in call.keywords:
        if keyword.arg == 'mode':
            return keyword.value.value if isinstance(keyword.value, ast.Constant) else ''
    if len(call.args) > position:
        arg = call.args[position]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and set(arg.value) <= MODE:
            return arg.value
        return ''
    return None


def unspecified(tree):
    """(line, call) for each text read or write that leaves the encoding to the system."""
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or any(k.arg == 'encoding' for k in call.keywords):
            continue
        func = call.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)
        if name in ('read_text', 'write_text', 'TextIOWrapper'):
            yield call.lineno, name
        elif name == 'open':
            # The builtin's mode comes second. Path.open's comes first; zipfile's and urllib's
            # open take a member or a request there instead, and are binary.
            m = mode(call, 1 if isinstance(func, ast.Name) else 0)
            m = 'r' if m is None else m
            if m and 'b' not in m:
                yield call.lineno, f'open({m!r})'
        elif name in ('NamedTemporaryFile', 'TemporaryFile', 'SpooledTemporaryFile', 'fdopen'):
            m = mode(call, 1 if name == 'fdopen' else 0)
            m = ('r' if name == 'fdopen' else 'w+b') if m is None else m
            if m and 'b' not in m:
                yield call.lineno, f'{name}({m!r})'
        elif name in ('run', 'check_output', 'Popen', 'call', 'check_call'):
            if any(k.arg in ('text', 'universal_newlines') and isinstance(k.value, ast.Constant) and k.value.value
                   for k in call.keywords):
                yield call.lineno, f'{name}(text=True)'


class Encoding(unittest.TestCase):
    def test_the_release_reads_and_writes_text_as_utf8(self):
        files = list(sources())
        self.assertTrue(files)
        found = [f'{path.relative_to(ROOT)}:{line}: {what}' for path in files
                 for line, what in unspecified(ast.parse(path.read_text(encoding='utf-8'), str(path)))]
        self.assertEqual(found, [], 'pass encoding="utf-8" (and newline="\\n" where it writes)')

    def test_the_check_finds_each_kind_of_call(self):
        code = '\n'.join([
            "p.read_text()", "p.write_text(s)", "open(name)", "open(name, 'a')", "p.open()", "p.open('w')",
            "tempfile.NamedTemporaryFile('w')", "os.fdopen(fd, 'w')", "subprocess.run(args, text=True)",
            # and these are fine:
            "p.read_text(encoding='utf-8')", "open(name, 'rb')", "p.open('xb')", "z.open(info)", "z.open('VERSION')",
            "opener.open(request, timeout=3)", "tempfile.NamedTemporaryFile(dir=d)", "os.fdopen(fd, 'wb')",
            "subprocess.run(args, capture_output=True)", "subprocess.run(args, text=True, encoding='utf-8')"])
        self.assertEqual([line for line, _ in unspecified(ast.parse(code))], list(range(1, 10)))


if __name__ == '__main__':
    unittest.main()
