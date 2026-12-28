"""Read-only launcher indexes. No backend or CLI runs while browsing sessions."""

import curses
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from rich.cells import cell_len, set_cell_size

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.agents import AGENTS, HOSTS, LABELS
from yanzi_cli.agents.indexes import Session as Session
from yanzi_cli.agents.indexes import clean as clean
from yanzi_cli.workspace.i18n import EN, STATUS, translator


def sessions(host):
    return sorted(AGENTS[host].index(), key=lambda r: r.updated, reverse=True)


def state_file():
    return (
        Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
        / "yanzi/last-agent"
    )


def preferred(opts):
    host = opts["default_agent"]
    if host == "last":
        try:
            host = state_file().read_text().strip()
        except (OSError, UnicodeError):
            pass
    return (
        host
        if host in HOSTS
        else next((candidate for candidate in HOSTS if available(candidate)), "codex")
    )


def available(host):
    return bool(shutil.which(host))


def arguments(host, row):
    return AGENTS[host].arguments(row)


def fit(s, width):
    if width <= 0:
        return ""
    return (
        set_cell_size(s, width)
        if cell_len(s) <= width
        else set_cell_size(s, width - 1) + "…"
    )


def short(path):
    home = str(Path.home())
    return clean(
        "~" + path[len(home) :] if path == home or path.startswith(home + "/") else path
    )


def turn_label(states, sid, tr):
    label = STATUS.get(states.get(sid), "未知")
    return tr(label, EN[label])


class VisibleTurns:
    """Refresh while browsing, retaining row order and the current selection."""

    def __init__(self):
        self.deadline = 0
        self.ids = ()
        self.values = {}

    def read(self, host, visible):
        reader = AGENTS[host].states
        ids = tuple(r.sid for r in visible if r.paginated)
        if not reader or not ids:
            return {}
        now = time.monotonic()
        if ids != self.ids or now >= self.deadline:
            self.values = reader(visible)
            self.ids = ids
            self.deadline = now + 2
        return self.values


SETTINGS = object()
TURN_COLORS = {
    "waitingOnApproval": 221,
    "waitingOnUserInput": 221,
    "inProgress": 81,
    "failed": 210,
    "completed": 245,
    "interrupted": 250,
}


def render(
    screen, rows, tab, pos, query, filtering, notice, tr, active, accent, turns, colors
):
    height, width = screen.getmaxyx()
    screen.erase()

    def put(y, x, text, style=0):
        if 0 <= y < height and x < width - 1:
            try:
                screen.addstr(y, x, fit(text, width - 1 - x).rstrip(), style)
            except curses.error:
                pass

    host = HOSTS[tab]
    page = max(1, height - 8)
    top = max(0, min(pos - page // 2, len(rows) - page))
    selected = rows[pos] if rows else None
    hits = []
    x = 2
    for i, label in enumerate(LABELS):
        tag = " " + label + " "
        put(1, x, tag, active | curses.A_BOLD if i == tab else curses.A_DIM)
        hits.append((x, x + len(tag)))
        x += len(tag) + 2
    if width > 60:
        put(
            1,
            width - 22,
            "yanzi   " + (f"{pos + 1}/{len(rows)}" if rows else "0/0"),
            accent,
        )
    put(2, 2, "─" * max(0, width - 5), curses.A_DIM)
    project = min(32, width // 4) if width >= 70 else 0
    date = 12 if width >= 58 else 0
    visible = rows[top : top + page]
    states = turns.read(host, visible)
    state_width = 10 if AGENTS[host].states and width >= 42 else 0
    label = max(1, width - 9 - project - date - state_width)

    def columns(title, cwd, stamp, state):
        return (
            fit(title, label)
            + "  "
            + fit(state, state_width)
            + fit(cwd, project)
            + " "
            + fit(stamp, date)
        )

    put(
        3,
        4,
        columns(
            tr("会话", "Session"),
            tr("项目", "Project"),
            tr("最近活动", "Updated"),
            tr("最近一轮", "Last turn"),
        ),
        accent,
    )
    if not rows:
        put(4, 4, tr("暂无匹配会话   n 新建", "No matching sessions   n New"))
    for i, item in enumerate(visible, top):
        when = (
            time.strftime("%m-%d %H:%M", time.localtime(item.updated))
            if item.updated
            else "—"
        )
        state = "" if item.sid.startswith("hub:") else turn_label(states, item.sid, tr)
        text = columns(item.title, clean(Path(item.cwd).name) or "—", when, state)
        put(
            4 + i - top,
            1,
            (" › " if i == pos else "   ") + text,
            active | curses.A_BOLD if i == pos else 0,
        )
        style = colors.get(states.get(item.sid))
        if style and state_width:
            put(
                4 + i - top,
                6 + label,
                state,
                style | (curses.A_BOLD if i == pos else 0),
            )
    if selected:
        put(
            height - 4,
            2,
            (
                turn_label(states, selected.sid, tr) + "  "
                if not state_width
                and AGENTS[host].states
                and not selected.sid.startswith("hub:")
                else ""
            )
            + (
                tr("工作区  ", "Workspace  ")
                if selected.sid.startswith("hub:")
                else tr("会话目录  ", "Session directory  ")
            )
            + short(selected.cwd or os.getcwd())
            + "   ·   "
            + (
                selected.sid[-8:]
                if selected.sid.startswith("hub:")
                else selected.sid[:8]
            ),
            accent,
        )
    info = notice or ("" if available(host) else tr("未安装 ", "Missing ") + host)
    put(
        height - 3,
        2,
        ("/ " + query + ("▏" if filtering else ""))
        if filtering or query
        else info
        or (
            tr("当前目录  ", "Current directory  ") + short(os.getcwd())
            if not selected or selected.cwd != os.getcwd()
            else ""
        ),
        accent,
    )
    if notice and (filtering or query):
        put(height - 4, 2, notice, accent)
    put(
        height - 2,
        2,
        tr(
            "Enter 继续  n 新建  / 搜索  s 设置  q 退出",
            "Enter Resume  n New  / Find  s Settings  q Quit",
        )
        if width < 72
        else tr(
            "←→ Agent  ↑↓ 会话  Enter 继续  n 新建  / 搜索  s 设置  r 刷新  q 退出",
            "←→ Agent  ↑↓ Move  Enter Resume  n New  / Find  s Settings  r Reload  q Quit",
        ),
    )
    screen.refresh()
    return page, top, hits


def picker(screen, start, en, theme, resume=None, workspaces=()):
    tr = translator("en" if en else "zh")

    curses.set_escdelay(65)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    curses.mouseinterval(60)
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    active, accent = curses.A_REVERSE, curses.A_BOLD
    colors = {}
    if curses.has_colors() and curses.COLORS >= 256:
        try:
            curses.use_default_colors()
            curses.init_pair(1, theme.fg, theme.bg)
            curses.init_pair(2, theme.accent, -1)
            active, accent = curses.color_pair(1), curses.color_pair(2) | curses.A_BOLD
            for pair, (state, fg) in enumerate(TURN_COLORS.items(), 3):
                curses.init_pair(pair, fg, -1)
                colors[state] = curses.color_pair(pair)
        except curses.error:
            pass

    def workspace_rows():
        return [
            Session(
                "hub:" + w.root.name,
                tr("工作区", "Workspace")
                + "  "
                + str(w.count)
                + tr(" 个窗口", " windows")
                + (f" · ⚠{w.waiting}" if w.waiting else "")
                + (
                    tr("  已连接", "  Attached")
                    if w.attached
                    else tr("  接回", "  Reattach")
                ),
                w.project,
                0,
            )
            for w in workspaces or ()
        ]

    turns = VisibleTurns()
    tab = HOSTS.index(start)
    cache = {}
    positions, query = resume or ([0] * len(HOSTS), "")
    filtering, notice = False, ""
    while True:
        host = HOSTS[tab]
        if host not in cache:
            try:
                cache[host] = sessions(host)
            except (OSError, sqlite3.Error, TypeError, ValueError):
                cache[host] = []
                notice = tr("读取会话失败 · r 重试", "Cannot read sessions · r retry")
        rows = [
            r
            for r in workspace_rows() + cache[host]
            if query.casefold() in f"{r.title} {r.cwd} {r.sid}".casefold()
        ]
        pos = positions[tab] = min(positions[tab], max(0, len(rows) - 1))
        page, top, hits = render(
            screen,
            rows,
            tab,
            pos,
            query,
            filtering,
            notice,
            tr,
            active,
            accent,
            turns,
            colors,
        )
        if AGENTS[host].states and rows:
            screen.timeout(
                max(50, int(1000 * (turns.deadline - time.monotonic())))
                if any(r.paginated for r in rows[top : top + page])
                else -1
            )
        else:
            screen.timeout(-1)
        try:
            key = screen.get_wch()
        except curses.error:
            continue
        if key == "\x1b":
            # Some terminals send CSI arrows even with application keypad enabled.
            screen.nodelay(True)
            try:
                if screen.get_wch() in ("[", "O"):
                    key = {
                        "A": curses.KEY_UP,
                        "B": curses.KEY_DOWN,
                        "C": curses.KEY_RIGHT,
                        "D": curses.KEY_LEFT,
                    }.get(screen.get_wch(), key)
            except curses.error:
                pass
            finally:
                screen.nodelay(False)
        notice = ""
        if key in ("\x03", "\x04"):
            return
        if key == curses.KEY_MOUSE:
            try:
                _, x, y, _, buttons = curses.getmouse()
            except curses.error:
                continue
            if buttons & curses.BUTTON4_PRESSED:
                key = curses.KEY_UP
            elif buttons & getattr(curses, "BUTTON5_PRESSED", 0):
                key = curses.KEY_DOWN
            elif not buttons & (curses.BUTTON1_RELEASED | curses.BUTTON1_CLICKED):
                continue
            elif y == 1:
                tab = next((i for i, (lo, hi) in enumerate(hits) if lo <= x < hi), tab)
                filtering = False
                continue
            elif 4 <= y < 4 + min(page, len(rows)):
                positions[tab] = top + y - 4
                filtering = False
                key = "\n"
            else:
                continue
        if filtering:
            if key in ("\n", "\r", curses.KEY_ENTER, curses.KEY_DOWN, curses.KEY_UP):
                filtering = False
                continue
            if key == "\x1b":
                filtering, query = False, ""
            elif key in ("\x7f", "\b", curses.KEY_BACKSPACE):
                query = query[:-1]
            elif isinstance(key, str) and key.isprintable():
                query += key
            positions[tab] = 0
        elif key in ("q", "\x1b"):
            if query and key == "\x1b":
                query = ""
            else:
                return
        elif key in ("h", "l", curses.KEY_LEFT, curses.KEY_RIGHT):
            tab = (tab + (-1 if key in ("h", curses.KEY_LEFT) else 1)) % len(HOSTS)
        elif key in (
            "j",
            "k",
            curses.KEY_UP,
            curses.KEY_DOWN,
            curses.KEY_NPAGE,
            curses.KEY_PPAGE,
        ):
            step = page if key in (curses.KEY_PPAGE, curses.KEY_NPAGE) else 1
            if key in ("k", curses.KEY_UP, curses.KEY_PPAGE):
                step = -step
            positions[tab] = max(0, pos + step)
        elif key == "/":
            filtering = True
        elif key == "s":
            return SETTINGS, host, (positions, query)
        elif key == "r":
            turns.deadline = 0
            cache.pop(host, None)
            if workspaces is not None:
                from yanzi_cli.workspace.hub import discover

                workspaces = discover()
        elif key in ("n", "\n", "\r", curses.KEY_ENTER):
            if key != "n" and rows and rows[pos].sid.startswith("hub:"):
                w = next(w for w in workspaces if rows[pos].sid == "hub:" + w.root.name)
                if w.attached:
                    notice = tr(
                        "已有客户端连接 · r 刷新", "Already attached · r Reload"
                    )
                    continue
                return w
            if not available(host):
                notice = tr("未安装 ", "Missing ") + host
                continue
            if not rows and key != "n":
                continue
            row = None if key == "n" else rows[positions[tab]]
            if (
                row
                and row.cwd
                and (not os.path.isabs(row.cwd) or not os.path.isdir(row.cwd))
            ):
                notice = tr(
                    "原目录不可用，按 n 在当前目录新建",
                    "Directory unavailable. Press n to start here",
                )
                continue
            return host, arguments(host, row), row.cwd if row else "", row.title if row else ""


def choose(opts, prefs, workspaces=None, start=None):
    host, resume = start or preferred(opts), None
    try:
        while True:
            result = curses.wrapper(
                picker,
                host,
                prefs.language(opts) == "en",
                prefs.themes.theme(opts),
                resume,
                workspaces,
            )
            if not isinstance(result, tuple) or result[0] is not SETTINGS:
                return result
            # Give the settings editor exclusive control of the tty. Rebuild
            # curses color pairs and translations on return, even after cancel.
            _, host, resume = result
            default = opts["default_agent"]
            prefs.edit()
            opts.update(prefs.load())
            if opts["default_agent"] != default:
                host, resume = preferred(opts), None
    except KeyboardInterrupt:
        return None
