# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

PROJECT_ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))

EXCLUDED_MODULES = [
    'tkinter',
    '_tkinter',
    'tcl',
    'tk',
    'PIL',
    'unittest',
    'pydoc',
    'doctest',
    'webview.platforms.qt',
    'webview.platforms.gtk',
    'webview.platforms.cocoa',
    'webview.platforms.android',
    'qtpy',
    'PySide6',
    'shiboken6',
    'PyQt5',
    'PyQt6',
]


def _is_excluded_import(module_name):
    return any(
        module_name == item or module_name.startswith(f'{item}.')
        for item in EXCLUDED_MODULES
    )


datas = [(os.path.join(PROJECT_ROOT, 'npi_app.ico'), '.')]
binaries = []
hiddenimports = []
tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]
hiddenimports += [item for item in tmp_ret[2] if not _is_excluded_import(item)]
tmp_ret = collect_all('pythonnet')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    [os.path.join(PROJECT_ROOT, 'launcher.py')],
    pathex=[PROJECT_ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='NPI Data Collection',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[os.path.join(PROJECT_ROOT, 'npi_app.ico')],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='NPI Data Collection',
)
