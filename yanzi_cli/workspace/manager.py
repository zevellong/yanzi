"""On-demand workspace picker. No extra status row or input-mode bindings."""

import curses
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.agents import AGENTS, indexes
from yanzi_cli.workspace import hub, settings
from yanzi_cli.workspace.i18n import translator


def caption(w, tr):
    hostname = socket.gethostname().casefold()
    title = w.title if not w.local else ""
    if title.casefold() in (hostname, hostname.split(".")[0]):
        title = ""
    return w.label or title or tr("新会话", "New session")


def draw(
    screen,
    rows,
    projects,
    selected,
    query,
    filtering,
    notice,
    confirm,
    tr,
    persistent,
    quitting,
):
    from yanzi_cli.workspace import sessions

    h, width = screen.getmaxyx()
    screen.erase()

    def put(y, x, text, style=0):
        if not 0 <= y < h or x >= width - 1:
            return
        try:
            screen.addstr(y, x, sessions.fit(text, width - x - 1).rstrip(), style)
        except curses.error:
            pass

    if quitting:
        put(
            1,
            2,
            tr("离开工作区", "Leave workspace") + f"  ·  {len(rows)}",
            curses.A_BOLD,
        )
        put(
            3,
            2,
            tr(
                "› d  暂时离开，后台继续运行  (Enter)",
                "› d  Detach and keep running  (Enter)",
            ),
            curses.A_REVERSE,
        )
        put(4, 4, tr("x  关闭当前窗口", "x  Close current window"))
        put(5, 4, tr("Q  关闭全部窗口", "Q  Close all windows"))
        put(6, 4, tr("Esc  取消", "Esc  Cancel"))
        shown = []
    else:
        put(
            0,
            2,
            "yanzi  ·  "
            + tr("Agent 管理", "Agent windows")
            + f"  {len(rows)}"
            + (tr("  ·  已留驻", "  ·  Persistent") if persistent else ""),
            curses.A_BOLD,
        )
        put(
            1,
            2,
            "/ " + query + ("▏" if filtering else "")
            if query or filtering
            else "─" * max(0, width - 5),
            curses.A_DIM if not filtering else 0,
        )
        size = max(1, h - 6)
        start = max(0, min(selected - size // 2, len(rows) - size))
        shown = rows[start : start + size]
        project = max(9, min(24, width // 4))
        title = max(0, width - 31 - project)

        def line(i, agent, cwd, label, state):
            return (
                f"{i:>3}  {agent:<8} "
                + sessions.fit(cwd, project)
                + "  "
                + sessions.fit(label, title)
                + "  "
                + state
            )

        put(
            2,
            3,
            line(
                "#",
                "Agent",
                tr("项目", "Project"),
                tr("会话", "Session"),
                tr("状态", "State"),
            ),
            curses.A_DIM,
        )
        for k, (number, w) in enumerate(shown):
            text = caption(w, tr)
            state = (
                sessions.turn_label({w.sid: w.state}, w.sid, tr)
                if w.state
                else tr("已打开", "Open")
            )
            style = curses.A_REVERSE | curses.A_BOLD if start + k == selected else 0
            if w.state in sessions.TURN_COLORS and getattr(curses, "COLORS", 0) >= 256:
                style |= curses.color_pair(
                    list(sessions.TURN_COLORS).index(w.state) + 1
                )
            put(
                3 + k,
                1,
                ("› " if start + k == selected else "  ")
                + line(
                    str(number) + ("*" if w.active else " "),
                    w.host,
                    projects[w.main],
                    text,
                    state,
                ),
                style,
            )
        if not shown:
            put(3, 3, tr("没有匹配窗口", "No matches"))
        put(
            h - 2,
            2,
            tr(
                "1–9/Enter 切换  n 新开  / 搜索  x 关闭  d 离开  Q 全关  Esc 返回",
                "1–9/Enter Switch  n New  / Find  x Close  d Detach  Q Quit  Esc Back",
            ),
        )
    if confirm:
        what = (
            (confirm[1] + tr(" 个窗口", " windows"))
            if confirm[0] == "all"
            else confirm[1]
        )
        put(h - 4, 2, tr("关闭 ", "Close ") + what + "?", curses.A_BOLD)
        put(
            h - 3,
            2,
            tr(
                "前台任务可能中断，后台 Codex 可能继续。",
                "Foreground jobs may stop. Codex daemon jobs may continue.",
            ),
            curses.A_BOLD,
        )
        put(
            h - 2,
            2,
            tr(
                "y 确认   d 保留后台   Esc 取消",
                "y Confirm   d Detach instead   Esc Cancel",
            ),
            curses.A_REVERSE,
        )
    elif notice:
        put(h - 3, 2, notice, curses.A_BOLD)
    screen.refresh()
    return shown


def picker(screen, root, main, quitting, notice, tr):
    from yanzi_cli.workspace import sessions

    curses.set_escdelay(25)
    try:
        curses.curs_set(0)
        if curses.has_colors() and curses.COLORS >= 256:
            curses.use_default_colors()
            for i, color in enumerate(sessions.TURN_COLORS.values(), 1):
                curses.init_pair(i, color, -1)
    except curses.error:
        pass
    curses.mouseinterval(65)
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    screen.timeout(2000)
    shortcuts = settings.load_keys()["preview"]
    query, filtering, confirm = "", False, None
    selected = main
    projects = {}
    reload = True
    while True:
        if reload:
            windows = hub.windows(root, True)
            current = next((w for w in windows if w.active and w.main == main), None)
            if current is None:
                return
            for w in windows:
                if w.main not in projects:
                    cwd = hub.tm(root, "display", "-pt", w.main, "#{pane_current_path}")
                    projects[w.main] = indexes.clean(Path(cwd).name) or "/"
            reload = False
        rows = [
            (i, w)
            for i, w in enumerate(windows, 1)
            if query.casefold()
            in f"{w.host} {caption(w, tr)} {w.sid} {projects[w.main]}".casefold()
        ]
        pos = next((i for i, (_, w) in enumerate(rows) if w.main == selected), 0)
        shown = draw(
            screen,
            rows,
            projects,
            pos,
            query,
            filtering,
            notice,
            confirm,
            tr,
            (root / "persistent").exists(),
            quitting,
        )
        try:
            key = screen.get_wch()
        except curses.error:
            reload = True
            continue
        notice = ""
        if key == "\x1b":
            screen.nodelay(True)
            try:
                following = screen.get_wch()
                if following in ("[", "O"):
                    key = {"A": curses.KEY_UP, "B": curses.KEY_DOWN}.get(
                        screen.get_wch(), key
                    )
                elif confirm or filtering or query:
                    curses.unget_wch(following)
                else:
                    # tmux may deliver Esc and the next preview key together.
                    # Handle only window shortcuts. Never replay text to a CLI.
                    action = shortcuts.get(following)
                    if action == "workspace.quit":
                        quitting = True
                        continue
                    if action in ("workspace.previous", "workspace.next"):
                        step = 1 if action == "workspace.next" else -1
                        target = windows[(windows.index(current) + step) % len(windows)]
                        return ["switch", target.main]
                    if action == "workspace.manage":
                        quitting = False
                        continue
            except curses.error:
                pass
            finally:
                screen.timeout(2000)
        if key == "\x03":
            return
        if confirm:
            if key == "y":
                if confirm[0] == "close" and confirm[2] != main:
                    hub.close(root, confirm[2])
                    confirm, reload = None, True
                    selected = main
                    continue
                return confirm
            if key == "d":
                return ["detach"]
            if key == "\x1b":
                confirm = None
            continue
        if key == curses.KEY_MOUSE:
            try:
                _, _, y, _, buttons = curses.getmouse()
            except curses.error:
                continue
            if buttons & curses.BUTTON4_PRESSED:
                key = "k"
            elif buttons & getattr(curses, "BUTTON5_PRESSED", 0):
                key = "j"
            elif (
                not quitting
                and buttons & (curses.BUTTON1_CLICKED | curses.BUTTON1_RELEASED)
                and 3 <= y < len(shown) + 3
            ):
                return ["switch", shown[y - 3][1].main]
            else:
                continue
        if filtering:
            if key in ("\r", "\n", curses.KEY_ENTER) and rows:
                return ["switch", rows[pos][1].main]
            if key == "\x1b":
                query, filtering = "", False
            elif key in ("\r", "\n", curses.KEY_ENTER, curses.KEY_UP, curses.KEY_DOWN):
                filtering = False
            elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                query = query[:-1]
            elif isinstance(key, str) and key.isprintable():
                query += key
            continue
        if key in ("\x1b", "q"):
            if query:
                query = ""
                continue
            return
        enter = key in ("\r", "\n", curses.KEY_ENTER)
        if key == "d" or (quitting and enter):
            return ["detach"]
        if key == "Q":
            confirm = ["all", str(len(windows)), [w.main for w in windows]]
        elif key == "x" and rows:
            w = current if quitting else rows[pos][1]
            confirm = ["close", f"{w.host} · {projects[w.main]} ({w.wid})", w.main]
        elif quitting:
            continue
        elif isinstance(key, str) and key in "123456789":
            target = next((w for number, w in rows if number == int(key)), None)
            if target:
                return ["switch", target.main]
        elif key == "/":
            filtering = True
        elif key == "n":
            return ["new"]
        elif rows and enter:
            return ["switch", rows[pos][1].main]
        elif rows and key in ("j", "k", curses.KEY_DOWN, curses.KEY_UP):
            selected = rows[
                (pos + (1 if key in ("j", curses.KEY_DOWN) else -1)) % len(rows)
            ][1].main


def popup(root, main, path, quitting):
    opts = settings.load()
    tr = translator(settings.language(opts))
    notice = ""
    while True:
        result = curses.wrapper(picker, root, main, quitting, notice, tr)
        if not result:
            return
        if result[0] == "new":
            cwd = hub.tm(root, "display", "-pt", main, "#{pane_current_path}")
            try:
                from yanzi_cli.workspace import launch, sessions

                os.chdir(cwd)
                choice = sessions.choose(opts, settings, start=os.environ["YANZI_HOST"], new=True)
                if choice:
                    host, args, directory, title = choice
                    if (
                        len(args) == 2
                        and args[0] == AGENTS[host].resume
                        and hub.resume_existing(root, host, args[1])
                    ):
                        return
                    spec = launch.build(host, args, opts, directory or cwd, title)
                    hub.create(root, spec, directory or cwd)
                    return
            except hub.ISSUES:
                notice = tr(
                    "启动失败，请检查 Agent 与目录",
                    "Could not start agent. Check CLI and directory.",
                )
            continue
        path.write_text(json.dumps(result))
        return


def dispatch(action, main):
    root = Path(os.environ["YANZI_SOCKET"]).parent
    if action in ("workspace.next", "workspace.previous"):
        # No modal pause. Pick and activate from one locked snapshot.
        with hub.lock(root, "operations"):
            rows = [w for w in hub.windows(root) if not w.dead]
            current = next((w for w in rows if w.main == main and w.active), None)
            if not current:
                return
            if len(rows) > 1:
                step = 1 if action == "workspace.next" else -1
                target = rows[(rows.index(current) + step) % len(rows)]
                hub.activate(root, target, reading=True, rows=rows)
                return
        tr = translator(os.getenv("YANZI_LANG"))
        keys = settings.load_keys()["preview"]
        key = next((k for k, a in keys.items() if a == "workspace.manage"), "")
        message = tr("仅 1 个窗口", "Single window")
        if key:
            message += tr(
                f" · 按 {key} → n 新开 Agent", f" · press {key} then n to add one"
            )
        hub.tm(root, "display", message.replace("#", "##"))
        return
    rows = hub.windows(root)
    if not any(w.main == main and w.active for w in rows):
        return
    quitting = action == "workspace.quit"
    if quitting and len(rows) == 1:
        hub.close(root, main, [main])
        return
    with hub.image_overlay(root, main), tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp) / "choice"
        subprocess.run(
            [
                "tmux",
                "-S",
                root / "mux",
                "display-popup",
                "-E",
                "-w",
                "90%",
                "-h",
                "14" if quitting else "80%",
                "-d",
                hub.tm(
                    root, "display", "-pt", main, "#{pane_current_path}"
                ).replace("#", "##"),
                "--",
                sys.executable,
                "-I",
                Path(__file__).resolve(),
                main,
                path,
                str(int(quitting)),
            ],
            check=True,
        )
        if not path.is_file():
            return
        result = json.loads(path.read_text())
    if result[0] in ("all", "close"):
        hub.close(root, main, result[2] if result[0] == "all" else None)
        return
    with hub.lock(root, "operations"):
        rows = hub.windows(root)
        if not any(w.main == main and w.active for w in rows):
            return
        if result[0] == "detach":
            hub.promote(root)
            hub.tm(root, "detach-client")
        elif result[0] == "switch" and result[1] != main:
            target = next((w for w in rows if w.main == result[1] and not w.dead), None)
            if target:
                hub.activate(root, target, reading=True, rows=rows)


if __name__ == "__main__":
    popup(
        Path(os.environ["YANZI_SOCKET"]).parent,
        sys.argv[1],
        Path(sys.argv[2]),
        sys.argv[3] == "1",
    )
