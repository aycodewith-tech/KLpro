"""KeyLevels Pro on macOS and Windows: settings location, MT5 link choice, native window."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

# The earlier build of this app was called AYTRADES KEYLEVELS. Its folder and environment
# variable names are still read (never written) so an upgrade keeps every setting.
NEW_ENV = {'KEYLEVELS_STATE': 'AYTRADES_KEYLEVELS_STATE'}


def env(name, default=None):
    """Environment setting. New KEYLEVELS_* names win; the earlier AYTRADES_* names still work."""
    for key in (name, NEW_ENV.get(name, name.replace('KEYLEVELS_', 'AYTRADES_', 1))):
        value = os.environ.get(key)
        if value:
            return value
    return default


def state_path():
    override = env('KEYLEVELS_STATE')
    if override:
        return Path(override).expanduser()
    if sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
        return base / 'KeyLevels Pro' / 'state.json'
    return Path.home() / '.keylevelspro' / 'state.json'


def legacy_state_path():
    """Where the earlier build (AYTRADES KEYLEVELS) kept its settings."""
    if sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
        return base / 'AYTRADES KEYLEVELS' / 'state.json'
    return Path.home() / '.aytrades-keylevels' / 'state.json'


def migrate(dest=None):
    """One-time copy of the settings from the earlier build's folder.

    Never overwrites and never deletes: it only acts when the new file is missing and the
    old one exists. Returns the source path it copied from, or None when nothing was done.
    """
    if env('KEYLEVELS_STATE'):
        return None                                  # an explicit path was chosen; leave it alone
    dest = Path(dest) if dest is not None else state_path()
    legacy = legacy_state_path()
    if dest == legacy or dest.exists() or not legacy.exists():
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(legacy, dest)
    old_specs = legacy.parent / 'mcp_symbols.json'
    new_specs = dest.parent / 'mcp_symbols.json'
    if old_specs.exists() and not new_specs.exists():
        shutil.copy2(old_specs, new_specs)
    return legacy


def device_info():
    arch = platform.machine() or 'Unknown architecture'
    model = ''
    if sys.platform == 'darwin':
        name = 'macOS'
        version = platform.mac_ver()[0]
        try:
            model = subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'], text=True, timeout=2).strip()
        except (OSError,subprocess.SubprocessError):
            pass
    elif sys.platform == 'win32':
        name = 'Windows'
        version = platform.release()
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\BIOS') as key:
                model = str(winreg.QueryValueEx(key, 'SystemProductName')[0]).strip()
        except (ImportError, OSError):
            pass
    else:
        name, version = platform.system(), platform.release()
    return {'os':name,'version':version,'architecture':arch,'model':model or 'Model unavailable'}


def effective_mode(mode):
    """The connection mode that can really run on THIS system.

    A saved choice that cannot work here falls back to 'auto' so the app still connects
    by itself on first launch: MCP picked on a machine with no ARIA MetaTrader entry, or
    Local picked on macOS (direct terminal access is Windows only).
    """
    mode = mode if mode in ('auto', 'local', 'mcp') else 'auto'
    if mode == 'local' and sys.platform != 'win32':
        return 'auto'
    if mode == 'mcp':
        try:
            import link_status
            entry, _why = link_status.mcp_entry()
        except Exception:                                   # noqa: BLE001 - never block a launch
            entry = None
        if entry is None:
            return 'auto'
    return mode


def connection_order(mode):
    if mode == 'auto':
        return ('local','mcp') if sys.platform == 'win32' else ('mcp',)
    return (mode,)


def webview_gui():
    return {'win32':'edgechromium','darwin':'cocoa'}.get(sys.platform)
