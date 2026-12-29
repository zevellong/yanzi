"""Selection over rendered text, scoped to one viewer and its current wrapping."""

import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.workspace import control

focus = control.focus
ANSI = re.compile(r"\x1b(?:\[[0-9;:?]*[ -/]*[@-~]|\]8;[^\x1b\x07]*(?:\x07|\x1b\\))")


def copy(text):
    # Use stdin so copied content never appears in arguments or tmux formats.
    try:
        subprocess.run(
            ["tmux", "-S", os.environ["YANZI_SOCKET"], "load-buffer", "-w", "-"],
            input=text.encode(),
            check=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return "复制失败"
    if not any(
        os.getenv(k) for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "SIDE_REMOTE")
    ) and (os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY")):
        try:
            import dbus

            obj = dbus.SessionBus().get_object(
                "org.kde.klipper", "/klipper", introspect=False
            )
            dbus.Interface(obj, "org.kde.klipper.klipper").setClipboardContents(
                text, signature="s", timeout=1
            )
            return "已复制到剪贴板"
        except (ImportError, RuntimeError):
            pass
        except dbus.DBusException:
            pass
    return "已写入 tmux · 已请求终端复制 · 未生效可用 Shift+拖选"


def units(line):
    cells = []
    for c in line:
        if cells and (
            unicodedata.combining(c)
            or c in "\u200d\ufe0f"
            or cells[-1].endswith("\u200d")
        ):
            cells[-1] += c
        else:
            cells.append(c)
    return cells


class Selection:
    def __init__(self, rows, start, linewise=False):
        self.rows = [ANSI.sub("", row).rstrip() for row in rows] or [""]
        self.row = min(start, len(self.rows) - 1)
        self.col = 0
        self.anchor = (self.row, self.col)
        self.linewise = linewise
        self.dragged = False

    def point(self, row, column):
        """Map terminal cells to text, keeping both halves of wide glyphs together."""
        from rich.cells import cell_len

        self.row = max(0, min(row, len(self.rows) - 1))
        self.col = 0
        for i, glyph in enumerate(units(self.rows[self.row])):
            self.col = i
            column -= cell_len(glyph)
            if column < 0:
                break
        else:
            # Dragging through right-hand padding must not select the
            # last character of the line.
            if self.dragged:
                self.col = len(units(self.rows[self.row]))

    def word(self):
        cells = units(self.rows[self.row])
        if not cells:
            return
        def kind(glyph):
            c = glyph[0]
            return "word" if c.isalnum() or c == "_" else "space" if c.isspace() else c
        category = kind(cells[self.col])
        start = self.col
        while start and kind(cells[start - 1]) == category:
            start -= 1
        while self.col + 1 < len(cells) and kind(cells[self.col + 1]) == category:
            self.col += 1
        self.anchor = (self.row, start)

    def span(self, row):
        (a, x), (b, y) = sorted((self.anchor, (self.row, self.col)))
        if not a <= row <= b:
            return None
        return (
            0 if self.linewise or row != a else x,
            None if self.linewise or row != b else y + 1,
        )

    def paint(self, row):
        cut = self.span(row)
        if cut is None:
            return None
        cells = units(self.rows[row])
        start, end = cut
        before = "".join(cells[:start])
        selected = cells[start:end] or [" "]
        after = "".join(cells[end:]) if end is not None else ""
        blue = "\033[30;48;5;153m"
        if row == self.row and not self.dragged:
            # Color a whole glyph, even for CJK and combining characters.
            active = min(max(0, self.col - start), len(selected) - 1)
            selected[active] = "\033[30;48;5;221m" + selected[active] + blue
        return before + blue + "".join(selected) + "\033[0m" + after

    def text(self, whole=False):
        a, b = sorted((self.anchor[0], self.row))
        if self.linewise or whole:
            return "\n".join(self.rows[a : b + 1])
        parts = []
        for row in range(a, b + 1):
            start, end = self.span(row)
            parts.append("".join(units(self.rows[row])[start:end]))
        return "\n".join(parts)

    def move(self, key, height):
        delta = {
            b"k": -1,
            b"j": 1,
            b"g": -len(self.rows),
            b"G": len(self.rows),
            b"d": max(1, height // 2),
            b"u": -max(1, height // 2),
        }
        key = {b"\x1b[A": b"k", b"\x1b[B": b"j", b"\x1b[C": b"l", b"\x1b[D": b"h"}.get(
            key, key
        )
        last = lambda: max(0, len(units(self.rows[self.row])) - 1)
        if key in delta:
            self.row = max(0, min(len(self.rows) - 1, self.row + delta[key]))
            self.col = min(last(), self.col)
        elif key in (b"h", b"l", b"0", b"$"):
            self.col = max(
                0,
                min(
                    last(),
                    {b"h": self.col - 1, b"l": self.col + 1, b"0": 0, b"$": last()}[
                        key
                    ],
                ),
            )
        elif key in (b"w", b"b"):
            text = self.rows[self.row]
            starts = [len(units(text[: m.start()])) for m in re.finditer(r"\S+", text)]
            if key == b"w":
                self.col = next((n for n in starts if n > self.col), last())
            else:
                self.col = next((n for n in reversed(starts) if n < self.col), 0)
        elif key == b"o":
            pos = self.anchor
            self.anchor = (self.row, self.col)
            self.row, self.col = pos
        elif key in (b"v", b"V"):
            self.linewise = key == b"V"


km = control.km
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def binding(keys, action, scope="preview"):
    return next((k for k, a in keys[scope].items() if a == action), "")


def status(v):
    ch = v.tabs.channel
    en = os.getenv("YANZI_LANG") == "en"

    def label(action, zh="", eng=""):
        key = binding(ch.keys, action, "visual") if v.visual is not None else ""
        key = key or binding(ch.keys, action)
        text = (eng if en else zh) or km.ACTIONS[action][2 if en else 1]
        return f"{key} {text}" if key else ""

    if v.query is not None:
        return "Esc Cancel  Enter Find" if en else "Esc 取消  Enter 查找  Ctrl+U 清空"
    if v.visual is not None and v.visual.dragged:
        tips = "Esc Clear" if en else "Esc 清除"
        return "  ".join(filter(None, (label("view.ask", "提问", "Ask"), label("copy.text"), tips)))
    if v.visual is not None:
        return "  ".join(
            [
                label("copy.text"),
                label("view.ask", "提问", "Ask"),
                label("selection.anchor", "重设起点", "Anchor"),
                "Esc Cancel" if en else "Esc 取消",
                binding(ch.keys, "selection.swap", "visual")
                + " "
                + ("Swap" if en else "换端"),
            ]
        )
    tips = [label("link.hints"), label("help.actions"), label("mode.insert", "输入", "Input"),
            label("view.fullscreen")]
    if not v.monitor and not v.web:
        tips.insert(1, label("view.ask", "提问", "Ask"))
    if not v.text and not v.browsing and not v.monitor:
        tips.insert(0, label("view.quality", "画质", "Quality"))
        for action in ("view.zoom_out", "view.zoom_in"):
            tips.append(label(action))
        if not v.paged and getattr(v, "surface", None):
            tips.insert(1, label("selection.start", "框选", "Region"))
        if v.ext == ".pdf":
            tips.append(label("view.trim"))
        if v.viewport.level:
            tips.insert(0, label("move.start", "复位", "Reset"))
    if getattr(v, "ext", "") in (".csv", ".tsv"):
        tips.insert(0, label("view.text", "原文" if v.table_mode else "表格",
                             "Raw" if v.table_mode else "Table"))
    if v.paged:
        tips.append(
            label(
                "view.text",
                "版面" if v.text else "正文",
                "Layout" if v.text else "Text",
            )
        )
    if v.text:
        tips.append(label("selection.start"))
    if not v.monitor:
        tips.extend([label("copy.path"), label("browser.toggle")])
    tips.append(label("side.hide"))
    return "  ".join(filter(None, tips))


def toolbar(v, sub):
    from rich.cells import cell_len

    v.controls = []
    if v.visual or v.query is not None or v.monitor or v.notice:
        return sub
    actions = []
    if v.paged and not v.text:
        actions.extend([("‹", "page.previous"), ("›", "page.next")])
    actions.extend(
        [
            ("↙" if v.tabs.channel.fullscreen() else "↗", "view.fullscreen"),
            ("−", "side.hide"),
        ]
    )
    text = ""
    if not v.text and not v.browsing and not v.monitor:
        sub = sub.rstrip()
        available = v.width - 2
        if cell_len(sub) > available:
            sub = sub.split("   H/L")[0].replace("Auto/", "")
        actions = actions[:max(0, (available - cell_len(sub)) // 4)]
    if v.text and v.table_size and not v.browsing:
        sub = sub.rstrip()
        available = v.width - 2
        if cell_len(sub) > available:
            sub = v.table_size
        if cell_len(sub) > available:
            sub = sub.split(" × ")[-1].removesuffix(" …")
        actions = actions[:max(0, (available - cell_len(sub)) // 4)]
    for icon, action in actions:
        start = 2 + cell_len(text)
        text += f"[{icon}] "
        v.controls.append((start, start + 3, action))
    return text + sub


def text_mouse(ch, v, button, x, y, up):
    """A click follows a link only if the whole gesture stayed in one cell."""
    gutter = getattr(v, "gutter", 0)
    press = getattr(ch, "text_press", None)
    if button == 0 and not up:
        ch.text_press = None
        if not (4 <= y < v.height + 4):
            return False
        # A previous drag is not a request to extend the selection on click.
        if v.visual and v.visual.dragged:
            v.visual = None
            v.notice = ""
            v.dirty = True
        ch.text_press = (v, x, y, v.top)
        return True
    if not press or press[0] is not v or (button != 32 and not up):
        return False
    _, start_x, start_y, top = press
    if up:
        ch.text_press = None
    moved = (x, y, v.top) != (start_x, start_y, top)
    if up and not moved and not (v.visual and v.visual.dragged):
        now = time.monotonic()
        last = getattr(ch, "text_click", None)
        cell = (id(v), v.top + y - 4, x)
        count = last[2] + 1 if last and last[0] == cell and now - last[1] <= .4 else 1
        ch.text_click = (cell, now, count) if count < 3 else None
        if count > 1:
            mark = Selection(v.rows, v.top, linewise=count == 3)
            mark.point(cell[1], max(0, x - 2 - gutter))
            mark.anchor = mark.row, mark.col
            if count == 2:
                mark.word()
            # Mouse-only marks are disposable on the next click, like a drag.
            # In explicit Visual mode a later click still moves the active end.
            mark.dragged = v.visual is None
            v.visual = mark
            v.recent_selection = None
            v.notice = ""
            v.dirty = True
            return True
    if not v.visual and not moved:
        if up:
            cell = Selection([v.rows[v.top + y - 4]], 0) if v.top + y - 4 < len(v.rows) else None
            if cell:
                cell.point(0, max(0, x - 2 - gutter))
                v.reading_point = v.top + y - 4, cell.col
                if v.focus_rows or v.match is not None:
                    v.focus_rows = ()
                    v.match = None
                    v.notice = ""
                    v.dirty = True
            v.mouse(0, x, y)
        return True
    if moved or button == 32:
        ch.text_click = None
        if not v.visual:
            mark = Selection(v.rows, top)
            mark.dragged = True
            mark.point(top + start_y - 4, max(0, start_x - 2 - gutter))
            mark.anchor = mark.row, mark.col
            v.visual = mark
    if v.visual:
        v.visual.point(v.top + max(0, min(y - 4, v.height - 1)), max(0, x - 2 - gutter))
        v.notice = ""
        if up and v.visual.dragged:
            text = v.visual.text()
            if not moved or not text:
                v.visual = None
            else:
                save_mark(v)
                result = copy(text)
                if result == "复制失败":
                    v.notice = result
                else:
                    v.notice = status(v)
                    if v.width >= 48 and result.startswith("已写入 tmux"):
                        v.notice += "  · Shift+drag" if os.getenv("YANZI_LANG") == "en" else "  · Shift+拖选"
        v.dirty = True
    return True


def mouse(tabs, key, match):
    ch = tabs.channel
    v = tabs.current
    button, x, y = map(int, match.groups()[:3])
    up = match[4] == b"m"
    wheel = button in (64, 65)
    if (not tabs.browser.active and getattr(v, "marking", False) and not wheel
            and (y >= 4 or v.anchor is not None)):
        from yanzi_cli.workspace.question import drag
        drag(v, button, x-2, y-4, up)
        return
    body = v.text and not v.monitor and not tabs.browser.active and v.query is None
    # Changing the active pane can reset the terminal's mouse protocol. Wait
    # for release if this press could still be the start of a text drag.
    text_press = body and 4 <= y < v.height + 4
    if (button == 0 and not up and not text_press) or (
        up and body and getattr(ch, "text_press", None)
    ):
        if not control.fmt("#{@preview}") and not control.preview_mode(restore=False):
            ch.text_press = None
            return
        ch.activate()
    if body and text_mouse(ch, v, button, x, y, up):
        return
    step = -1 if button == 64 else 1
    if up:
        old = getattr(ch, "press", None)
        ch.press = None
        if (
            old == (v, button, x, y)
            and not tabs.browser.active
            and v.paged
            and not v.text
            and v.total > 1
            and ch.fullscreen()
            and ch.prefs["mouse_pages"]
            and not v.visual
            and v.query is None
        ):
            v.page_step(1 if button == 0 else -1)
            return
    else:
        ch.press = None
    if y == 1:
        if wheel and tabs.items:
            tabs.select(tabs.index + step)
        elif not up and button == 0:
            for left, right, (action, index) in tabs.hits:
                if left <= x < right:
                    if action == "more":
                        control.panel("tab.more", tabs)
                    elif action == "close":
                        tabs.close(index)
                    else:
                        tabs.select(index)
                    break
        return
    if tabs.browser.active:
        v.handle(key)
        return
    if up or v.query is not None:
        return
    if v.monitor and not v.visual and v.monitor.handle(tabs, key):
        return
    if y == v.height + 4:
        if wheel:
            v.page_step(step)
        elif button == 0:
            for left, right, action in getattr(v, "controls", []):
                if left <= x < right:
                    if action == "view.fullscreen":
                        if not control.fmt("#{@preview}") and not control.preview_mode(restore=False):
                            return
                        ch.activate()
                    dispatch(tabs, action)
                    break
        return
    if not 4 <= y < v.height + 4:
        return
    if (
        v.paged
        and not v.text
        and v.total > 1
        and not v.visual
        and ch.prefs["mouse_pages"]
        and ch.fullscreen()
    ):
        if wheel:
            v.page_step(step)
        elif button in (0, 2):
            ch.press = (v, button, x, y)
        return
    if wheel:
        v.navigation(key)
    elif not v.visual:
        v.mouse(button, x, y)


def external(tabs, ask):
    v = tabs.current
    if not tabs.browser.active:
        v.open(ask=ask)
        v.footer()
        return
    if (
        not v.subject
        or not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
        or any(
            os.getenv(k)
            for k in ("SSH_CLIENT", "SSH_CONNECTION", "SSH_TTY", "SIDE_REMOTE")
        )
    ):
        v.notice = "当前终端不启动外部程序，按 c 复制路径"
    else:
        try:
            v.notice = (
                tabs.targets.desktop(v.subject, ask=ask, original=v.subject.stat())
                or "已请求系统打开"
            )
        except (ImportError, OSError, ValueError, TypeError):
            v.notice = "无法打开该文件"
    v.dirty = True


def save_mark(v):
    mark = v.visual
    if mark:
        v.previous_mark = (v.width, mark.anchor, mark.row, mark.col, mark.linewise)


def start_selection(v, linewise):
    """Pick a visible target in the current rendering, without the line gutter."""
    end = min(v.top + v.height, len(v.rows))
    row = next((r for r in v.focus_rows if v.top <= r < end), None)
    col = 0
    if row is None and v.match is not None and v.top <= v.match < end:
        row = v.match
        text = ANSI.sub("", v.rows[row])
        hit = re.search(re.escape(v.search), text, re.IGNORECASE)
        if hit:
            col = len(units(text[:hit.start()]))
    if row is None:
        row, col = getattr(v, "reading_point", (-1, 0))
        if not v.top <= row < end:
            # Rich can add a blank row after the final newline.
            if end == len(v.rows) and end and not ANSI.sub("", v.rows[-1]).strip():
                end -= 1
            row, col = v.top + max(0, end - v.top) // 3, 0
    if v.table_mode and end > v.top:
        # Rich places a horizontal rule between CSV headers and records.
        def data(i):
            return ANSI.sub("", v.rows[i]).strip(" ─━┄┈")
        if not data(row):
            row = next((i for i in range(row+1, end) if data(i)),
                       next((i for i in range(row-1, v.top-1, -1) if data(i)), row))
            col = 0
    mark = Selection(v.rows, row, linewise)
    mark.col = min(col, max(0, len(units(mark.rows[mark.row])) - 1))
    mark.anchor = mark.row, mark.col
    v.visual = mark
    v.recent_selection = None
    v.notice = ""
    v.dirty = True


def reading_point(v):
    # Plain Side text has no persistent caret. Prefer the last click, search
    # result or Visual endpoint while it is still visible.
    row, col = getattr(v, "reading_point", (v.top, 0))
    if v.match is not None:
        row, col = v.match, 0
    if not v.top <= row < v.top + v.height:
        row, col = v.top, 0
    return row, col


def text_command(v, action):
    if not v.text or not v.rows:
        return
    row, col = reading_point(v)
    mark = Selection(v.rows, row)
    mark.col = min(col, max(0, len(units(mark.rows[mark.row])) - 1))
    if action == "selection.restore":
        saved = getattr(v, "previous_mark", None)
        if not saved or saved[0] != v.width or max(saved[1][0], saved[2]) >= len(mark.rows):
            v.notice = "No selection" if os.getenv("YANZI_LANG") == "en" else "没有可恢复的选区"
        else:
            _, mark.anchor, mark.row, mark.col, mark.linewise = saved
            v.visual = mark
            v.notice = ""
            v.top = min(mark.row, max(v.top, mark.row - v.height + 1))
    elif action == "search.word":
        if (v.match is not None or not hasattr(v, "reading_point")) and (
            hit := re.search(r"\w+", mark.rows[mark.row])
        ):
            mark.col = len(units(mark.rows[mark.row][:hit.start()]))
        mark.word()
        word = mark.text().strip()
        if word:
            v.search, v.match = word, row
            v.find(1)
    elif action in ("copy.line", "copy.to_end"):
        mark.anchor = mark.row, mark.col
        mark.move(b"$", v.height)
        v.notice = copy(mark.text(action == "copy.line"))
    elif action in ("align.center", "align.top", "align.bottom"):
        offset = {"align.center": v.height // 2, "align.top": 0, "align.bottom": v.height - 1}
        v.reading_point = row, col
        v.top = max(0, min(row - offset[action], len(v.rows) - v.height))
    v.dirty = True


def dispatch(tabs, action):
    v = tabs.current
    ch = tabs.channel
    browser = tabs.browser.active
    key = km.CANONICAL.get(action, "")
    key = {"gg": b"g", "Enter": b"\r", "Space": b" ", "Escape": b"\x1b"}.get(
        key, key.encode()
    )
    if action == "cancel":
        key = b"\x1b"
    if action in (
        "mode.insert",
        "mode.toggle",
        "mode.preview",
        "view.review",
        "focus.switch",
        "focus.output",
        "hints.toggle",
        "link.hints",
        "link.copy",
        "link.multi",
    ) or action.startswith("host."):
        focus(action)
        return
    if action in ("help.actions", "settings.open"):
        control.panel(action, tabs)
        return
    if not browser and not v.text and not v.paged and not v.monitor:
        if action == "selection.start" and v.surface:
            v.anchor = v.region = None
            v.marking = True
            v.notice = "Drag to select · Esc" if os.getenv("YANZI_LANG") == "en" else "拖动框选区域 · Esc 取消"
            v.dirty = True
            return
        if action == "cancel" and (v.marking or v.region):
            v.anchor = v.region = None
            v.marking = False
            v.notice = ""
            v.dirty = True
            return
        if v.marking and action != "view.ask":
            v.marking = False
            v.anchor = None
            v.notice = ""
            v.dirty = True
    if action in ("selection.start", "selection.line") and v.paged and not v.text:
        en = os.getenv("YANZI_LANG") == "en"
        ask = binding(ch.keys, "view.ask")
        read = binding(ch.keys, "view.text")
        v.notice = (f"{ask} Ask page · {read} Text to select" if en
                    else f"{ask} 提问本页 · {read} 切正文选字")
        v.dirty = True
        return
    if action == "view.ask":
        from yanzi_cli.workspace.question import ask
        ask(v)
        return
    if action == "view.fullscreen":
        control.zoom()
        return
    if v.visual is not None:
        if action == ("selection.line" if v.visual.linewise else "selection.start"):
            action = "cancel"
        if action in ("copy.text", "copy.line", "cancel", "search.word"):
            save_mark(v)
            v.reading_point = v.visual.row, v.visual.col
        if action == "search.word":
            v.match = v.visual.row
            v.visual.word()
            v.search = v.visual.text().strip()
            v.visual = None
            v.find(1)
        elif action in ("copy.text", "copy.line"):
            v.notice = copy(v.visual.text(action == "copy.line"))
            v.visual = None
        elif action == "cancel":
            v.recent_selection = None
            v.visual = None
            v.notice = ""
        elif action == "selection.anchor":
            v.visual.anchor = (v.visual.row, v.visual.col)
            v.notice = ""
        elif action in km.ALLOWED["visual"]:
            v.visual.move(key, v.height)
            v.top = max(0, min(v.visual.row, max(v.top, v.visual.row - v.height + 1)))
        v.dirty = True
        return
    if action.startswith("workspace."):
        focus(action)
        return
    if action == "side.hide":
        ch.hide()
        return
    if action in ("tab.last", "tab.restore", "tab.search"):
        ch.history_action(tabs, action)
        return
    if action.startswith("tab."):
        if action == "tab.close":
            if not browser:
                tabs.close(tabs.index)
        elif action == "tab.more":
            if tabs.items:
                control.panel(action, tabs)
        elif tabs.items:
            if action in ("tab.next", "tab.previous"):
                tabs.select(tabs.index + (1 if action == "tab.next" else -1))
            elif int(action[-1]) <= len(tabs.items):
                tabs.select(int(action[-1]) - 1)
        return
    v.notice = ""
    if action in ("mark.set", "mark.jump"):
        if not browser and not v.monitor:
            ch.prefix = action
            v.notice = binding(ch.keys, action) + " · a–z   Esc"
            v.dirty = True
        return
    if action in ("jump.back", "jump.forward") and not browser:
        if not ch.reading.travel(tabs, action == "jump.forward"):
            v.notice = "—"
            v.dirty = True
        return
    if not browser and v.note and action in ("copy.path", "file.open", "file.choose", "file.reload"):
        v.notice = "临时卡片没有文件路径"
        v.dirty = True
        return
    if action == "file.reload" and not browser:
        ok = ch.reading.reload(tabs)
        tabs.current.notice = "" if ok else "无法刷新文件"
        tabs.current.dirty = True
        return
    if action == "view.quality" and not (browser or v.text or v.monitor):
        v.quality.cycle()
        v.motion.reset()
        v.dirty = True
        return
    if v.monitor and v.monitor.handle(tabs, key):
        return
    if not browser and not v.text and not v.monitor and (
        action in ("view.zoom_in", "view.zoom_out", "move.start")
        or (action == "view.trim" and v.ext == ".pdf")
        or (v.viewport.level and (action in km.MOVES or action == "cancel"))
    ) and v.viewport.change(action):
        v.motion.change(v.quality.prefs)
        v.notice = ""
        v.dirty = True
        return
    if action == "copy.path":
        v.notice = copy(str(v.subject)) if v.subject else "没有文件"
        v.dirty = True
    elif action in ("file.open", "file.choose"):
        external(tabs, action == "file.choose")
    elif action in km.PAGES:
        v.page_step(1 if action == "page.next" else -1)
    elif browser:
        if key:
            v.handle(key)
    elif action == "browser.toggle" and isinstance(v.src, Path):
        ch.browse(tabs, v.link_base, select=None if v.note else v.src)
    elif action == "view.text" and v.ext in (".csv", ".tsv"):
        v.toggle_table()
    elif action == "view.text" and v.paged:
        v.text = not v.text
        v.dirty = True
    elif action in ("selection.restore", "copy.line", "copy.to_end", "search.word") or action.startswith("align."):
        text_command(v, action)
    elif v.text and action in ("selection.start", "selection.line"):
        # A fast Esc followed by V can be delivered in the same PTY read.
        # A visible Side selection must own subsequent keyboard input.
        ch.activate()
        start_selection(v, action == "selection.line")
    elif action == "search.open" and (v.text or v.paged):
        v.query = ""
        v.footer()
    elif action in ("search.next", "search.previous"):
        v.find(1 if action == "search.next" else -1)
    elif action == "cancel":
        if v.search:
            v.search = ""
            v.match = None
            v.dirty = True
        elif ch.fullscreen():
            control.zoom()
        else:
            focus("focus.output")
    elif action in km.MOVES:
        start = ch.reading.position(v) if action in ("move.first", "move.last") else None
        v.navigation(key)
        if start:
            ch.reading.moved(start, v)


def handle(tabs, raw):
    ch = tabs.channel
    keys = ch.keys
    v = tabs.current
    if match := MOUSE.fullmatch(raw):
        ch.prefix = ""
        ch.count = 0
        mouse(tabs, raw, match)
        return
    ch.text_click = ch.text_press = None
    if v.query is not None:
        if tabs.browser.active:
            v.handle(raw)
        else:
            v.query_key(raw)
        return
    name = km.key_name(raw)
    if not name:
        ch.count = 0
        ch.prefix = ""
        return
    if ch.prefix:
        prefix, ch.prefix = ch.prefix, ""
        if name == "Escape":
            ch.count = 0
            v.notice = ""
            v.dirty = True
            return
        if prefix in ("mark.set", "mark.jump"):
            v.notice = ""
            v.dirty = True
            if prefix == "mark.set":
                if re.fullmatch("[a-z]", name) and (pos := ch.reading.position(v)):
                    ch.reading.marks[name] = pos
                    v.notice = "✓ " + binding(ch.keys, prefix) + name
            elif re.fullmatch("[a-z]", name) or keys["preview"].get(name) == prefix:
                previous = keys["preview"].get(name) == prefix
                if not ch.reading.jump(tabs, chr(96) if previous else name):
                    v.notice = "没有可用的标记"
            return
        action = (
            keys["leader.bindings"].get(name)
            if prefix == "leader"
            else keys["preview"].get(prefix + name)
        )
        if action:
            dispatch(tabs, action)
        return
    count, ch.count = getattr(ch, "count", 0), 0
    if name == "Escape":
        if not count:
            dispatch(tabs, "cancel")
        return
    if name == keys["leader"]["key"] and v.visual is None:
        ch.prefix = "leader"
        return
    if name.isdigit() and (count or name != "0") and (
        ch.prefs.get("count_prefix") or (v.visual and not v.visual.dragged)
    ):
        ch.count = min(99, count * 10 + int(name))
        return
    if (v.visual is None or name == "g") and any(
        seq.startswith(name) and seq in km.SEQUENCES for seq in keys["preview"]
    ):
        ch.prefix = name
        return
    action = keys["preview"].get(name)
    if v.visual and v.visual.dragged:
        if action in ("selection.start", "selection.line"):
            v.visual.dragged = False
            v.visual.linewise = action == "selection.line"
            v.notice = ""
            v.dirty = True
            return
        if keys["visual"].get(name, action) not in ("copy.text", "view.ask"):
            v.visual = None
            v.notice = ""
            v.dirty = True
    if v.visual is not None:
        action = keys["visual"].get(name, action)
    elif v.monitor and name in ("Space", "Enter"):
        v.monitor.handle(tabs, raw)
        return
    else:
        if tabs.browser.active:
            action = keys["browser"].get(name, action)
            fast = v.fast
            # Keep the browser's arrows and hjkl on its file list.
            if fast and name in ("Space", "Shift+Space") and name not in keys["browser"]:
                action = keys["preview.paged"].get(name, action)
        else:
            paged = v.paged and not v.text
            pan = paged and v.viewport.level and action in v.viewport.directions
            if paged and not pan:
                action = keys["preview.paged"].get(name, action)
            fast = paged and not pan and v.total > 1
        extra = keys["preview.paged.fullscreen"]
        if fast and name in extra and ch.fullscreen():
            action = extra[name]
    if action and count and action in km.REPEATABLE | km.PAGES:
        for _ in range(count):
            dispatch(tabs, action)
    elif action and not count:
        dispatch(tabs, action)
