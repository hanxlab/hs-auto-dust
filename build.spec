# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for HearthstoneAutoDust single-file Windows exe."""

import os

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("assets/templates", "assets/templates"),
        ("assets/qr", "assets/qr"),
        ("assets/app_icon.ico", "assets"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "scipy",
        "pandas",
        "pytest",
        "unittest",
        "PIL.AvifImagePlugin",
        "PIL.WebPImagePlugin",
        "PIL.ImageFont",
        "PIL.ImageCms",
    ],
    noarchive=False,
)

# Strip unused heavy native binaries (FFmpeg video I/O and unused Pillow codecs)
_EXCLUDED_BINARY_PREFIXES = (
    "opencv_videoio_ffmpeg",
    "_avif.",
    "_webp.",
    "_imagingft.",
    "_imagingcms.",
)
a.binaries = [
    entry
    for entry in a.binaries
    if not os.path.basename(entry[0]).lower().startswith(_EXCLUDED_BINARY_PREFIXES)
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="HearthstoneAutoDust",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon="assets/app_icon.ico",
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
