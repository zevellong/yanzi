"""Workspace transitions. Never read, reconstruct or submit an Agent draft."""

import json
import os
import re
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parent
km = runpy.run_path(str(LAB / "keymap.py"))


def tm(*args, timeout=3):
    return subprocess.check_output(
        ["tmux", "-S", os.environ["YANZI_SOCKET"], *args], text=True, timeout=timeout
    ).rstrip("\n")


def fmt(value, pane="%0"):
    return tm("display", "-p", "-t", pane, value)


def notify(message):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(0.25)
        try:
            client.sendto(
                message.encode(),
                str(Path(os.environ["YANZI_SOCKET"]).with_name("side")),
            )
            return True
        except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
            return False


def show(action):
    runpy.run_path(str(LAB / "open.py"))["show"](action=action)


def await_flag(expr, timeout=0.45):
    deadline = time.monotonic() + timeout
    while True:
        if fmt(expr) == "1":
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.015)


def cancel_native(state):
    """Cancel one visible transcript operation, never close the transcript."""
    if state not in ("finding", "selecting"):
        return
    flag = "#{E:@" + state + "}"
    guard = "#{==:#{@preview}#{pane_active}#{pane_in_mode}" + flag + "#{pane_current_command},1101codex}"
    if fmt(guard) != "1":
        return
    if state == "selecting":
        runpy.run_path(str(LAB / "navigation.py"))["command"]("remember")
    # Check again inside tmux after saving the selection. Keep the key
    # queue blocked until Codex has repainted, so key repeat sees fresh state.
    tm("if-shell", "-t", "%0", "-F", guard, "send-keys -t %0 Escape")
    await_flag("#{!:" + flag + "}", 0.6)


def input_mode():
    tm("setenv", "-gu", "YANZI_MOUSE_MARK", ";", "setenv", "-gu", "YANZI_NATIVE_PRESS")
    left, zoom, hidden, copy, reading = fmt(
        "#{pane_active}|#{window_zoomed_flag}|#{@side_hidden}|#{pane_in_mode}|#{@reading}"
    ).split("|")
    tm("set", "-g", "@last_side", str(int(left == "0" and not hidden)))
    if zoom == "1" and not hidden:
        tm("resize-pane", "-Z")
    if left == "0":
        tm("select-pane", "-t", "%0")
    if copy == "1":
        tm("send-keys", "-t", "%0", "-X", "cancel")
    if reading:
        if fmt("#{E:@finding}") == "1":
            cancel_native("finding")
            await_flag("#{E:@transcript}", 0.7)
        # Never type q into an unrecognised screen (especially an approval).
        if fmt("#{E:@transcript}") == "1":
            tm("send-keys", "-t", "%0", "q")
    tm(
        "set",
        "-gu",
        "@preview",
        ";",
        "set",
        "-gu",
        "@reading",
        ";",
        "set",
        "-gu",
        "@fullscreen",
        ";",
        "set",
        "-g",
        "key-table",
        "root",
        ";",
        "switch-client",
        "-T",
        "root",
    )
    notify("reset")


def insert_selection():
    # Native Codex hides the input cursor while text is marked. Verify the
    # selection footer before admitting clicks or F6 with a hidden cursor.
    return fmt(
        r"#{==:#{C/r:^  (\^c|ctrl\+c) copy · enter copy & follow · esc clear},#{pane_height}}"
    ) == "1"


def preview_mode(restore=True):
    host = os.getenv("YANZI_HOST", "codex")
    current, exe, cursor, mode, last, hidden, panes = fmt(
        "#{pane_active}|#{pane_current_command}|#{cursor_flag}|#{pane_in_mode}|#{@last_side}|#{@side_hidden}|#{window_panes}"
    ).split("|")
    if current == "0":
        tm("select-pane", "-t", "%0")
    if host == "codex":
        marked = cursor == "0" and insert_selection()
        if exe != "codex" or mode == "1" or (cursor != "1" and not marked):
            tm("display", "yanzi · 当前界面由 Codex 控制")
            return False
        runpy.run_path(str(LAB / "hints.py"))["remember_files"]()
        tm("set", "-g", "@reading", "1", ";", "send-keys", "-t", "%0", "F12")
        if not await_flag("#{E:@transcript}"):
            tm("set", "-gu", "@reading", ";", "display", "yanzi · Codex 阅读暂不可用")
            return False
        if marked:
            tm("setenv", "-gh", "YANZI_MOUSE_MARK", "1")
    elif mode == "0":
        tm("copy-mode", "-t", "%0")
    tm(
        "set",
        "-g",
        "@preview",
        "1",
        ";",
        "set",
        "-g",
        "key-table",
        "preview",
        ";",
        "switch-client",
        "-T",
        "preview",
    )
    if (
        restore
        and last == "1"
        and not hidden
        and panes == "2"
        and runpy.run_path(str(LAB / "settings.py"))["load"]()["remember_focus"]
    ):
        notify("side")
    return True


def zoom():
    panes, hidden, zoomed = fmt(
        "#{window_panes}|#{@side_hidden}|#{window_zoomed_flag}"
    ).split("|")
    if panes == "2" and not hidden:
        tm(
            "set",
            "-g",
            "@fullscreen",
            "0" if zoomed == "1" else "1",
            ";",
            "resize-pane",
            "-Z",
        )


def focus(action):
    active, left, hidden, panes, agents, sidebar = fmt(
        "#{@preview}|#{pane_active}|#{@side_hidden}|#{window_panes}|#{@agents}|#{@sidebar}"
    ).split("|")
    if action == "mode.toggle":
        action = "mode.insert" if active else "mode.preview"
    if action in ("mode.insert", "input"):
        if active:
            input_mode()
        elif left == "0":
            tm("select-pane", "-t", "%0")
        return
    if action == "mode.preview":
        if not active:
            preview_mode()
        return
    if action == "yield":
        if not active and fmt("#{E:@native_side}") == "1":
            notify("yield")
        return
    if not active:
        return
    if action in ("cancel.finding", "cancel.selecting"):
        cancel_native(action.split(".")[1])
    elif action == "workspace.quit":
        # The launcher owns this attached client and cleans up its private
        # server on detach. Do not send /exit or stop a shared Codex daemon.
        tm("detach-client")
    elif action == "view.fullscreen":
        zoom()
    elif action in ("focus.output", "output", "focus.switch"):
        if action == "focus.switch" and left == "1":
            if not notify("side"):
                tm("display", "Side · t 打开目录")
        elif left == "0":
            tm("set", "-gu", "@fullscreen", ";", "select-pane", "-t", "%0")
    elif left == "1" and (action.startswith(("align.", "repeat.")) or action in (
        "selection.restore", "search.word", "copy.to_end", "remember"
    )):
        runpy.run_path(str(LAB / "navigation.py"))["command"](action)
    elif action.startswith("history."):
        if left != "1" or fmt("#{E:@transcript}#{E:@selecting}") != "10":
            return
        if action in (
            "history.previous",
            "history.next",
            "history.section_prev",
            "history.section_next",
        ):
            navigate = runpy.run_path(str(LAB / "navigation.py"))["navigate"]
            navigate(
                1 if action.endswith("next") else -1,
                sections=action.startswith("history.section_"),
            )
            return
        width, height = fmt("#{pane_width} #{pane_height}").split()
        tm(
            "display-popup",
            "-E",
            "-B",
            "-s",
            "bg=default,fg=default",
            "-x",
            "0",
            "-y",
            "0",
            "-w",
            width,
            "-h",
            height,
            "--",
            sys.executable,
            "-I",
            LAB / "history.py",
            action,
            timeout=None,
        )
    elif action == "browser.toggle":
        show("browser")
    elif action == "side.hide":
        notify("hide")
    elif action.startswith("tab."):
        if not notify(action):
            tm("display", "No preview tabs")
    elif action == "host.subagents" and agents == "1":
        show("subagents")
    elif action in ("host.agents", "host.chat", "host.main"):
        if os.getenv("YANZI_HOST") != "codex" or (
            action != "host.agents" and sidebar != "1"
        ):
            tm(
                "display",
                "Claude Code · /resume"
                if os.getenv("YANZI_HOST") == "claude"
                else "Host action unavailable",
            )
            return
        input_mode()
        if action == "host.agents":
            tm("send-keys", "-t", "%0", "F11")
        elif action == "host.main":
            if fmt("#{E:@native_side}") == "1":
                tm("send-keys", "-t", "%0", "C-x", "c")
        elif panes == "2" and not hidden:
            notify("chat")
        else:
            tm("send-keys", "-t", "%0", "C-x", "s")
    elif action == "hints.toggle":
        tm("set", "-g", "status")
    elif action in ("link.hints", "link.copy", "link.multi"):
        subprocess.Popen(
            [sys.executable, "-I", LAB / "hints.py", "--popup", action],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    elif action in ("settings.open", "help.actions", "search.open"):
        panel(action)
    elif left == "0" and action in km["ACTIONS"]:
        notify("action " + action)
    elif action in ("file.open", "file.choose") and agents == "1":
        subprocess.Popen(
            [
                sys.executable,
                "-I",
                LAB / "answer.py",
                *(["--choose"] if action == "file.choose" else []),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        tm("display", "yanzi · 当前区域不支持此操作")


def transcript_click(line, row, col, count):
    # Native Codex handles Shift + click as an extension of an existing mark.
    # SGR mouse cells are 1-based. Never send a character from the screen.
    def point(button, x, end="M"):
        return f"\x1b[<{button};{x + 1};{row + 1}{end}"

    if count == 2:
        from rich.cells import cell_len
        for match in re.finditer(r"\w+|[^\s\w]", line):
            start = cell_len(line[:match.start()])
            stop = start + cell_len(match[0])
            if start <= col < stop:
                data = point(0, start) + point(32, stop) + point(0, stop, "m")
                tm("send-keys", "-t", "%0", "-l", data)
                return
    button = 4 if count == 1 else 0
    data = point(button, col) + point(button, col, "m")
    tm("send-keys", "-t", "%0", "-l", data + ("V" if count == 3 else ""))


def click(row, col, probe=False, count=1, defer=False, input_only=False, delivered=False):
    hints = runpy.run_path(str(LAB / "hints.py"))
    raw = tm("capturep", "-peN", "-t", "%0")
    lines = [line.rstrip(" ") for line, _ in hints["parse"](raw)]
    composer = hints["composer"](lines, raw)
    if defer:
        if composer and row < composer.start and insert_selection():
            return
        # Pass menus and input through on the original press.
        cursor, visible = fmt("#{cursor_y} #{cursor_flag}").split()
        if not composer or row >= composer.start or visible != "1" or int(cursor) not in composer:
            sys.exit(1)
        return
    if row in composer:
        if probe:
            sys.exit(1)
        focus("mode.insert")
        return
    if input_only:
        return
    native = not probe and fmt("#{E:@transcript}") == "1"
    selecting = native and fmt("#{E:@selecting}") == "1"
    # Native-click is emitted only for a stationary mouse release. The pager
    # may already have marked a word. Explicit v/V and drags use other routes.
    if (delivered or not selecting) and hints["open_at"](row, col):
        return
    elif probe:
        if composer and row < composer.start and insert_selection():
            # A plain click clears the mark in the pager that owns it.
            transcript_click(lines[row], row, col, 0)
            return
        # Leave menus, approvals and the composer to the native TUI.
        if not composer or row >= composer.start or int(fmt("#{cursor_y}")) not in composer:
            sys.exit(1)
        if not preview_mode(restore=False):
            sys.exit(1)
    else:
        focus("focus.output")
        if selecting and not delivered and 0 <= row < len(lines) - 1:
            transcript_click(lines[row], row, col, count)


def help_rows():
    keys = km["current"]()
    lang = 2 if os.getenv("YANZI_LANG") == "en" else 1
    counts = runpy.run_path(str(LAB / "settings.py"))["load"]().get("count_prefix")
    host, agents, sidebar, left = fmt(
        "#{@host}|#{@agents}|#{@sidebar}|#{pane_active}"
    ).split("|")
    names = [
        "settings.open",
        "hints.toggle",
        "host.subagents",
        "host.chat",
        "host.agents",
        "host.main",
    ]
    names.extend(a for a in km["ACTIONS"] if a not in names and a != "help.actions")
    result = []
    for action in names:
        labels = []
        for scope, entries in keys.items():
            if scope == "leader":
                continue
            prefix = keys["leader"]["key"] if scope == "leader.bindings" else ""
            if scope == "leader.bindings" and not prefix:
                continue
            labels.extend(
                prefix + k for k, a in entries.items()
                if a == action and not (counts and scope == "preview" and k in "123456789")
            )
        if action.startswith("mode.") and not labels:
            continue
        disabled = (
            (action.startswith("history.") or action in (
                "align.previous", "align.next", "align.section_next", "align.section_prev"
            )) and (host != "codex" or left != "1")
            or left == "1" and host != "codex" and (
                action.startswith("align.") or action in ("search.word", "selection.restore", "copy.to_end")
            )
            or action == "host.subagents"
            and agents != "1"
            or action in ("host.main", "host.chat")
            and sidebar != "1"
            or action == "host.agents"
            and host != "codex"
            or left == "1"
            and action
            in ("copy.path", "view.text", "tab.close", "page.next", "page.previous", "jump.back", "jump.forward",
                "mark.set", "mark.jump", "file.reload")
            or action.startswith("browser.")
            and action != "browser.toggle"
        )
        note = " [unavailable]" if disabled else ""
        result.append(
            [
                "" if disabled else action,
                f"{', '.join(labels):14} {km['ACTIONS'][action][lang]}   {action}{note}",
            ]
        )
    return result


def search_locations(rows, query):
    """Rank names ahead of parent directories, then try ordered initials."""
    terms = query.casefold().split()
    ranked = []
    for number, badge, raw in rows:
        path = Path(raw)
        name, full = path.name.casefold(), raw.casefold()
        score = 0
        for term in terms:
            letters = iter(name)
            if name.startswith(term):
                continue
            if term in name:
                score += 1
            elif term in full:
                score += 2
            elif all(c in letters for c in term):
                score += 3
            else:
                break
        else:
            label = f"{badge:>3}  {path.name or '/'}   {path.parent}"
            ranked.append((score, number, label))
    return [(i, label) for _, i, label in sorted(ranked)]


def menu(kind, path):
    import tty

    from rich.cells import set_cell_size

    tty.setraw(0)
    rows = json.loads(path.read_text())
    path.write_text("")
    tabs = kind == "tab.more"
    find = kind == "search.open"
    locations = kind == "tab.search"
    title = "6 · Tabs" if tabs else "Find" if find else "yanzi · Shortcuts / 帮助与操作"
    en = os.getenv("YANZI_LANG") == "en"
    if locations:
        title = "T · Tabs & recent" if en else "T · 标签与最近访问"
        settings = runpy.run_path(str(LAB / "settings.py"))
        palette = settings["themes"]["theme"](settings["load"]())
    query = "" if find or locations else None
    pos = 0
    stream = km["events"]()
    print("\033[?1000h\033[?1006h\033[?25l", end="")
    while True:
        width, height = os.get_terminal_size()
        if locations:
            choices = search_locations(rows, query)
        else:
            choices = [item for item in rows if (query or "").casefold() in item[1].casefold()]
        if tabs and query is None and len(choices) > 4:
            choices = choices[4:]
        size = max(1, min(5 if tabs else height, height - 3))
        pos = min(pos, max(0, len(choices) - 1))
        start = pos // size * size
        shown = choices[start : start + size]
        lines = [title + "   " + ("/ " + query + "▏" if query is not None else "")]
        for i, (_, label) in enumerate(shown):
            prefix = f"{i + 1} " if tabs and query is None else "  "
            lines.append(("❯ " if i + start == pos else "  ") + prefix + label)
        if locations:
            if not shown:
                lines.append("    No matches" if en else "    无匹配结果")
            lines.append("  ↑↓   Enter Open   Esc Cancel" if en else "  ↑↓ 选择   Enter 打开   Esc 取消")
        else:
            lines.append("  / Find   ↑↓  Enter   Esc" + ("    6 →" if tabs else ""))
        painted = [
            set_cell_size(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", line), max(1, width - 1))
            for line in lines[:height]
        ]
        if locations:
            painted[0] = palette.label + painted[0] + "\033[0m"
            if shown:
                row = pos - start + 1
                painted[row] = palette.selected + painted[row] + "\033[0m"
        print(
            "\033[H\033[2J" + "\r\n".join(painted),
            end="",
            flush=True,
        )
        raw = next(stream, b"")
        if not raw or km["return_key"](raw):
            if raw:
                focus("mode.insert")
            return
        key = km["key_name"](raw)
        mouse = re.fullmatch(rb"\x1b\[<(\d+);\d+;(\d+)M", raw)
        if mouse:
            if mouse[1] in (b"64", b"65"):
                key = "Up" if mouse[1] == b"64" else "Down"
            elif mouse[1] == b"0" and 2 <= int(mouse[2]) < len(shown) + 2:
                pos = start + int(mouse[2]) - 2
                key = "Enter"
            else:
                continue
        if key in ("Escape", "Ctrl+c"):
            if query is None or find or locations:
                return
            query = None
            pos = 0
        elif key == "Enter":
            if find:
                path.write_text(query)
                return
            if choices and choices[pos][0] != "":
                path.write_text(str(choices[pos][0]))
                return
        elif key in ("Up", "Down"):
            pos = max(0, pos + (1 if key == "Down" else -1))
        elif query is not None:
            if key == "Backspace":
                query = query[:-1]
            elif (
                not raw.startswith(b"\x1b")
                and raw.decode(errors="ignore").isprintable()
                and len(query) < 128
            ):
                query += raw.decode(errors="ignore")
            pos = 0
        elif key == "/":
            query = ""
            pos = 0
        elif tabs and key == "6":
            pos = start + size if start + size < len(choices) else 0
        elif tabs and key in ("1", "2", "3", "4", "5") and int(key) <= len(shown):
            path.write_text(str(shown[int(key) - 1][0]))
            return
        elif key in ("j", "k"):
            pos = max(0, pos + (1 if key == "j" else -1))
        elif not tabs and key == "?":
            return


def panel(kind, tabs=None):
    width, height, zoomed, left = map(
        int,
        fmt(
            "#{pane_width} #{pane_height} #{window_zoomed_flag} #{pane_active}"
        ).split(),
    )
    fullscreen = zoomed and not left
    if fullscreen:
        width, height = map(int, fmt("#{window_width} #{window_height}").split())
        if tabs is not None:
            os.write(1, b"\033[2J\033[H")
            tabs.current.was_text = False
            tabs.current.dirty = True
        else:
            notify("suspend")
    if width < 15 or height < 6:
        tm("display", "窗口太小")
        return
    locations = tabs.channel.reading.locations(tabs) if kind == "tab.search" else []
    if kind == "tab.search":
        rows = [
            [n, str(idx + 2) if idx is not None and idx < 4 else "+" if idx is not None else "·", str(p)]
            for n, (idx, p) in enumerate(locations)
        ]
    elif kind == "tab.more":
        rows = [[n, str(v.src)] for n, v in enumerate(tabs.items)]
    else:
        rows = help_rows() if kind == "help.actions" else []
    settings = kind == "settings.open"
    w, h = (
        min(width, 112 if settings else 82),
        min(height, 32 if settings else 10 if kind == "tab.more" else 22),
    )
    try:
        with tempfile.TemporaryDirectory(
            dir=Path(os.environ["YANZI_SOCKET"]).parent
        ) as tmp:
            path = Path(tmp) / "selection"
            path.write_text(json.dumps(rows))
            cmd = (
                [LAB / "settings.py"]
                if settings
                else [LAB / "control.py", "menu", kind, path]
            )
            tm(
                "display-popup",
                "-E",
                "-x",
                str((width - w) // 2),
                "-w",
                str(w),
                "-h",
                str(h),
                "--",
                sys.executable,
                "-I",
                *cmd,
                timeout=None,
            )
            result = path.read_text()
    finally:
        if fullscreen and tabs is None:
            notify("resume")
    if not result or not fmt("#{@preview}") and kind != "tab.more":
        return
    if kind == "tab.search":
        if result.isdecimal() and int(result) < len(locations):
            index, path = locations[int(result)]
            if index is not None:
                tabs.select(index)
            elif not tabs.add(path):
                tm("display", "Preview unavailable")
                return
            tabs.channel.activate()
    elif kind == "tab.more":
        if result.isdecimal() and int(result) < len(tabs.items):
            tabs.select(int(result))
            tabs.channel.activate()
    elif kind == "search.open":
        tm("send-keys", "-t", "%0", "-X", "search-forward", "--", result)
    elif result in km["ACTIONS"]:
        if fmt("#{pane_active}") == "1" and result not in (
            "settings.open",
            "hints.toggle",
        ):
            adapter = runpy.run_path(str(LAB / "bindings.py"))
            cmd = adapter["output"](result, os.getenv("YANZI_HOST") != "codex")
            if cmd.startswith(("send-keys", "if-shell")):
                subprocess.run(
                    ["tmux", "-S", os.environ["YANZI_SOCKET"], "source-file", "-"],
                    input=cmd + "\n",
                    text=True,
                    check=True,
                )
                return
        focus(result)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "menu":
            menu(sys.argv[2], Path(sys.argv[3]))
        elif sys.argv[1] in ("click", "probe", "defer", "input-hit", "native-click"):
            click(int(sys.argv[2]), int(sys.argv[3]), probe=sys.argv[1] == "probe", defer=sys.argv[1] == "defer",
                  input_only=sys.argv[1] == "input-hit", delivered=sys.argv[1] == "native-click",
                  count=int(sys.argv[4]) if len(sys.argv) > 4 else 1)
        else:
            focus(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError):
        tm("display", "yanzi · 操作不可用")
