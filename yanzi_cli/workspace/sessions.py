"""Read-only launcher indexes. No backend or CLI runs while browsing sessions."""

import curses
import os
import select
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
from yanzi_cli.workspace import locations, projects
from yanzi_cli.workspace.i18n import EN, STATUS, translator


def sessions(host):
    rows = (r for r in AGENTS[host].index() if not projects.temporary(r.cwd))
    return sorted(rows, key=lambda r: r.updated, reverse=True)


def state_file():
    return projects.state_dir() / "last-agent"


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
    group,
    default,
):
    height, width = screen.getmaxyx()
    screen.erase()

    def put(y, x, text, style=0):
        if 0 <= y < height and x < width - 1:
            try:
                screen.addstr(y, x, fit(text, width - 1 - x).rstrip(), style)
            except curses.error:
                pass

    page = max(1, height - 8)
    top = max(0, min(pos - page // 2, len(rows) - page))
    visible = rows[top : top + page]
    selected = rows[pos] if rows else None
    overview = not tab and not group
    hits = []
    x = 2
    for i, label in enumerate((tr("项目", "Projects"), *LABELS)):
        tag = " " + label + " "
        put(1, x, tag, active | curses.A_BOLD if i == tab else curses.A_DIM)
        hits.append((x, x + cell_len(tag)))
        x += cell_len(tag) + 2
    if width - x > 17:
        put(
            1,
            width - 18,
            "yanzi   " + (f"{pos + 1}/{len(rows)}" if rows else "0/0"),
            accent,
        )
    put(2, 2, "─" * max(0, width - 5), curses.A_DIM)

    records = (
        [p.entries[0] if p.entries else ("", None) for p in visible]
        if overview
        else visible
    )
    codex = [
        r for a, r in records if a == "codex" and r and not r.sid.startswith("hub:")
    ]
    states = turns.read("codex", codex)
    screen.timeout(
        max(50, int(1000 * (turns.deadline - time.monotonic())))
        if any(r.paginated for r in codex)
        else -1
    )

    def state_for(agent, r):
        if agent != "codex" or not r or r.sid.startswith("hub:"):
            return ""
        return turn_label(states, r.sid, tr)

    if overview:
        name = max(9, min(28, width // 4))
        count = 10 if width >= 68 else 6
        status = 12 if width >= 56 else 0

        def columns(title, num, state, agent, path):
            return (
                fit(title, name)
                + "  "
                + fit(num, count)
                + fit(state, status)
                + fit(agent, 9)
                + path
            )

        put(
            3,
            4,
            columns(
                tr("项目", "Project"),
                tr("会话", "Sessions"),
                tr("最近一轮", "Last turn"),
                "Agent",
                tr("目录", "Directory"),
            ),
            accent,
        )
        if not rows:
            put(
                4,
                4,
                tr("没有匹配项目   a 添加目录", "No projects found   a Add folder"),
            )
        for i, p in enumerate(visible):
            agent, r = records[i]
            state = state_for(agent, r) or "—"
            path = locations.tail(
                short(p.path), max(1, width - name - count - status - 16)
            )
            line = columns(
                ("★ " if p.saved else "  ") + clean(p.name),
                str(len(p.entries)),
                state,
                agent or p.agent(default),
                path,
            )
            draw_row(
                put,
                4 + i,
                top + i == pos,
                line,
                active,
                6 + name + count,
                state if status else "",
                colors.get(states.get(r.sid)) if r and agent == "codex" else None,
            )
        detail = ""
        if selected:
            action = (
                tr("n 新建", "n New")
                + " · "
                + AGENTS[selected.agent(default)].label
                + "   "
            )
            detail = action + locations.tail(
                short(selected.path), max(1, width - cell_len(action) - 4)
            )
        hints = tr(
            "Enter 会话  n 新建  b 收藏/取消  a 添加目录  / 搜索  q 退出",
            "Enter Sessions  n New  b Star/unstar  a Add folder  / Find  q Quit",
        )
    else:
        host = HOSTS[tab - 1] if tab else ""
        project = 13 if group else min(32, width // 4) if width >= 70 else 0
        date = 12 if width >= 58 else 0
        status = 12 if (group or AGENTS[host].states) and width >= 42 else 0
        label = max(1, width - 9 - project - date - status)

        def session_line(title, where, stamp, state):
            return (
                fit(title, label)
                + "  "
                + fit(state, status)
                + fit(where, project)
                + " "
                + fit(stamp, date)
            )

        put(
            3,
            4,
            session_line(
                tr("会话", "Session"),
                "Agent" if group else tr("项目", "Project"),
                tr("最近活动", "Updated"),
                tr("最近一轮", "Last turn"),
            ),
            accent,
        )
        if not rows:
            put(4, 4, tr("暂无匹配会话   n 新建", "No matching sessions   n New"))
        for i, (agent, r) in enumerate(visible):
            stamp = (
                time.strftime("%m-%d %H:%M", time.localtime(r.updated))
                if r.updated
                else "—"
            )
            state = state_for(agent, r)
            where = AGENTS[agent].label if group else clean(Path(r.cwd).name) or "—"
            line = session_line(r.title, where, stamp, state)
            draw_row(
                put,
                4 + i,
                top + i == pos,
                line,
                active,
                6 + label,
                state if status else "",
                colors.get(states.get(r.sid)),
            )
        if group:
            detail = clean(group.name) + "  ·  " + short(group.path)
            hints = tr(
                "Enter 继续  n 新建  / 搜索  Esc 返回项目",
                "Enter Resume  n New  / Find  Esc Projects",
            )
        else:
            detail = ""
            if selected:
                agent, r = selected
                hub = r.sid.startswith("hub:")
                detail = (
                    (
                        state_for(agent, r) + "  "
                        if not status and state_for(agent, r)
                        else ""
                    )
                    + (
                        tr("工作区  ", "Workspace  ")
                        if hub
                        else tr("会话目录  ", "Session directory  ")
                    )
                    + short(r.cwd or os.getcwd())
                    + "   ·   "
                    + (r.sid[-8:] if hub else r.sid[:8])
                )
            if not notice:
                if not available(host):
                    notice = tr("未安装 ", "Missing ") + host
                elif not selected or selected[1].cwd != os.getcwd():
                    notice = tr("当前目录  ", "Current directory  ") + short(
                        os.getcwd()
                    )
            hints = (
                tr(
                    "Enter 继续  n 新建  / 搜索  s 设置  q 退出",
                    "Enter Resume  n New  / Find  s Settings  q Quit",
                )
                if width < 72
                else tr(
                    "←→ 标签  ↑↓ 会话  Enter 继续  n 新建  / 搜索  s 设置  r 刷新  q 退出",
                    "←→ Tabs  ↑↓ Move  Enter Resume  n New  / Find  s Settings  r Reload  q Quit",
                )
            )
    put(height - 4, 2, detail, accent)
    put(
        height - 3,
        2,
        ("/ " + query + ("▏" if filtering else "")) if filtering or query else notice,
        accent,
    )
    if (
        notice
        and (filtering or query)
        and not notice.startswith(tr("当前目录  ", "Current directory  "))
    ):
        put(height - 4, 2, notice, accent)
    put(height - 2, 2, hints)
    screen.refresh()
    return page, top, hits


def draw_row(put, y, selected, line, active, x, state, color):
    put(
        y,
        1,
        (" › " if selected else "   ") + line,
        active | curses.A_BOLD if selected else 0,
    )
    if color and state:
        put(y, x, state, color | (curses.A_BOLD if selected else 0))


def read_key(screen):
    """Also accept CSI cursor keys from clients ignoring application keypad mode."""
    try:
        key = screen.get_wch()
    except curses.error:
        # get_wch reports both idle timeouts and a closed PTY as ERR.
        # A detached picker with SIGHUP ignored must not redraw forever.
        poller = select.poll()
        poller.register(0, 0)
        if poller.poll(0):  # Only POLLERR, POLLHUP or POLLNVAL with mask zero.
            return "\x04"
        return None
    if key == "\x1b":
        screen.nodelay(True)
        try:
            next_key = screen.get_wch()
            if next_key in ("[", "O"):
                key = {
                    "A": curses.KEY_UP,
                    "B": curses.KEY_DOWN,
                    "C": curses.KEY_RIGHT,
                    "D": curses.KEY_LEFT,
                }.get(screen.get_wch(), key)
            else:
                curses.unget_wch(next_key)
        except curses.error:
            pass
        finally:
            screen.nodelay(False)
    return key


def picker(screen, start, en, theme, resume=None, workspaces=(), new=False, context=None):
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

    if new:
        choice = locations.choose(screen, start, tr, active, accent, manager=True)
        if not choice:
            return
        start, directory = choice
        if directory is not locations.HISTORY:
            return start, arguments(start, None), directory, ""

    turns = VisibleTurns()
    tabs = ("", *HOSTS)
    cache = {}
    groups = None
    group = None
    tab, positions, query = resume or (tabs.index(start), [0] * len(tabs), "")
    filtering, notice = False, ""
    saved_position = None
    # Reopen by project path and stable session ID. Rows may have moved since
    # the last visit, especially when the selected agent just finished a turn.
    restore = context if context and not resume else {}
    if restore:
        tab = 0 if restore.get("project") else tabs.index(start)
        query = restore.get("query", "")
    while True:
        host = tabs[tab]
        for agent in [host] if host else HOSTS:
            if agent not in cache:
                try:
                    cache[agent] = sessions(agent)
                except (OSError, sqlite3.Error, TypeError, ValueError):
                    cache[agent] = []
                    notice = tr(
                        "读取会话失败 · r 重试", "Cannot read sessions · r retry"
                    )
        if restore.get("project"):
            try:
                groups = projects.aggregate(cache, projects.load())
            except (OSError, ValueError):
                groups = projects.aggregate(cache, [])
            group = next((p for p in groups if p.path == restore["project"]), None)
            if not group:
                tab, query = tabs.index(start), ""
                restore = {}
                continue
            saved_position = groups.index(group), ""
        overview = not host and not group
        needle = query.casefold()
        if overview:
            if groups is None:
                try:
                    pins = projects.load()
                except (OSError, ValueError):
                    pins = []
                    notice = tr("请检查 projects.toml", "Check projects.toml")
                groups = projects.aggregate(cache, pins)
            rows = [
                p
                for p in groups
                if needle in f"{p.name} {p.path} {p.agent(start)}".casefold()
            ]
        else:
            pairs = (
                group.entries
                if group
                else [(host, r) for r in workspace_rows() + cache[host]]
            )
            rows = [
                (a, r)
                for a, r in pairs
                if not needle or needle in f"{r.title} {r.cwd} {r.sid} {a}".casefold()
            ]
        if restore:
            positions[tab] = next(
                (i for i, (a, r) in enumerate(rows) if a == start and r.sid == restore.get("sid")), 0
            )
            restore = {}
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
            group,
            start,
        )
        key = read_key(screen)
        if key is None:
            continue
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
                target = next(
                    (i for i, (lo, hi) in enumerate(hits) if lo <= x < hi), None
                )
                if target is not None:
                    if group:
                        positions[0] = saved_position[0]
                    tab, group, query, filtering = target, None, "", False
                continue
            elif 4 <= y < 4 + min(page, len(rows)):
                pos = positions[tab] = top + y - 4
                filtering = False
                key = "\n"
            else:
                continue
        if filtering:
            if key in (*locations.ENTER, curses.KEY_DOWN, curses.KEY_UP):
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
            elif group and key == "\x1b":
                positions[0], query = saved_position
                group = None
            else:
                return
        elif key in ("h", "l", curses.KEY_LEFT, curses.KEY_RIGHT):
            if group:
                positions[0] = saved_position[0]
                group = None
            tab = (tab + (-1 if key in ("h", curses.KEY_LEFT) else 1)) % len(tabs)
            query = ""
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
        elif key == "s" and not group:
            return SETTINGS, host or start, (tab, positions, query)
        elif key == "r":
            turns.deadline = 0
            cache.clear()
            groups = None
            if group:
                positions[0], query = saved_position
                group = None
            if workspaces is not None:
                from yanzi_cli.workspace.hub import discover

                workspaces = discover()
        elif overview and key in ("a", "b"):
            if key == "a":
                path = locations.editor(
                    screen, tr("添加项目目录", "Add project folder"), tr, active, accent
                )
                if not path:
                    continue
                matching = next((g for g in groups if g.path == path), None)
                bookmark = projects.Bookmark(
                    path, agent=matching.agent(start) if matching else start
                )
                remove = False
            elif rows:
                p = rows[pos]
                bookmark, remove = (
                    projects.Bookmark(p.path, agent=p.agent(start)),
                    p.saved,
                )
            else:
                continue
            try:
                pins = projects.save(bookmark, remove=remove)
            except (OSError, ValueError):
                notice = tr(
                    "无法保存，请检查 projects.toml", "Cannot save. Check projects.toml"
                )
                continue
            groups = projects.aggregate(cache, pins)
            query = ""
            positions[0] = next(
                (i for i, p in enumerate(groups) if p.path == bookmark.path), 0
            )
        elif key in ("n", *locations.ENTER):
            if context is not None:
                context.clear()
                context.update(project=group.path if group else "", query=query)
            if key == "n":
                if group or (overview and rows):
                    p = group or rows[pos]
                    if context is not None:
                        context["project"] = p.path
                        if overview:
                            context["query"] = ""
                    agent = p.agent(start)
                    if not available(agent):
                        notice = tr("未安装 ", "Missing ") + agent
                        continue
                    if not os.path.isdir(p.path) or not os.access(p.path, os.X_OK):
                        notice = tr("项目目录不可用", "Project directory unavailable")
                        continue
                    return agent, arguments(agent, None), p.path, ""
                choice = locations.choose(screen, host or start, tr, active, accent)
                if choice:
                    agent, directory = choice
                    return agent, arguments(agent, None), directory, ""
                continue
            if not rows:
                continue
            if overview:
                group = rows[pos]
                saved_position = pos, query
                positions[0], query = 0, ""
                continue
            agent, row = rows[pos]
            if row.sid.startswith("hub:"):
                w = next(w for w in workspaces if row.sid == "hub:" + w.root.name)
                if w.attached:
                    notice = tr(
                        "已有客户端连接 · r 刷新", "Already attached · r Reload"
                    )
                    continue
                return w
            if not available(agent):
                notice = tr("未安装 ", "Missing ") + agent
                continue
            if row.cwd and (not os.path.isabs(row.cwd) or not os.path.isdir(row.cwd)):
                notice = tr(
                    "原目录不可用，请选择其他项目", "Session directory unavailable"
                )
                continue
            if context is not None:
                context["sid"] = row.sid
            return agent, arguments(agent, row), row.cwd, row.title


def choose(opts, prefs, workspaces=None, start=None, *, new=False, context=None):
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
                new,
                context,
            )
            new = False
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
