# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs

from pathlib import Path
notices = [('build/notices', 'licenses')] if Path('build/notices').is_dir() else []
hiddenimports = []
hiddenimports += collect_submodules('winrt')


a = Analysis(
    ['luma.py'],
    pathex=[],
    binaries=collect_dynamic_libs('ctranslate2'),
    datas=notices + collect_data_files('rapidocr_onnxruntime') + [('models.json','.')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Luma-Windows-x64',
    version='version.txt',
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
    icon=['luma.ico'],
)
