# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('ui', 'ui'),
        ('app/data/ads.json', 'app/data'),
        ('app/data/games.json', 'app/data'),
        ('app/data/game_hubs.json', 'app/data'),
        ('app/data/pro_players.json', 'app/data'),
        ('app/data/crosshair_catalog.json', 'app/data'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        '_tkinter',
        'unittest',
        'pytest',
        'pydoc',
        'doctest',
        'pdb',
        'turtle',
        'idlelib',
        'lib2to3',
        'xmlrpc',
        'ftplib',
        'imaplib',
        'poplib',
        'smtplib',
        'telnetlib',
        'sqlite3',
        'curses',
        'setuptools',
        'pkg_resources',
        'cffi._shimmed_dist_utils',
        'packaging',
        'asyncio',
        'multiprocessing',
        'statistics',
        'decimal',
        '_decimal',
        '_pydecimal',
        'fractions',
        'lzma',
        '_lzma',
        'bz2',
        '_bz2',
        'tarfile',
    ],
    noarchive=False,
    optimize=1,
)

# Strip unused XML docs, Android JAR, x86-only interop/clr DLLs, and inactive locale files
# from the PyInstaller bundle (all locale files remain preserved in the repo under ui/locales/).
# NOTE: Keep webview/lib/runtimes/win-{arm64,x64,x86}/ because pywebview's edgechromium.py
# unconditionally calls interop_dll_path() for all three architectures on import.
_DROP_SUBSTRS = (
    'python.runtime.xml',
    'pywebview-android.jar',
    'clr_loader\\ffi\\dlls\\x86\\',
    'clr_loader/ffi/dlls/x86/',
    'webbrowserinterop.x86.dll',
)
_ACTIVE_LOCALE_FILES = {'en.json'}


def _keep_toc_entry(entry):
    dest = str(entry[0]).lower().replace('\\', '/')
    if any(tok in dest for tok in _DROP_SUBSTRS):
        return False
    if dest.startswith('ui/locales/') and dest.endswith('.json'):
        return dest.rsplit('/', 1)[-1] in _ACTIVE_LOCALE_FILES
    return True


a.binaries = [e for e in a.binaries if _keep_toc_entry(e)]
a.datas = [e for e in a.datas if _keep_toc_entry(e)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GameEdit',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,
    icon=['ui\\assets\\app_icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='GameEdit',
)

# Ship .NET Framework host config next to GameEdit.exe so pythonnet/WebView2 DLLs
# load cleanly even from low-integrity, downloaded, or network-marked directories.
import os
import shutil

_netfx_cfg = os.path.join(SPECPATH, 'installer', 'GameEdit.exe.config')
if os.path.isfile(_netfx_cfg):
    shutil.copy2(_netfx_cfg, os.path.join(DISTPATH, 'GameEdit', 'GameEdit.exe.config'))
