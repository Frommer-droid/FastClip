# -*- coding: utf-8 -*-
import os
import sys
from pathlib import Path

import PySide6

block_cipher = None

# ========================================================
# 🔧 CONFIGURATION SECTION
# ========================================================
APP_NAME = "FastClip"
MAIN_SCRIPT = "fastclip.pyw"
ICON_FILE = "logo.ico"

# List of hidden imports (modules that PyInstaller cannot detect)
HIDDEN_IMPORTS = []

# List of extra data files to include INSIDE the exe (src, dst)
ADDED_FILES = []
# ========================================================

spec_path = os.path.abspath(sys.argv[0])
spec_dir = os.path.dirname(spec_path)
project_root = os.path.abspath(os.path.join(spec_dir, ".."))

# Resolve paths
script_path = os.path.join(project_root, MAIN_SCRIPT)
icon_path = os.path.join(project_root, ICON_FILE) if ICON_FILE else None

# Collect resources for specific libraries if needed
# Example: tmp_ret = collect_all('some_lib')
# datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

added_files = ADDED_FILES + [
    (os.path.join(project_root, "VERSION"), "."),
]

a = Analysis(
    [script_path],
    pathex=[project_root],
    binaries=[],
    datas=added_files,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Reject foreign inputs before replacing any runtime DLLs.
trusted_roots = [
    Path(root).resolve() for root in
    (project_root, sys.prefix, sys.base_prefix, os.environ["SystemRoot"])
]
for dest, source, _ in a.binaries:
    path = Path(source).resolve(strict=True)
    if not any(path.is_relative_to(root) for root in trusted_roots):
        raise RuntimeError(f"Untrusted binary: {dest} <- {source}")

qt_dir = Path(PySide6.__file__).resolve().parent
runtime = {
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll",
}
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in runtime]
for name in sorted(runtime):
    dll = (qt_dir / name).resolve(strict=True)
    if dll.parent != qt_dir or not qt_dir.is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError(f"Unexpected Qt runtime location: {dll}")
    a.binaries.append((name, str(dll), "BINARY"))

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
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
    icon=icon_path,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name=APP_NAME,
)

