"""Per-user launch preference, separate from the app and any switch data."""

import json
import os
import sys
import tempfile
from pathlib import Path


def _path() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "PiNT Live" / "updates.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Invalid update preferences")
    return data


def automatic_checks() -> bool:
    try:
        return _read(_path()).get("check_on_launch") is True
    except (OSError, ValueError, RuntimeError):
        return False


def save_automatic_checks(enabled: bool) -> None:
    path = _path()
    data = _read(path)
    data["check_on_launch"] = enabled
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    pending = Path(temp.name)
    try:
        with temp:
            json.dump(data, temp)
            temp.write("\n")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
