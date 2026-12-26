"""The licence of everything in a packaged build, shown under Settings > Licences.

PiNT_Live.spec passes in the names of what it bundled, so the notices match the
build. Use Python's installed licence, including Windows-specific notices.
The licences folder has Python's supplementary notices from docs.python.org,
the parts inside Qt from doc.qt.io and pySerial's licence.
"""

from __future__ import annotations

import platform
import re
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

_TEXTS = Path(__file__).with_name("licences")
_LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice)", re.IGNORECASE)
_ELSEWHERE = {"pint-live", "PySide6_Essentials", "shiboken6"}      # each has a section of its own

_INTRO = """\
PiNT Live includes the software below, each part under its own licence. It was packaged with
PyInstaller, whose licence sets no conditions on the programs it packages.
"""

_QT = """\
PiNT Live uses Qt and Qt for Python (PySide6 and Shiboken), unmodified, under version 3 of the
GNU Lesser General Public License. Copyright (C) The Qt Company Ltd and other contributors.

Their source code is at https://download.qt.io/official_releases/qt/ and
https://download.qt.io/official_releases/QtForPython/. PiNT Live's own source code includes
its build scripts, so you can rebuild it with another version of Qt.
"""


def _text(name: str) -> str:
    return (_TEXTS / name).read_text(encoding="utf-8").strip("\n")


def _python_licence() -> str:
    folder = Path(sys.base_prefix) if sys.platform == "win32" else Path(sysconfig.get_path("stdlib"))
    licence = (folder / "LICENSE.txt").read_text(encoding="utf-8").strip()
    if not licence:
        raise RuntimeError("The Python licence is empty")
    return licence + "\n\n" + _text("python.txt")


def _packages(bundled) -> list[metadata.Distribution]:
    """The installed packages that these modules and libraries came from."""
    owners = metadata.packages_distributions()
    roots = {re.split(r"[./\\]", name)[0] for name in bundled}
    names = {owner for root in roots for owner in owners.get(root, ())} - _ELSEWHERE
    return [metadata.distribution(name) for name in sorted(names, key=str.casefold)]


def _own_licence(package: metadata.Distribution) -> str:
    files = sorted(
        (file for file in package.files or () if ".dist-info/" in file.as_posix() and _LICENCE_FILE.search(file.name)),
        key=lambda file: file.as_posix(),
    )
    return "\n\n".join(file.read_text(encoding="utf-8").strip("\n") for file in files)


def notices(bundled) -> str:
    """Every notice as one text. Raises if a bundled package has no licence to show."""
    sections = [("PiNT Live", (_TEXTS.parents[1] / "LICENSE").read_text(encoding="utf-8").strip("\n"))]
    for package in _packages(bundled):
        name = package.metadata["Name"]
        text = _own_licence(package) or (_text("pyserial.txt") if name == "pyserial" else "")
        if not text:
            raise RuntimeError(f"No licence was found for {name}")
        sections.append((f"{name} {package.version}", text))
    qt = metadata.version("PySide6-Essentials")
    sections += [
        (f"Python {platform.python_version()} and the parts inside it", _python_licence()),
        (f"Qt {qt} and Qt for Python {qt}",
         "\n\n\n".join((_QT.strip("\n"), _text("lgpl-3.0.txt"), _text("gpl-3.0.txt")))),
        ("Parts inside Qt", _text("qt-parts.txt")),
    ]
    contents = "\n".join(f"  {title}" for title, _ in sections)
    line = "=" * 60
    return "\n\n\n".join(
        [f"{_INTRO}\n{contents}", *(f"{line}\n{title}\n{line}\n\n{text}" for title, text in sections)]) + "\n"
