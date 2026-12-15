# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


project_root = Path.cwd()
backend_dir = project_root / "backend"

hiddenimports = []
hiddenimports += collect_submodules("report_studio")
hiddenimports += collect_submodules("questionnaire_report")
hiddenimports += collect_submodules("openpyxl")
hiddenimports += collect_submodules("et_xmlfile")

datas = []
datas += collect_data_files("openpyxl")

a = Analysis(
    [str(backend_dir / "launch.py")],
    pathex=[str(backend_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WorkSurfaceBackend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="WorkSurfaceBackend",
)
