"""User defaults for the optional terminal shortcut bar."""

import json
import os
import tempfile
from pathlib import Path

PREFS = (
    Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "yanzi"
    / "viewer.json"
)


def preferences():
    try:
        data = json.loads(PREFS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise TypeError("Settings must be an object")
    return data


def default():
    try:
        return "off" if preferences().get("shortcut_bar") is False else "on"
    except (TypeError, ValueError, OSError):
        return "on"


def save(value):
    if value not in ("on", "off"):
        raise ValueError
    data = preferences()
    data["shortcut_bar"] = value == "on"
    PREFS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=PREFS.parent, delete=False
    ) as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    try:
        os.replace(f.name, PREFS)
    finally:
        Path(f.name).unlink(missing_ok=True)
