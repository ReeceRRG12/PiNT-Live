"""Per-user preferences, separate from the app and any switch data."""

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
    # Named when it held only the update preference, which versions since v0.8.0 read.
    return base / "PiNT Live" / "updates.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Invalid preferences")
    return data


def _load(name: str):
    try:
        return _read(_path()).get(name)
    except (OSError, ValueError, RuntimeError):
        return None


def _save(name: str, value) -> None:
    path = _path()
    data = _read(path)
    data[name] = value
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


def automatic_checks() -> bool:
    return _load("check_on_launch") is True


def save_automatic_checks(enabled: bool) -> None:
    _save("check_on_launch", enabled)


def appearance(choices, default: str) -> str:
    saved = _load("appearance")
    return saved if saved in choices else default


def save_appearance(choice: str) -> None:
    _save("appearance", choice)
