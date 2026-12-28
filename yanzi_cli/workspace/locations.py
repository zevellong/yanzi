"""Shared directory chooser and literal path completion for new agent windows."""

import curses
import os
from contextlib import suppress
from pathlib import Path

from rich.cells import cell_len, set_cell_size

from yanzi_cli.agents import AGENTS, HOSTS, indexes
from yanzi_cli.workspace import projects

ENTER = ("\n", "\r", curses.KEY_ENTER)
HISTORY = object()


def candidates(value):
    """Prefer exact prefixes, then fuzzy matches in the same directory."""
    if value == "~":
        return ["~/"]
    prefix = value[: value.rfind("/") + 1]
    leaf = value[len(prefix) :]
    found = []
    with os.scandir(os.path.expanduser(prefix or ".")) as entries:
        for e in entries:
            name = e.name
            if (
                name.startswith(".") and not leaf.startswith(".")
            ) or not name.isprintable():
                continue
            folded = name.casefold()
            letters = iter(folded)
            if name.startswith(leaf):
                rank = 0
            elif folded.startswith(leaf.casefold()):
                rank = 1
            elif leaf and all(c in letters for c in leaf.casefold()):
                rank = 2
            else:
                continue
            with suppress(OSError):
                if e.is_dir():
                    found.append((rank, folded, prefix + name + "/"))
    return [path for _, _, path in sorted(found)]


def tail(text, width):
    if cell_len(text) <= width:
        return text
    used = 1
    for i in range(len(text) - 1, -1, -1):
        used += cell_len(text[i])
        if used > width:
            return "…" + text[i + 1 :]
    return text


def mouse(key, first, top, size):
    if key != curses.KEY_MOUSE:
        return key, None
    try:
        _, x, y, _, buttons = curses.getmouse()
    except curses.error:
        return None, None
    if buttons & curses.BUTTON4_PRESSED:
        return curses.KEY_UP, None
    if buttons & getattr(curses, "BUTTON5_PRESSED", 0):
        return curses.KEY_DOWN, None
    if buttons & (curses.BUTTON1_RELEASED | curses.BUTTON1_CLICKED):
        if first <= y < first + size:
            return "\n", top + y - first
        if y == 1:
            return ("agent", x), None
    return None, None


def editor(screen, title, tr, active, accent):
    from yanzi_cli.workspace.sessions import read_key, short

    value, matches, index, notice = "", [], -1, ""
    pending = None
    screen.timeout(-1)
    while True:
        put, h, w = frame(screen)
        put(1, title, accent)
        put(3, "› " + tail(value, max(1, w - 8)) + "▏", accent)
        page = max(1, h - 8)
        top = max(0, min(index - page // 2, len(matches) - page))
        for i, path in enumerate(matches[top : top + page], top):
            put(
                5 + i - top,
                ("› " if i == index else "  ") + path.rstrip("/").split("/")[-1] + "/",
                active if i == index else 0,
            )
        put(
            h - 3,
            notice or tr("相对路径基于 ", "Relative to ") + short(os.getcwd()),
            accent if notice else curses.A_DIM,
        )
        put(
            h - 2,
            tr(
                "目录不存在，创建并使用？ y 确认  Esc 取消",
                "Create this directory?  y Yes  Esc Cancel",
            )
            if pending
            else tr(
                "Tab 补全  ↑↓ 选择  Enter 使用  Ctrl+U 清空  Esc 返回",
                "Tab Complete  ↑↓ Select  Enter Use  Ctrl+U Clear  Esc Back",
            ),
        )
        screen.refresh()
        key = read_key(screen)
        if key in (None, curses.KEY_RESIZE):
            continue
        notice = ""
        if key in ("\x03", "\x04"):
            raise KeyboardInterrupt
        if pending:
            directory, pending = pending, None
            if key not in ("y", "Y"):
                continue
            try:
                directory.mkdir(parents=True, exist_ok=True)
                if directory.is_dir() and os.access(directory, os.X_OK):
                    return str(directory.resolve(strict=True))
            except (OSError, ValueError, RuntimeError):
                pass
            notice = tr("无法创建目录", "Cannot create directory")
            continue
        key, clicked = mouse(key, 5, top, min(page, len(matches)))
        if clicked is not None:
            index = clicked
        if key == "\x1b":
            return None
        if key in ("\t", curses.KEY_UP, curses.KEY_DOWN, curses.KEY_BTAB):
            if key == "\t" and index >= 0:
                value = matches[index]
                matches, index = [], -1
                continue
            if not matches:
                try:
                    matches = candidates(value)
                except (ValueError, OSError):
                    matches = []
                if not matches:
                    notice = tr("无匹配目录", "No matching directory")
                    continue
                if key == "\t":
                    common = os.path.commonprefix(matches)
                    if len(matches) == 1 or (
                        common.startswith(value) and common != value
                    ):
                        value = common
                        if len(matches) == 1:
                            matches = []
                        continue
            if key in (curses.KEY_UP, curses.KEY_BTAB):
                index = (max(index, 0) - 1) % len(matches)
            else:
                index = (index + 1) % len(matches)
            continue
        if key in ENTER:
            value = matches[index] if index >= 0 else value
            matches, index = [], -1
            try:
                if not value:
                    raise ValueError
                directory = Path(value).expanduser()
                if not directory.exists():
                    pending = directory
                    continue
                if directory.is_dir() and os.access(directory, os.X_OK):
                    return str(directory.resolve(strict=True))
            except (OSError, ValueError, RuntimeError):
                pass
            notice = tr(
                "目录不可用，请检查路径和权限", "Check the directory and permissions"
            )
            continue
        if key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            value = value[:-1]
        elif key == "\x15":
            value = ""
        elif key == "\x17":
            value = value[: value.rstrip("/").rfind("/") + 1] or (
                "/" if value.startswith("/") else ""
            )
        elif isinstance(key, str) and key.isprintable():
            value += key
        matches, index = [], -1


def frame(screen):
    from yanzi_cli.workspace.sessions import fit

    h, w = screen.getmaxyx()
    screen.erase()

    def put(y, text, style=0):
        if 0 <= y < h and w > 5:
            with suppress(curses.error):
                screen.addstr(y, 2, fit(text, w - 4).rstrip(), style)

    put(2, "─" * max(0, w - 4), curses.A_DIM)
    return put, h, w


def choose(screen, host, tr, active, accent, *, manager=False):
    from yanzi_cli.workspace.sessions import available, read_key, short

    cwd = os.getcwd()
    screen.timeout(-1)
    notice = ""
    try:
        pins = projects.load()
    except (ValueError, OSError):
        pins = []
        notice = tr("请检查 projects.toml", "Check projects.toml")
    choices = [(".", tr("当前目录", "Current directory"), cwd)]
    for number, b in enumerate(pins, 1):
        name = b.name or Path(b.path).name or "/"
        choices.append(
            (str(number) if number <= 9 else "", "★ " + indexes.clean(name), b.path)
        )
    choices.extend(
        [
            ("p", tr("输入路径…", "Enter path…"), None),
            ("t", tr("临时会话", "Temporary session"), None),
        ]
    )
    pos = 0
    while True:
        put, h, w = frame(screen)
        label = AGENTS[host].label
        title = tr("新建会话", "New session") + " · " + label
        if not manager:
            put(1, title, accent)
        hits = []
        if manager:
            x = 2
            for agent in HOSTS:
                name = " " + AGENTS[agent].label + " "
                with suppress(curses.error):
                    screen.addstr(1, x, name, active if agent == host else curses.A_DIM)
                hits.append((x, x + len(name), agent))
                x += len(name) + 1
            if w > 53:
                with suppress(curses.error):
                    screen.addstr(
                        1, x, "  ← →  " + tr("切换 Agent", "Switch agent"), accent
                    )
        page = max(1, h - 6)
        top = max(0, min(pos - page // 2, len(choices) - page))
        for i, (shortcut, name, path) in enumerate(choices[top : top + page], top):
            prefix = (
                ("› " if i == pos else "  ")
                + shortcut.ljust(1)
                + " "
                + set_cell_size(name, 20 if w >= 60 else 12)
                + "  "
            )
            detail = (
                short(path)
                if path
                else (
                    "Tab " + tr("目录补全", "completion")
                    if shortcut == "p"
                    else tr(
                        "独立目录 · 原生历史可能保留",
                        "Private folder · CLI may keep history",
                    )
                )
            )
            put(
                3 + i - top,
                prefix + tail(detail, max(1, w - cell_len(prefix) - 4)),
                active | curses.A_BOLD if i == pos else 0,
            )
        path = choices[pos][2]
        detail = (
            short(path)
            if path
            else (
                "~  /  Tab"
                if choices[pos][0] == "p"
                else short(str(projects.state_dir() / "scratch"))
            )
        )
        put(h - 3, notice or detail, accent if notice else curses.A_DIM)
        help_line = tr(
            "Enter 使用  1–9 收藏  p 路径  t 临时",
            "Enter Use  1–9 Saved  p Path  t Temp",
        )
        if manager:
            help_line += tr("  r 会话列表", "  r Sessions")
        put(h - 2, help_line + tr("  Esc 返回", "  Esc Back"))
        screen.refresh()
        key, clicked = mouse(read_key(screen), 3, top, min(page, len(choices)))
        if clicked is not None:
            pos = clicked
        if key in (None, curses.KEY_RESIZE):
            continue
        notice = ""
        if key in ("\x03", "\x04", "q"):
            raise KeyboardInterrupt
        if key == "\x1b":
            return None
        if manager:
            if key == "r":
                return host, HISTORY
            if isinstance(key, tuple):
                host = next((a for l, r, a in hits if l <= key[1] < r), host)
                continue
            if key in ("h", "l", curses.KEY_LEFT, curses.KEY_RIGHT):
                host = HOSTS[
                    (HOSTS.index(host) + (-1 if key in ("h", curses.KEY_LEFT) else 1))
                    % len(HOSTS)
                ]
                continue
        if key in ("j", "k", curses.KEY_DOWN, curses.KEY_UP):
            pos = (pos + (-1 if key in ("k", curses.KEY_UP) else 1)) % len(choices)
            continue
        if key not in ENTER:
            pos2 = next((i for i, c in enumerate(choices) if c[0] == key), None)
            if pos2 is None:
                continue
            pos = pos2
        shortcut, _, path = choices[pos]
        if not available(host):
            notice = tr("未安装 ", "Missing ") + host
            continue
        if shortcut == "p":
            path = editor(screen, title, tr, active, accent)
            if not path:
                continue
        elif shortcut == "t":
            try:
                path = projects.scratch()
            except (ValueError, OSError, RuntimeError):
                notice = tr("无法创建临时目录", "Cannot create temporary directory")
                continue
        if os.path.isdir(path) and os.access(path, os.X_OK):
            return host, path
        notice = tr("收藏的目录不可用", "Saved directory unavailable")
