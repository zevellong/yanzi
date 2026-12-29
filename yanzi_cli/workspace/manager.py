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
from yanzi_cli.workspace import hub, restart, settings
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
        size = max(1, h - 7)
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
            h - 3,
            2,
            tr(
                "s 换会话  R 重载工作区  n 新开窗口",
                "s Switch session  R Reload workspace  n New window",
            ),
        )
        put(
            h - 2,
            2,
            tr(
                "1–9/Enter 切换  / 搜索  x 关闭  d 离开  Q 全关  Esc 返回",
                "1–9/Enter Switch  / Find  x Close  d Detach  Q Quit  Esc Back",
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
        elif key in ("n", "s", "R"):
            return [{"n": "new", "s": "replace", "R": "reload"}[key]]
        elif rows and enter:
            return ["switch", rows[pos][1].main]
        elif rows and key in ("j", "k", curses.KEY_DOWN, curses.KEY_UP):
            selected = rows[
                (pos + (1 if key in ("j", curses.KEY_DOWN) else -1)) % len(rows)
            ][1].main


def draft_state(w):
    if w.host == "codex" and w.local and w.active and w.title:
        from yanzi_cli.workspace import control, history

        try:
            state = history.composer_state(w.title, preview=True)
            if state == "draft" or (
                state == "empty" and control.fmt("#{cursor_flag}") == "1"
            ):
                return state
        except hub.ISSUES:
            pass
    return "unknown"


def confirm_change(screen, items, windows, tr, *, replacing=False):
    from yanzi_cli.workspace import sessions

    curses.set_escdelay(25)
    drafts = {
        "draft": tr("有草稿", "Draft present"),
        "empty": tr("空输入框", "Empty input"),
        "unknown": tr("无法确认草稿", "Draft unknown"),
    }
    labels = []
    for i, (item, w) in enumerate(zip(items, windows), 1):
        mode = tr("恢复", "Resume") if item["sid"] else tr("新建", "New")
        if w.host != "codex" and item["sid"]:
            mode = tr("启动 ID", "Launch ID")
        state = sessions.turn_label({w.sid: w.state}, w.sid, tr) if w.state else ""
        project = indexes.clean(Path(item["cwd"]).name) or "/"
        action = "" if replacing else mode + "  "
        labels.append(
            f"{i}{'*' if w.active else ' '} {w.host:<7} {action}{drafts[draft_state(w)]}  {state}  {project}"
        )
    top = 0
    while True:
        h, width = screen.getmaxyx()
        screen.erase()

        def put(row, message, attr=0):
            if 0 <= row < h:
                try:
                    screen.addstr(
                        row, 2, sessions.fit(message, max(1, width - 4)).rstrip(), attr
                    )
                except curses.error:
                    pass

        title = (
            tr("替换当前窗口", "Replace current window")
            if replacing
            else tr("重载工作区", "Reload workspace")
        )
        put(0, f"yanzi · {title}  ({len(items)})", curses.A_BOLD)
        size = max(1, h - 7)
        top = min(top, max(0, len(labels) - size))
        for i, line in enumerate(labels[top : top + size], 2):
            put(i, line)
        if len(labels) > size:
            put(h - 5, f"j/k   {top + 1}–{min(top + size, len(labels))}/{len(labels)}")
        put(
            h - 4,
            tr(
                "草稿和 Side 标签会丢失，前台任务可能中断。",
                "Drafts and Side tabs will be lost. Foreground tasks may stop.",
            ),
            curses.A_BOLD,
        )
        if not replacing:
            put(
                h - 3,
                tr(
                    "无 ID 则新建。自定义参数不重放。",
                    "No ID starts fresh. Custom flags are not replayed.",
                ),
            )
        put(
            h - 2,
            tr(
                "y 替换   n 保留并新开   Esc 取消",
                "y Replace   n Keep both   Esc Cancel",
            )
            if replacing
            else tr("R 确认重载   Esc 取消", "R Reload   Esc Cancel"),
            curses.A_REVERSE,
        )
        screen.refresh()
        k = sessions.read_key(screen)
        if k in ("\x1b", "\x03", "\x04", "q"):
            return
        if h >= 8 and width >= 32 and k in (("y", "n") if replacing else ("R",)):
            return k
        if k in ("j", curses.KEY_DOWN):
            top += 1
        elif k in ("k", curses.KEY_UP):
            top = max(0, top - 1)


def choose_window(root, main, opts, tr, replacing):
    from yanzi_cli.workspace import projects, sessions

    w = next(w for w in hub.windows(root, True) if w.main == main and w.active)
    cwd = hub.tm(root, "display", "-pt", main, "#{pane_current_path}")
    os.chdir(cwd)
    context = restart.context(root, main) if replacing else {}
    if replacing and w.sid:
        context.update(sid=w.sid)
    choice = sessions.choose(
        opts, settings, start=w.host, new=not replacing, context=context
    )
    if not choice:
        return
    host, args, directory, title = choice
    sid = args[1] if len(args) == 2 and args[0] == AGENTS[host].resume else ""
    if sid and hub.resume_existing(root, host, sid):
        return ["existing"]
    if replacing:
        # Take another snapshot after the user has finished browsing.
        current = next(
            w for w in hub.windows(root, True) if w.active and w.main == main
        )
        if current.sid != w.sid:
            raise ValueError("Current session changed")
        info = dict(cwd=cwd, sid=current.sid)
        if (
            current.state not in ("completed", "failed", "interrupted")
            or draft_state(current) != "empty"
        ):
            key = curses.wrapper(confirm_change, [info], [current], tr, replacing=True)
            if not key:
                if isinstance(directory, projects.Scratch):
                    try:
                        Path(directory).rmdir()
                    except OSError:
                        pass
                return
            replacing = key == "y"
    return [
        "open",
        host,
        sid,
        directory or cwd,
        title,
        context,
        isinstance(directory, projects.Scratch),
        replacing,
        w.sid,
    ]


def open_window(root, main, result):
    from yanzi_cli.workspace import launch, projects

    _, host, sid, directory, title, context, scratch, replacing, expected_sid = result
    if host not in AGENTS or (sid and not indexes.ID.fullmatch(sid)):
        raise ValueError("Invalid selection")
    if scratch and projects.temporary(directory):
        directory = projects.Scratch(directory)
    args = [AGENTS[host].resume, sid] if sid else list(AGENTS[host].new)
    if (
        replacing
        and host == "codex"
        and hub.tm(root, "display", "-pt", main, "#{@standalone}") == "1"
    ):
        args.insert(0, "--no-daemon")
    spec = launch.build(host, args, settings.load(), directory, title)
    return hub.create(
        root,
        spec,
        directory,
        picker=context,
        replace=(main, expected_sid) if replacing else None,
    )


def popup(root, main, path, quitting):
    opts = settings.load()
    tr = translator(settings.language(opts))
    notice = ""
    while True:
        result = curses.wrapper(picker, root, main, quitting, notice, tr)
        if not result:
            return
        if result[0] in ("new", "replace"):
            replacing = result[0] == "replace"
            try:
                result = choose_window(root, main, opts, tr, replacing)
            except (*hub.ISSUES, StopIteration):
                notice = tr("会话或目录不可用", "Session or directory unavailable")
                continue
            if not result:
                if replacing:
                    return
                continue
        elif result[0] == "reload":
            if not (root / "reload-supported").exists():
                notice = tr(
                    "旧版入口，请先重新启动一次 Yanzi",
                    "Restart Yanzi once to enable reload",
                )
                continue
            rows = hub.windows(root, True)
            try:
                items = restart.snapshot(root, rows)
            except hub.ISSUES:
                notice = tr(
                    "目录、窗口或外部 Codex 连接无法重载",
                    "Cannot reload directory, window or external Codex server",
                )
                continue
            if curses.wrapper(confirm_change, items, rows, tr) != "R":
                continue
            result = ["reload", items]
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
                hub.tm(root, "display", "-pt", main, "#{pane_current_path}").replace(
                    "#", "##"
                ),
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
    tr = translator(os.getenv("YANZI_LANG"))
    if result[0] in ("existing", "open"):
        try:
            if result[0] == "existing" or not open_window(root, main, result):
                hub.tm(
                    root,
                    "display",
                    tr("已切换到已有窗口", "Switched to existing window"),
                )
        except hub.ISSUES:
            hub.tm(
                root,
                "display",
                tr("启动失败，原窗口已保留", "Launch failed. Original window kept."),
            )
        return
    if result[0] in ("all", "close"):
        hub.close(root, main, result[2] if result[0] == "all" else None)
        return
    with hub.lock(root, "operations"):
        rows = hub.windows(root)
        if not any(w.main == main and w.active for w in rows):
            return
        if result[0] == "reload":
            try:
                restart.request(root, hub.windows(root, True), result[1])
            except hub.ISSUES:
                hub.tm(
                    root,
                    "display",
                    tr("窗口已变化，重载取消", "Windows changed. Reload cancelled."),
                )
        elif result[0] == "detach":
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
