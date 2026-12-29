"""Two-page shortcut reference and action picker for the preview popup."""

import re
from typing import NamedTuple

from rich.cells import cell_len, set_cell_size

from yanzi_cli.workspace import keymap as km
from yanzi_cli.workspace.i18n import translator

RESET = "\033[0m"
DUAL_WIDTH = 68
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)M")

# The short page is a curated subset. The full page includes new bindings
# automatically and never treats an action identifier as its display name.
# Two groups per column. Entries after each group's limit are fallbacks
# for readers without Codex history or for different kinds of Side content.
OUTPUT = (
    (
        "设置与模式",
        "Settings & mode",
        4,
        "settings.open hints.toggle mode.toggle mode.insert",
    ),
    (
        "阅读、历史与选区",
        "Reading & selection",
        9,
        "link.hints history.previous history.next history.section_prev history.section_next "
        "history.sections history.open selection.start selection.line move.halfup move.halfdown "
        "move.first move.last search.next search.previous",
    ),
    (
        "文件与预览",
        "Files & preview",
        7,
        "focus.switch view.fullscreen search.open tab.search browser.toggle file.open file.choose "
        "link.copy link.multi",
    ),
    (
        "窗口与会话",
        "Agent windows",
        4,
        "workspace.manage workspace.previous workspace.next workspace.quit",
    ),
)
SIDE = (
    (
        "设置与模式",
        "Settings & mode",
        6,
        "settings.open hints.toggle mode.toggle mode.insert focus.switch view.fullscreen",
    ),
    (
        "Side 标签",
        "Side tabs",
        6,
        "tab.previous tab.next tab.last tab.close side.hide tab.search tab.restore",
    ),
    (
        "文件与预览",
        "Files & preview",
        7,
        "view.text view.zoom_in view.zoom_out view.trim copy.path file.open file.choose view.quality "
        "file.reload selection.start selection.line copy.line browser.enter browser.hidden "
        "browser.refresh mark.set mark.jump",
    ),
    (
        "查找与窗口",
        "Search & windows",
        5,
        "link.hints search.open browser.toggle workspace.manage focus.output link.copy",
    ),
)
GROUPS = (
    ("设置与焦点", "Settings & focus", "settings hints mode focus"),
    ("移动与翻页", "Movement & paging", "move page"),
    ("回答与章节", "Answers & sections", "history align"),
    ("链接与查找", "Links & search", "link search"),
    ("标签与标记", "Tabs & marks", "tab mark jump"),
    ("文件与预览", "Files & preview", "view file side"),
    ("目录", "File browser", "browser"),
    ("选区与复制", "Selection & copy", "selection copy"),
    ("窗口与会话", "Windows & sessions", "workspace host"),
    ("其他", "Other", "help"),
)


class Entry(NamedTuple):
    action: str
    keys: str
    enabled: bool
    scope: str = ""

    def display_keys(self, quick=False):
        symbols = {
            "Down": "↓",
            "Up": "↑",
            "Left": "←",
            "Right": "→",
            "Shift+Space": "⇧Space",
        }
        keys = self.keys.split()
        if quick:
            keys = keys[:1]
        return " ".join(symbols.get(k, k) for k in keys) or "—"


def unavailable_in_side(tabs):
    """Mirror the viewer's format and browser guards for the action picker."""
    blocked = set()
    v = tabs.current
    browser = tabs.browser.active
    if browser or v.monitor or not v.text:
        blocked.update(
            ("selection.start", "selection.line", "copy.line", "copy.to_end")
        )
    if not browser and not v.monitor and not v.text and not v.paged and getattr(v, "surface", None):
        blocked.discard("selection.start")
    if v.monitor or getattr(v, "web", False):
        blocked.add("view.ask")
    if browser or v.monitor or v.text:
        blocked.update(("view.zoom_in", "view.zoom_out", "view.trim", "view.quality"))
    elif v.ext != ".pdf":
        blocked.add("view.trim")
    if browser or not (v.paged or v.ext in (".csv", ".tsv")):
        blocked.add("view.text")
    if browser:
        blocked.update(("tab.close", "file.reload", "mark.set", "mark.jump"))
    else:
        if not (v.text or v.paged):
            blocked.add("search.open")
        if v.note or v.monitor:
            blocked.update(("copy.path", "file.open", "file.choose", "file.reload"))
    return blocked


def fit(text, width):
    if cell_len(text) > width:
        return set_cell_size(text, width - 1) + "…"
    return set_cell_size(text, width)


class Help:
    def __init__(self, entries, side, lang, theme):
        self.entries = [Entry(*row) for row in entries]
        self.tr = translator(lang)
        self.theme = theme
        self.side = side
        self.page = self.pos = self.top = 0
        self.query = None
        self.saved = (0, 0)
        self.tabs = []
        self.split = None
        self.hits = {}
        self.items = []
        self.labels = {
            "link.hints": self.tr("显示链接提示", "Show link hints"),
            "mode.toggle": self.tr("输入 / 预览", "Input / Preview"),
            "focus.switch": self.tr("切换输出与 Side", "Switch Output / Side"),
            "browser.toggle": self.tr("浏览目录", "Browse files"),
            "copy.path": self.tr("复制路径", "Copy path"),
            "side.hide": self.tr("收起 Side", "Hide Side"),
            "history.previous": self.tr("本条或上条回答开头", "This / previous answer"),
            "workspace.manage": self.tr("管理 Agent 窗口", "Manage agent windows"),
            "mode.insert": self.tr("回到输入框", "Back to input"),
            "selection.start": self.tr("字符选区", "Select characters"),
            "selection.line": self.tr("行选区", "Select lines"),
            "view.text": self.tr("切换版面 / 原文", "Layout / text"),
            "file.open": self.tr("默认应用打开", "Open in default app"),
            "file.choose": self.tr("选择应用打开", "Choose an app"),
            "workspace.previous": self.tr("上个 Agent 窗口", "Previous agent"),
            "workspace.next": self.tr("下个 Agent 窗口", "Next agent"),
        }
        if not side:
            self.labels["file.open"] = self.tr("外部打开回答", "Open answer externally")
            self.labels["file.choose"] = self.tr(
                "选择应用打开回答", "Open answer with…"
            )
        self.scopes = {
            "visual": self.tr("选区", "Visual"),
            "browser": self.tr("目录", "Browser"),
            "preview.paged": self.tr("分页", "Paged"),
            "preview.paged.fullscreen": self.tr("全屏分页", "Fullscreen pages"),
        }

    @property
    def quick(self):
        return self.page == 0 and self.query is None

    def groups(self):
        tr = self.tr
        if self.quick:
            by_name = {
                e.action: e
                for e in self.entries
                if e.enabled and (not e.scope or e.scope == "browser")
            }
            for zh, en, limit, names in SIDE if self.side else OUTPUT:
                group = [by_name[k] for k in names.split() if k in by_name]
                yield tr(zh, en), group[:limit]
            return
        buckets = {tr(zh, en): [] for zh, en, _ in GROUPS}
        group = {k: tr(zh, en) for zh, en, prefixes in GROUPS for k in prefixes.split()}
        exact = []
        for e in self.entries:
            title = group.get(e.action.partition(".")[0], tr("其他", "Other"))
            _, zh, en = km.ACTIONS[e.action]
            if self.query:
                if self.query in e.keys.split() or self.query == e.action:
                    exact.append(e)
                    continue
                text = " ".join(
                    (
                        title,
                        e.action,
                        zh,
                        en,
                        self.labels.get(e.action, ""),
                        e.keys,
                        e.scope,
                    )
                ).casefold()
                if not all(word in text for word in self.query.casefold().split()):
                    continue
            buckets[title].append(e)
        if exact:
            yield tr("精确匹配", "Exact match"), exact
        yield from buckets.items()

    def header(self, width):
        tr, theme = self.tr, self.theme
        if self.query is not None:
            return theme.label + fit(" / " + self.query + "▏", width) + RESET
        prefix = " yanzi  " if width >= 36 else ""
        titles = (tr("1 常用", "1 Quick"), tr("2 全部", "2 All keys"))
        if sum(cell_len(t) + 3 for t in titles) + len(prefix) > width:
            titles = ("1", "2")
        header = "\033[1m" + prefix + RESET
        col = len(prefix) + 1
        self.tabs = []
        for i, name in enumerate(titles):
            text = f" {name} "
            self.tabs.append(range(col, col + cell_len(text)))
            header += (
                (theme.selected if self.page == i else theme.dim) + text + RESET + " "
            )
            col += cell_len(text) + 1
        count = f"{self.pos + 1}/{len(self.items)} "
        remaining = width - col + 1
        if remaining >= len(count):
            return header + theme.dim + count.rjust(remaining) + RESET
        return header + " " * max(0, remaining)

    def layout(self, width):
        groups = list(self.groups())

        # Keep the entire quick reference visible. The full list and search
        # always scroll as a single column.
        def lines(pair):
            return sum(len(entries) + 1 for _, entries in pair if entries)

        dual = (
            self.quick
            and width >= DUAL_WIDTH
            and 0 < lines(groups[:2]) <= self.size
            and 0 < lines(groups[2:]) <= self.size
        )
        self.items, self.positions = [], []
        self.split = None
        columns = [[]]
        for n, (title, entries) in enumerate(groups):
            if dual and n == 2:
                self.split = len(self.items)
                columns.append([])
            if entries:
                column = columns[-1]
                column.append(title)
                for e in entries:
                    self.positions.append(len(column))
                    column.append(len(self.items))
                    self.items.append(e)
        self.pos = max(0, min(self.pos, len(self.items) - 1))
        active = self.positions[self.pos] if self.items else 0
        self.top = max(0, min(self.top, active, len(columns[0]) - self.size))
        self.top = max(self.top, active - self.size + 1)
        if (
            self.top == active
            and active
            and self.size > 1
            and isinstance(columns[0][active - 1], str)
        ):
            self.top -= 1
        return columns

    def paint_row(self, index, width, key_width):
        theme = self.theme
        if isinstance(index, str):
            label = fit(" " + index, width - 1).rstrip() + " "
            return theme.label + label + "─" * (width - cell_len(label)) + RESET
        e = self.items[index]
        name = self.labels.get(e.action) or self.tr(*km.ACTIONS[e.action][1:])
        if e.scope and not self.quick:
            name += " · " + self.scopes[e.scope]
        if not e.enabled:
            name += self.tr("（当前不可用）", " (unavailable)")
        key = fit(e.display_keys(self.quick).rjust(key_width), key_width)
        label = fit(name, width - key_width - 4)
        if self.pos == index:
            return theme.selected + "› " + key + "  " + label + RESET
        color = theme.label if e.enabled else theme.dim
        if not e.keys:
            color = "\033[38;5;245m"
        return color + "  " + key + (RESET if e.enabled else "") + "  " + label + RESET

    def render(self, width, height):
        tr, theme = self.tr, self.theme
        width = max(10, width - 1)
        self.size = max(1, height - 2)
        columns = self.layout(width)
        cell = (width - 2) // 2 if self.split else width
        gap = width - cell * 2 if self.split else 0
        self.column_width = cell
        self.right_start = cell + gap + 1
        key_width = min(
            max((cell_len(e.display_keys(self.quick)) for e in self.items), default=6),
            18,
            cell // 3,
        )
        self.hits = {}
        painted = [self.header(width)]
        for y in range(min(self.size, max(map(len, columns)) - self.top)):
            parts = []
            for x, column in enumerate(columns):
                if self.top + y >= len(column):
                    parts.append(" " * cell)
                    continue
                index = column[self.top + y]
                if isinstance(index, int):
                    start = 1 + x * (cell + gap)
                    self.hits.setdefault(y + 2, []).append(
                        (range(start, start + cell), index)
                    )
                parts.append(self.paint_row(index, cell, key_width))
            painted.append((" " * gap).join(parts))
        if not self.items:
            painted.append(
                theme.dim + fit(tr("  无匹配结果", "  No matches"), width) + RESET
            )
        painted.extend([" " * width] * (height - len(painted) - 1))
        if self.query is not None:
            footer = tr(
                " ↑↓ 选择  Enter 执行  Esc 清除", " ↑↓ Select  Enter Run  Esc Clear"
            )
        elif self.split:
            footer = tr(
                " Tab 切页  h/l 换栏  j/k 选择  / 搜索  ↵ 执行  Esc 关闭",
                " Tab Switch  h/l Column  j/k Select  / Find  ↵ Run  Esc Close",
            )
        elif width < 32:
            footer = " Tab  /  ↑↓  ↵  Esc"
        elif width < 62:
            footer = tr(
                " Tab 切页  / 搜索  ↵ 执行  Esc", " Tab Switch  / Find  ↵ Run  Esc"
            )
        else:
            footer = tr(
                " Tab 切页  / 搜索  j/k 滚动  空格 翻页  ↵ 执行  Esc 关闭",
                " Tab Switch  / Find  j/k Scroll  Space Page  ↵ Run  Esc Close",
            )
        painted.append(theme.dim + fit(footer, width) + RESET)
        return "\033[H" + "\r\n".join(painted)

    def switch(self, page):
        if self.page != page:
            self.page = page
            self.pos = self.top = 0

    def vertical(self, delta):
        first, stop = 0, len(self.items)
        if self.split:
            if self.pos < self.split:
                stop = self.split
            else:
                first = self.split
        self.pos = max(first, min(self.pos + delta, stop - 1))

    def horizontal(self, right):
        if not self.split:
            self.switch(int(right))
            return
        other = range(self.split, len(self.items)) if right else range(self.split)
        row = self.positions[self.pos]
        self.pos = min(other, key=lambda i: abs(self.positions[i] - row))

    def scroll(self, delta):
        if self.split:
            self.vertical(delta)
            return
        if not self.positions:
            return
        # Keep the cursor at its screen position while the list scrolls.
        # Heading rows do not count as commands.
        target = self.positions[self.pos] + delta
        self.top = max(0, min(self.top + delta, self.positions[-1] + 1 - self.size))
        self.pos = min(
            range(len(self.positions)), key=lambda i: abs(self.positions[i] - target)
        )

    def handle(self, raw):
        """None keeps the popup open. Only return catalogue actions to the host."""
        key = km.key_name(raw)
        if mouse := MOUSE.fullmatch(raw):
            button, x, y = map(int, mouse.groups())
            if button in (64, 65):
                if self.split:
                    if self.column_width < x < self.right_start:
                        return
                    self.horizontal(x >= self.right_start)
                self.scroll(3 if button == 65 else -3)
                return
            if button != 0:
                return
            if y == 1 and self.query is None:
                for page, cols in enumerate(self.tabs):
                    if x in cols:
                        self.switch(page)
                return
            for cols, index in self.hits.get(y, ()):
                if x in cols:
                    self.pos = index
                    key = "Enter"
                    break
            else:
                return
        if key in ("Escape", "Ctrl+c"):
            if self.query is None:
                return ""
            self.query = None
            self.pos, self.top = self.saved
        elif key == "Enter":
            if self.items and self.items[self.pos].enabled:
                return self.items[self.pos].action
        elif key in ("Up", "Down"):
            self.vertical(1 if key == "Down" else -1)
        elif self.query is not None:
            char = raw.decode(errors="ignore")
            if key == "Backspace":
                self.query = self.query[:-1]
            elif char.isprintable() and len(self.query) < 128:
                self.query += char
            else:
                return
            self.pos = self.top = 0
        elif key in ("?", "q"):
            return ""
        elif key == "/":
            self.saved = self.pos, self.top
            self.query = ""
            self.pos = self.top = 0
        elif key in ("Tab", "Shift+Tab"):
            self.switch(1 - self.page)
        elif key in ("1", "2"):
            self.switch(int(key) - 1)
        elif key in ("h", "Left", "l", "Right"):
            self.horizontal(key in ("l", "Right"))
        elif key in ("j", "k"):
            self.vertical(1 if key == "j" else -1)
        elif key in ("Space", "d", "Ctrl+d") or raw == b"\x1b[6~":
            self.scroll(self.size - 1)
        elif key in ("Shift+Space", "u", "Ctrl+u") or raw == b"\x1b[5~":
            self.scroll(1 - self.size)
        elif key in ("g", "G"):
            self.pos = 0 if key == "g" else len(self.items) - 1
