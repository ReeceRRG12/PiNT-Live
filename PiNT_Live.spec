# -*- mode: python ; coding: utf-8 -*-
"""Native Windows portable EXE and macOS .app builds.

Run scripts/build_release.py to build, smoke-test and package release assets.
PyInstaller must run on the target OS/architecture; it is not a cross-compiler.
"""

import re
import runpy
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = Path(SPECPATH)
version = runpy.run_path(str(root / "pint_live" / "__init__.py"))["__version__"]
licences = runpy.run_path(str(root / "scripts" / "licences.py"))
assets = root / "pint_live" / "ui" / "assets"
is_macos = sys.platform == "darwin"

a = Analysis(
    [str(root / "scripts" / "desktop_entrypoint.py")],
    pathex=[str(root)],
    binaries=[],
    datas=(
        collect_data_files("ntc_templates")
        # ntc_templates and invoke read importlib.metadata at import time.
        # Include Netmiko's dependency metadata, including platform markers.
        + copy_metadata("netmiko", recursive=True)
        + [(str(assets / "pint-live.png"), "pint_live/ui/assets")]
    ),
    hiddenimports=collect_submodules("netmiko"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest", "doctest", "tkinter", "PIL", "setuptools", "PySide6.QtNetwork"],
    noarchive=False,
)

# PyInstaller adds every Qt plugin and translation in case an app needs it, and
# the libraries behind them. PiNT Live draws its own widgets, icons and PNGs.
unused_qt = re.compile(
    r"^QtNetwork$|^PySide6.*("
    r"Qt6?(Network|OpenGL|Pdf|Qml|Quick|VirtualKeyboard)|opengl32sw|d3dcompiler|/translations/|"
    r"/plugins/(generic|iconengines|imageformats|networkinformation|platforminputcontexts|tls)/|"
    r"/platforms/\w*(direct2d|minimal|offscreen))",
    re.IGNORECASE,
)
for bundled in (a.binaries, a.datas):
    bundled[:] = [item for item in bundled if not unused_qt.search(item[0].replace("\\", "/"))]

notices = Path(workpath) / "licences.txt"
notices.write_text(licences["notices"](item[0] for item in [*a.pure, *a.binaries]), encoding="utf-8")
a.datas.append(("pint_live/ui/assets/licences.txt", str(notices), "DATA"))

pyz = PYZ(a.pure)

# macOS uses an onedir bundle: no extraction on every launch, and compatible
# with future Developer ID signing. Windows keeps the single-file workflow.
exe = EXE(
    pyz,
    a.scripts,
    [] if is_macos else a.binaries,
    [] if is_macos else a.datas,
    [],
    exclude_binaries=is_macos,
    name="PiNT Live",
    icon=str(assets / ("pint-live.icns" if is_macos else "pint-live.ico")),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if is_macos:
    coll = COLLECT(
        exe, a.binaries, a.datas,
        strip=False, upx=False, name="PiNT Live",
    )
    app = BUNDLE(
        coll,
        name="PiNT Live.app",
        icon=str(assets / "pint-live.icns"),
        bundle_identifier="com.pintlive.desktop",
        version=re.match(r"\d+\.\d+\.\d+", version).group(),
        info_plist={
            "CFBundleDisplayName": "PiNT Live",
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": "12.0",       # Qt 6.9's own minimum
            "NSHighResolutionCapable": True,
            "NSLocalNetworkUsageDescription": (
                "PiNT Live connects to switches you select to read network data."
            ),
        },
    )
