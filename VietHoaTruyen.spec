# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [('tessdata', 'tessdata'), ('fonts', 'fonts')]
binaries = []
hiddenimports = ['chuong_mau', 'utils.image_utils'] + collect_submodules('crawler')
tmp_ret = collect_all('rapidocr_onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('tesserocr')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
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
    [],
    exclude_binaries=True,
    name='VietHoaTruyen',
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
)
import os
import shutil

_dist_out = os.path.join('dist', 'VietHoaTruyen', 'comic_output')
_bak_out = os.path.join('build', '_comic_output_bak')
if os.path.isdir(_dist_out) and not os.path.exists(_bak_out):
    os.makedirs('build', exist_ok=True)
    shutil.move(_dist_out, _bak_out)

try:
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name='VietHoaTruyen',
    )
finally:
    if os.path.isdir(_bak_out) and os.path.isdir(os.path.join('dist', 'VietHoaTruyen')) and not os.path.exists(_dist_out):
        shutil.move(_bak_out, _dist_out)
