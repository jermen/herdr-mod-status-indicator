# Installs or upgrades the agent usage rows (herdr-mod-status-indicator)
# for this Windows user, in the running Herdr App. In PowerShell:
#
#   irm https://raw.githubusercontent.com/jermen/herdr-mod-status-indicator/main/install.ps1 | iex
#
# This is the UI computer's part. An agent host, Linux or macOS, takes the helper with
# `python3 herdr-mod-status-indicator.pyz host`: see README.md.
# Run it again to upgrade, also after a Herdr App update. It needs Python 3.10 or newer and
# Herdr App open.
#
# A first install goes into a personal layout: the one the window shows or, when that is one
# of Herdr's own (Herdr replaces those at every start), the layout named by HERDR_LAYOUT
# (default: personal), switched to, or cloned from Herdr's layout when there is none yet.
# Since Herdr App 0.1.20, Herdr's layout draws Agents and the tab bar with sheet-side and
# sheet-tabs. The usage rows and the tab icons extend Herdr's classic agents and tabs mods, so
# the script switches those two blocks back to them, keeping the previous layout as a backup.
#
# Settings, as environment variables set before the run ($env:HERDR_LAYOUT = 'work'):
#   HERDR_LAYOUT  the personal layout to use when the window shows one of Herdr's own
#                 (default: personal)
#   HERDR_STATUS_INDICATOR_PYZ  a .pyz of this mod to install instead of the latest release
#
# The window must show the layout to install into, or one of Herdr's own.

& {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Name = 'herdr-mod-status-indicator'
# throw, not exit: under `irm | iex`, exit would close the person's window.
function Fail([string]$Why) { throw "${Name}: $Why" }

function Find-Python {
    foreach ($candidate in 'py', 'python', 'python3') {
        if (-not (Get-Command $candidate -ErrorAction SilentlyContinue)) { continue }
        # Windows PowerShell turns a program's stderr into an error, and the Store's python.exe
        # placeholder writes there before it fails.
        try { $ok = & $candidate -c 'import sys; print(sys.version_info >= (3, 10))' 2>$null } catch { continue }
        if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq 'True') { return $candidate }
    }
    Fail 'needs Python 3.10 or newer: winget install Python.Python.3.13, then open a new PowerShell window'
}

# The personal layout to install into, made ready for this mod: see the top of this file.
function Prepare-Layout([string[]]$Classic) {
    $code = @'
import json, os, pathlib, subprocess, sys, tempfile, time
target, classic = sys.argv[1], set(sys.argv[2:])
app = pathlib.Path(os.getenv('HERDR_APP_HOME') or pathlib.Path.home()/'.config'/'herdr-app')
def shown():
    return json.loads(subprocess.check_output(['herdr-app', 'status']))['layout']
def show(command, args):
    subprocess.run(['herdr-app', 'do', command, json.dumps(args)], check=True, stdout=subprocess.DEVNULL)
    for _ in range(50):
        if shown() == target and (app/'layouts'/(target + '.json')).is_file():
            return target
        time.sleep(0.2)
    sys.exit('Herdr did not show layout ' + target)
name = shown()
if name in ('main', 'terminals', 'win98'):
    if (app/'layouts'/(target + '.json')).is_file():
        name = show('layout.switch', {'name': target})
        print('Switched the window to layout ' + name, file=sys.stderr)
    elif name == 'main':
        name = show('layout.clone', {'name': 'main', 'as': target})
        print("Cloned Herdr's layout as " + name, file=sys.stderr)
    else:
        sys.exit('The window shows ' + name + ': switch it to Herdr (main) and run this again.')
path = app/'layouts'/(name + '.json')
before = path.read_bytes()
layout = json.loads(before)
sheet = {'spaces': 'sheet-side', 'agents': 'sheet-side', 'tabs': 'sheet-tabs'}
done = []
def walk(node):
    if isinstance(node, dict):
        content = node.get('content') if isinstance(node.get('content'), dict) else {}
        block = node.get('id')
        if node.get('type') == 'block' and block in classic and content.get('mod') == sheet.get(block):
            node['content'] = {'mod': block}
            done.append(block)
        for value in node.values():
            walk(value)
    elif isinstance(node, list):
        for value in node:
            walk(value)
walk(layout)
if done:
    backup = path.with_name(name + '.before-classic-blocks-' + str(time.time_ns()) + '.bak')
    backup.write_bytes(before)
    with tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False) as f:
        f.write((json.dumps(layout, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
    os.replace(f.name, path)
    print('Layout ' + name + ': ' + ', '.join(done) + " drawn by Herdr's classic mods again. Previous layout: "
          + str(backup), file=sys.stderr)
print(name)
'@
    $script = Join-Path $Temp 'layout.py'
    [IO.File]::WriteAllText($script, $code)
    $target = if ($env:HERDR_LAYOUT) { $env:HERDR_LAYOUT } else { 'personal' }
    $shown = & $Python $script $target @Classic | Select-Object -Last 1
    if ($LASTEXITCODE -ne 0 -or -not $shown) { Fail 'the layout is not ready, so nothing was installed' }
    return "$shown".Trim()
}

function Invoke-Release([string[]]$Arguments) {
    Write-Host "> $Name $(if ($Arguments.Count) { $Arguments -join ' ' } else { '(upgrade)' })"
    & $Python $Pyz @Arguments
    if ($LASTEXITCODE -ne 0) { Fail "$(if ($Arguments.Count) { $Arguments[0] } else { 'upgrade' }) failed (exit $LASTEXITCODE)" }
}

$Python = Find-Python
if (-not (Get-Command herdr-app -ErrorAction SilentlyContinue)) {
    Fail 'herdr-app is not on PATH: install Herdr App (irm https://releases.herdr.dev/app/install.ps1 | iex), then open a new PowerShell window'
}
& herdr-app status > $null
if ($LASTEXITCODE -ne 0) { Fail 'Herdr App does not answer: open it, then run this again' }
$App = if ($env:HERDR_APP_HOME) { $env:HERDR_APP_HOME } else { [IO.Path]::Combine($HOME, '.config', 'herdr-app') }
$Mods = Join-Path $App 'mods'

$Temp = Join-Path ([IO.Path]::GetTempPath()) "$Name-$PID"
New-Item -ItemType Directory -Force -Path $Temp | Out-Null
# Releases before the encoding fix read the system code page on Windows; this run gives them UTF-8.
$utf8 = $env:PYTHONUTF8
$env:PYTHONUTF8 = '1'
try {
    $Pyz = $env:HERDR_STATUS_INDICATOR_PYZ
    if ($Pyz) {
        if (-not (Test-Path $Pyz)) { Fail "HERDR_STATUS_INDICATOR_PYZ names no file: $Pyz" }
    } else {
        $Pyz = Join-Path $Temp "$Name.pyz"
        # Windows' own curl.exe: in Windows PowerShell, curl is Invoke-WebRequest.
        $curl = if (Get-Command curl.exe -ErrorAction SilentlyContinue) { 'curl.exe' } else { 'curl' }
        & $curl -fsSL -o $Pyz "https://github.com/jermen/$Name/releases/latest/download/$Name.pyz"
        if ($LASTEXITCODE -ne 0) { Fail 'could not download the latest release' }
    }
    $version = & $Python -c "import sys, zipfile; print(zipfile.ZipFile(sys.argv[1]).read('VERSION').decode().strip())" $Pyz
    if ($LASTEXITCODE -ne 0) { Fail "$Pyz is not a release of $Name" }
    Write-Host "$Name $version"
    if (Test-Path ([IO.Path]::Combine($Mods, 'agents-with-usage', 'main.js'))) {
        Invoke-Release @()
    } else {
        $layout = Prepare-Layout @('agents', 'tabs')
        Invoke-Release @('client')
        Invoke-Release @('integrate', '--layout', $layout)
    }
} finally {
    $env:PYTHONUTF8 = $utf8
    Remove-Item -Recurse -Force $Temp -ErrorAction SilentlyContinue
}
}
