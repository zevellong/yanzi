"""Window preferences, persisted defaults and the interactive settings panel."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

LAB = Path(__file__).resolve().parent
LEGACY = (
    Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "yanzi/settings.json"
)
AGENT_CHOICES = ("last", "codex", "claude", "agy")
LANGUAGES = ("zh", "en", "auto")
CONFIG = LEGACY.with_suffix(".toml")
KEYS = LEGACY.with_name("keymap.toml")
from yanzi_cli.preview import quality
from yanzi_cli.workspace import keymap as km
from yanzi_cli.workspace import themes
from yanzi_cli.workspace.i18n import language as language
from yanzi_cli.workspace.i18n import localize as localize

DEFAULTS = {
    "preview": quality.DEFAULTS.copy(),
    "theme": themes.DEFAULT,
    "background": True,
    "default_agent": "last",
    "terminal_browser": [],
    "hints": True,
    "language": "auto",
    "side_width": 40,
    "hidden": False,
    "natural": True,
    "remember_focus": True,
    "count_prefix": False,
    "mouse_pages": True,
    "html_text": False,
    "pdf_text": False,
    "codex_speed": None,
}


def validate(p):
    p["preview"] = quality.preferences(p.get("preview", {}))
    if any(type(p[k]) is not bool for k, v in DEFAULTS.items() if type(v) is bool):
        raise ValueError("Expected boolean preference")
    if not isinstance(p["theme"], str) or p["theme"] not in themes.THEMES:
        raise ValueError("Unknown preview theme")
    browser = p["terminal_browser"]
    speed = p["codex_speed"]
    if (
        not isinstance(browser, list)
        or not all(isinstance(a, str) and a and "\0" not in a for a in browser)
        or p["default_agent"] not in AGENT_CHOICES
        or p["language"] not in LANGUAGES
        or type(p["side_width"]) is not int
        or not 20 <= p["side_width"] <= 75
        or (
            speed is not None
            and (type(speed) not in (int, float) or not 0.1 <= speed <= 20)
        )
    ):
        raise ValueError("Invalid settings")
    return p


def effective():
    sock = os.getenv("YANZI_SOCKET")
    if sock and (path := Path(sock).with_name("effective.json")).is_file():
        return json.loads(path.read_text())
    return None


def load():
    if snapshot := effective():
        return {**copy.deepcopy(DEFAULTS), **snapshot["prefs"]}
    for path in (CONFIG, LEGACY):
        try:
            raw = (tomllib.loads if path == CONFIG else json.loads)(path.read_text())
            if not isinstance(raw, dict):
                raise TypeError("Expected settings table")
            return validate({k: raw.get(k, v) for k, v in DEFAULTS.items()})
        except FileNotFoundError:
            continue
        except (OSError, TypeError, ValueError) as exc:
            print(f"yanzi: ignoring {path.name}: {exc}", file=sys.stderr)
    return copy.deepcopy(DEFAULTS)


def load_keys():
    if snapshot := effective():
        return snapshot["keys"]
    keys = copy.deepcopy(km.DEFAULTS)
    try:
        data = tomllib.loads(KEYS.read_text())

        def visit(scope, items):
            if scope and scope not in keys:
                raise ValueError("Unknown scope: " + scope)
            for k, v in items.items():
                if isinstance(v, dict):
                    visit((scope + "." if scope else "") + k, v)
                elif scope and isinstance(v, str):
                    if v or scope == "leader":
                        keys[scope].pop(k, None)
                        keys[scope][k] = v
                    else:
                        keys[scope].pop(k, None)
                else:
                    raise ValueError("Invalid key binding")

        if "global" in data:
            keys["global"].clear()
        visit("", data)
        km.validate(keys)
    except FileNotFoundError:
        pass
    except (TypeError, OSError, ValueError) as exc:
        print(f"yanzi: ignoring keymap.toml: {exc}", file=sys.stderr)
        return copy.deepcopy(km.DEFAULTS)
    return keys


def read():
    p = load()
    return p["background"], p["terminal_browser"]


def atomic(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(text)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def snapshot(sock, p, keys):
    atomic(
        Path(sock).with_name("effective.json"), json.dumps({"prefs": p, "keys": keys})
    )


def config_text(p, keys):
    validate(p)
    km.validate(keys)
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    prefs = "".join(
        f"{k} = {dump(v)}\n" for k, v in p.items() if k in DEFAULTS and k != "preview" and v is not None
    )
    prefs += "\n[preview]\n" + "".join(f"{k} = {dump(v)}\n" for k,v in p["preview"].items())
    maps = ""
    for scope, entries in keys.items():
        default = {} if scope == "global" else km.DEFAULTS[scope]
        changed = {
            a
            for a in entries.values()
            if [k for k, v in entries.items() if v == a]
            != [k for k, v in default.items() if v == a]
        }
        changes = {k: v for k, v in entries.items() if v in changed}
        changes.update({k: "" for k in default if k not in entries})
        if changes:
            maps += (
                f"[{scope}]\n"
                + "".join(f"{dump(k)} = {dump(v)}\n" for k, v in changes.items())
                + "\n"
            )
    tomllib.loads(prefs)
    tomllib.loads(maps)
    return prefs, maps


def native_speed():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    try:
        with (home / "config.toml").open("rb") as f:
            return float(tomllib.load(f)["tui"]["mouse_scroll_speed"])
    except (OSError, ValueError, TypeError, KeyError):
        return 1.0


def speed_args(p):
    if p["codex_speed"] is None:
        return []
    return ["-c", f"tui.mouse_scroll_speed={float(p['codex_speed'])}"]


def bindings(p, host, agents, sidebar, keys, old=(), *, lab=LAB):
    from yanzi_cli.workspace.bindings import generate
    return generate(dict(p, lang=language(p)), keys, host, agents, sidebar, old, lab=lab)


def save(p, keys):
    prefs, maps = config_text(p, keys)
    inside = os.getenv("YANZI_SOCKET")
    if inside:

        def tm(*args, data=None):
            return subprocess.run(
                ["tmux", "-S", inside, *args],
                input=data,
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            ).stdout.strip()

        old = effective()
        host, agents, sidebar = tm(
            "display", "-p", "#{@host} #{@agents} #{@sidebar}"
        ).split()
        script = bindings(
            p, host, agents == "1", sidebar == "1", keys, old["keys"]["global"]
        )
        if p["hints"] != old["prefs"]["hints"]:
            script += "set -g status " + ("on" if p["hints"] else "off") + "\n"
        tm("source-file", "-n", "-", data=script)
    previous = KEYS.read_text() if KEYS.exists() else None
    atomic(KEYS, maps)
    try:
        atomic(CONFIG, prefs)
    except OSError:
        if previous is None:
            KEYS.unlink(missing_ok=True)
        else:
            atomic(KEYS, previous)
        raise
    if inside:
        snapshot(inside, p, keys)
        tm("source-file", "-", data=script)
        from yanzi_cli.workspace import hub
        root=Path(inside).parent
        for w in hub.windows(root):
            hub.send(root,w.main,b"preferences")


def edit(direct=False):
    from yanzi_cli.workspace.editor import run as editor_run
    editor_run(
        load(), load_keys(), save, direct=direct
    )


if __name__ == "__main__":
    edit()
