"""KeyLevels Pro - one launcher for both macOS and Windows.

The same folder runs on either system. Nothing here needs to be configured by hand:

  1. it detects the operating system it is running on,
  2. picks (or builds) the right Python environment for that system,
  3. on Windows it runs the read-only preflight first and stops with the reason if
     something is missing,
  4. then it starts app.py, which connects to MetaTrader 5 on its own.

Double-click `Start macOS.command` (macOS) or `Start Windows.cmd` (Windows); both call
this file. `run.command` and `Run Windows.cmd` are kept as thin aliases.

Read-only helpers for anyone testing on one OS:
    python launcher.py --detect          print the detected OS and what would be used
    python launcher.py --plan            show the steps for this OS without running them
"""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
APP_NAME = 'KeyLevels Pro'
NAME = 'keylevelspro'
MIN_WINDOWS_PYTHON = (3, 10)

# Interpreters tried on macOS, in order (same order run.command always used).
MAC_PYTHON = ('.venv/bin/python',
              '/Library/Frameworks/Python.framework/Versions/3.11/bin/python3',
              '/opt/homebrew/bin/python3',
              '/usr/local/bin/python3',
              'python3')
WIN_VENV = '.venv-win/Scripts/python.exe'


def detect_os(platform_name=None):
    """'windows', 'macos' or 'other' - read from the running interpreter."""
    text = (platform_name if platform_name is not None else sys.platform).lower()
    if text.startswith('win'):
        return 'windows'
    if text.startswith('darwin'):
        return 'macos'
    return 'other'


def os_label(key):
    return {'windows': 'Windows', 'macos': 'macOS'}.get(key, 'unsupported system')


def resolve(path):
    """A relative entry of MAC_PYTHON is relative to this folder; an absolute one is literal."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else HERE / candidate


def mac_python(look=resolve, run=subprocess.run):
    """First macOS interpreter that can already import the dashboard stack, or None."""
    for entry in MAC_PYTHON:
        path = look(entry)
        if not path.exists():
            continue
        try:
            ready = run([str(path), '-c', 'import mcp, webview'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        except OSError:
            ready = False
        if ready:
            return str(path)
    return None


def windows_ready_python():
    """The Windows venv interpreter if it is a 64-bit Python 3.10+."""
    path = resolve(WIN_VENV)
    if not path.exists():
        return None
    try:
        done = subprocess.run([str(path), '-c',
                               'import struct, sys; sys.exit(0 if struct.calcsize("P") == 8 '
                               'and sys.version_info >= %r else 1)' % (MIN_WINDOWS_PYTHON,)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    return str(path) if done.returncode == 0 else None


def steps(key, python=None):
    """The human-readable plan for one OS (also what --plan prints)."""
    if key == 'macos':
        return ['Detected macOS - use the Cocoa window (pywebview)',
                'Python: %s' % (python or 'build .venv (first run only) from python3'),
                'Start app.py - it connects to MetaTrader 5 over the ARIA MCP link automatically']
    if key == 'windows':
        return ['Detected Windows - use the Edge WebView2 window (pywebview)',
                'Python: %s' % (python or 'build .venv-win (first run only) from 64-bit Python 3.10+'),
                'Install requirements.txt into that environment if anything is missing',
                'Run win_preflight.py (read-only setup check) - stop if anything FAILs',
                'Start app.py - it connects to MetaTrader 5 (local terminal, then ARIA MCP) automatically']
    return ['Detected %s - KeyLevels Pro supports macOS and Windows only' % platform.system()]


def say(message):
    print('[%s] %s' % (APP_NAME, message), flush=True)


def prepare_macos():
    """Return the interpreter to use on macOS, building .venv on first run."""
    found = mac_python()
    if found:
        return found
    base = _which('python3') or _which('python')
    if not base:
        raise RuntimeError('Python 3 was not found. Install it from python.org, then run this again.')
    say('First run on macOS: building .venv (this happens once)...')
    venv = HERE / '.venv'
    _run_or_fail([base, '-m', 'venv', str(venv)], 'Could not create .venv')
    pip = str(venv / 'bin' / 'python')
    _run_or_fail([pip, '-m', 'pip', 'install', '--upgrade', 'pip'], 'Could not upgrade pip')
    _run_or_fail([pip, '-m', 'pip', 'install', '-r', str(HERE / 'requirements.txt')],
                 'Could not install requirements.txt')
    return pip


def prepare_windows():
    """Return the 64-bit interpreter to use on Windows, building .venv-win on first run."""
    ready = windows_ready_python()
    if ready:
        _ensure_windows_deps(ready)
        return ready
    venv = HERE / '.venv-win'
    if not (venv / 'Scripts' / 'python.exe').exists():
        say('First run on Windows: building .venv-win (this happens once)...')
        try:
            if _which('py'):
                _run([_which('py'), '-3.11-64', '-m', 'venv', str(venv)])
        except OSError:
            pass
        if not (venv / 'Scripts' / 'python.exe').exists():
            base = _which('python')
            if not base:
                raise RuntimeError('Install 64-bit Python 3.11 for Windows, then run this again.')
            _run_or_fail([base, '-m', 'venv', str(venv)], 'Could not create .venv-win')
    ready = windows_ready_python()
    if not ready:
        raise RuntimeError('This app needs 64-bit Python 3.10 or newer (3.11 x64 recommended).')
    _ensure_windows_deps(ready)
    return ready


def _ensure_windows_deps(python):
    probe = _run([python, '-c', 'import webview, mcp, MetaTrader5, PIL'])
    if probe.returncode == 0:
        return
    say('Installing requirements.txt into .venv-win (this happens once)...')
    _run_or_fail([python, '-m', 'pip', 'install', '-r', str(HERE / 'requirements.txt')],
                 'Could not install requirements.txt')


def preflight(python):
    """Windows only: the read-only setup check must not report a failure."""
    done = _run([python, str(HERE / 'win_preflight.py')])
    if done.returncode != 0:
        raise RuntimeError('The Windows setup check reported a FAIL above. Fix that line, then start again.')


def _which(name):
    from shutil import which
    return which(name)


def _run(argv):
    try:
        return subprocess.run(argv)
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 1, None, str(exc))


def _run_or_fail(argv, message):
    done = _run(argv)
    if done.returncode != 0:
        raise RuntimeError(message)


def main(argv=None):
    parser = argparse.ArgumentParser(description='%s launcher (macOS + Windows)' % APP_NAME)
    parser.add_argument('--detect', action='store_true', help='print the detected system and exit')
    parser.add_argument('--plan', action='store_true', help='print what would be done, run nothing')
    parser.add_argument('--no-preflight', action='store_true', help='skip the Windows setup check')
    args, passthrough = parser.parse_known_args(argv)
    if passthrough[:1] == ['--']:            # `launcher.py -- --check` passes the rest through
        passthrough = passthrough[1:]
    key = detect_os()

    if args.detect:
        python = (mac_python() if key == 'macos' else
                  windows_ready_python() if key == 'windows' else None)
        print('%s launcher: %s (%s %s), python: %s'
              % (APP_NAME, os_label(key), platform.system(), platform.release(), python or 'not set up yet'))
        return 0 if key in ('macos', 'windows') else 1

    if args.plan:
        print('%s launcher plan:' % APP_NAME)
        for line in steps(key, mac_python() if key == 'macos' else windows_ready_python() if key == 'windows' else None):
            print('  -', line)
        return 0 if key in ('macos', 'windows') else 1

    if key == 'other':
        say('This app supports macOS and Windows only (this is %s).' % platform.system())
        return 1

    try:
        python = prepare_macos() if key == 'macos' else prepare_windows()
        if key == 'windows' and not args.no_preflight:
            preflight(python)
    except RuntimeError as exc:
        say('Cannot start: %s' % exc)
        return 1

    say('Starting %s on %s...' % (APP_NAME, os_label(key)))
    os.chdir(str(HERE))
    return subprocess.run([python, str(HERE / 'app.py')] + passthrough).returncode


if __name__ == '__main__':
    raise SystemExit(main())
