"""Window preferences, persisted defaults and the interactive settings panel."""

import copy
import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

LAB = Path(__file__).resolve().parent
LEGACY = (
    Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "yanzi/settings.json"
)
AGENT_CHOICES = ("last", "codex", "claude", "agy")
LANGUAGES = ("zh", "en", "auto")
CONFIG = LEGACY.with_suffix(".toml")
KEYS = LEGACY.with_name("keymap.toml")
km = runpy.run_path(str(LAB / "keymap.py"))
themes = runpy.run_path(str(LAB / "themes.py"))
DEFAULTS = {
    "theme": themes["DEFAULT"],
    "background": True,
    "default_agent": "last",
    "terminal_browser": [],
    "hints": True,
    "language": "zh",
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


def language(p):
    if p["language"] != "auto":
        return p["language"]
    locale = os.getenv("LC_ALL") or os.getenv("LC_MESSAGES") or os.getenv("LANG", "")
    return "zh" if locale.lower().startswith("zh") else "en"


def validate(p):
    if any(type(p[k]) is not bool for k, v in DEFAULTS.items() if type(v) is bool):
        raise ValueError("Expected boolean preference")
    if not isinstance(p["theme"], str) or p["theme"] not in themes["THEMES"]:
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
        return {**DEFAULTS, **snapshot["prefs"]}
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
    keys = copy.deepcopy(km["DEFAULTS"])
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
        km["validate"](keys)
    except FileNotFoundError:
        pass
    except (TypeError, OSError, ValueError) as exc:
        print(f"yanzi: ignoring keymap.toml: {exc}", file=sys.stderr)
        return copy.deepcopy(km["DEFAULTS"])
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
    km["validate"](keys)
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    prefs = "".join(
        f"{k} = {dump(v)}\n" for k, v in p.items() if k in DEFAULTS and v is not None
    )
    maps = ""
    for scope, entries in keys.items():
        default = {} if scope == "global" else km["DEFAULTS"][scope]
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


# Only translate static tmux templates. Never interpolate user-provided text.
LABELS = {
    "返回会话列表": "Back to sessions",
    "确认目录": "Confirm directory",
    "选择会话": "Select session",
    "会话说明": "Sessions",
    "新建": "New",
    "退出": "Quit",
    "输入": "Input",
    "输出": "Output",
    "切换": "Cycle",
    "会话": "Sessions",
    "子代理": "Agents",
    "链接": "Links",
    "侧聊": "Chat",
    "设置": "Settings",
    "提示": "Hints",
    "帮助": "Help",
    "取消": "Cancel",
    "未绑定": "Unbound",
    "恢复预览": "Restore preview",
}


def localize(text, p):
    if language(p) == "en":
        for zh, en in LABELS.items():
            text = text.replace(zh, en)
    return text


def bindings(p, host, agents, sidebar, keys, old=()):
    generate = runpy.run_path(str(LAB / "bindings.py"))["generate"]
    return generate(dict(p, lang=language(p)), keys, host, agents, sidebar, old)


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
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.settimeout(0.25)
            try:
                client.sendto(b"preferences", str(Path(inside).with_name("side")))
            except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
                pass


def edit(direct=False):
    runpy.run_path(str(LAB / "editor.py"))["run"](
        load(), load_keys(), save, direct=direct
    )


if __name__ == "__main__":
    edit()
