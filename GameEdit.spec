# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('ui', 'ui'),
        ('app/data/games.json', 'app/data'),
        ('app/data/game_hubs.json', 'app/data'),
        ('app/data/pro_players.json', 'app/data'),
        ('app/data/crosshair_catalog.json', 'app/data'),
        ('app/data/monetization.json', 'app/data'),
        ('app/data/oauth.dat', 'app/data'),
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

# Strip unused non-x64 runtimes, XML docs, and Android JAR from PyInstaller bundle
_DROP_SUBSTRS = (
    'python.runtime.xml',
    'pywebview-android.jar',
    'runtimes\\win-arm64\\',
    'runtimes/win-arm64/',
    'runtimes\\win-x86\\',
    'runtimes/win-x86/',
    'clr_loader\\ffi\\dlls\\x86\\',
    'clr_loader/ffi/dlls/x86/',
    'webbrowserinterop.x86.dll',
)


def _keep_toc_entry(entry):
    dest = str(entry[0]).lower()
    return not any(tok in dest for tok in _DROP_SUBSTRS)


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
