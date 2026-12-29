"""One action catalogue for the tmux host, Side viewer, menus and key editor."""

import json
import os
import re
import select
from pathlib import Path

# module, labels, default preview keys. Context overrides are listed below.
_SPEC = {
    "mode.toggle": (1, "切换模式", "Toggle mode", ""),
    "mode.preview": (1, "进入预览", "Enter Preview", ""),
    "mode.insert": (2, "回输入", "Back to input", "i"),
    "workspace.manage": (1, "管理窗口", "Agent windows", "A"),
    "workspace.previous": (1, "上个窗口", "Previous agent", "<"),
    "workspace.next": (1, "下个窗口", "Next agent", ">"),
    "workspace.quit": (1, "退出工作区", "Quit workspace", "Q"),
    "focus.switch": (2, "切换区域", "Switch pane", "Tab"),
    "focus.output": (2, "聚焦输出", "Focus Output", "1"),
    "view.fullscreen": (3, "全屏", "Fullscreen", "F"),
    "move.down": (3, "向下", "Down", "j Down"),
    "move.up": (3, "向上", "Up", "k Up"),
    "move.left": (3, "向左", "Left", "h Left"),
    "move.right": (3, "向右", "Right", "l Right"),
    "move.halfup": (3, "上半屏", "Half page up", "u Ctrl+u"),
    "move.halfdown": (3, "下半屏", "Half page down", "d Ctrl+d"),
    "move.first": (3, "开头", "First", "gg"),
    "move.last": (3, "末尾", "Last", "G"),
    "move.word": (3, "下一词", "Next word", "w"),
    "move.back": (3, "上一词", "Previous word", "b"),
    "move.start": (3, "行首", "Line start", "0"),
    "move.end": (3, "行尾", "Line end", "$"),
    "page.previous": (3, "上一页", "Previous page", ""),
    "page.next": (3, "下一页", "Next page", ""),
    "history.previous": (3, "本条或上条开头", "Start of this or previous answer", "["),
    "history.next": (3, "下一条回答开头", "Start of next answer", "]"),
    "history.section_prev": (3, "上一节", "Previous section", "{"),
    "history.section_next": (3, "下一节", "Next section", "}"),
    "history.sections": (3, "章节目录", "Headings", "#"),
    "view.review": (5, "本轮审阅", "Review last turn", "B"),
    "history.open": (3, "问答历史", "Turn history", "a"),
    "align.center": (3, "当前行居中", "Center line", "zz"),
    "align.top": (3, "当前行置顶", "Line to top", "zt"),
    "align.bottom": (3, "当前行置底", "Line to bottom", "zb"),
    "align.previous": (3, "本条或上条回答居中", "Center this or previous answer", "z["),
    "align.next": (3, "下一回答并居中", "Center next answer", "z]"),
    "align.section_prev": (3, "上一节并居中", "Center previous section", "z{"),
    "align.section_next": (3, "下一节并居中", "Center next section", "z}"),
    "search.word": (3, "查找光标下的词", "Find word under cursor", "*"),
    "search.open": (3, "查找", "Find", "/"),
    "search.next": (3, "下一个", "Next match", "n"),
    "search.previous": (3, "上一个", "Previous match", "N"),
    "link.copy": (4, "复制链接目标", "Copy link target", "yf yF"),
    "link.multi": (4, "多选文件", "Select multiple files", "gF"),
    "tab.search": (5, "标签与最近访问", "Tabs and recent", "T"),
    "tab.restore": (5, "恢复关闭的文件", "Reopen closed file", "X"),
    "tab.last": (5, "切回上个标签", "Last visited tab", "^"),
    "jump.back": (5, "Side 阅读后退", "Side history back", ""),
    "jump.forward": (5, "Side 阅读前进", "Side history forward", ""),
    "file.reload": (5, "刷新文件", "Reload file", "r"),
    "mark.set": (3, "标记位置", "Set reading mark", "m"),
    "mark.jump": (3, "回到标记", "Jump to mark", chr(96)),
    "link.hints": (4, "链接", "Link hints", "f"),
    **{f"tab.{n}": (5, f"标签 {n}", f"Tab {n}", str(n + 1)) for n in range(1, 5)},
    "tab.more": (5, "更多标签", "More tabs", "6"),
    "tab.previous": (5, "上一标签", "Previous tab", "H gT"),
    "tab.next": (5, "下一标签", "Next tab", "L gt"),
    "tab.close": (5, "关闭标签", "Close tab", "x"),
    "side.hide": (5, "收起", "Hide Side", "q"),
    "view.zoom_in": (5, "局部放大", "Zoom in", "+"),
    "view.zoom_out": (5, "局部缩小", "Zoom out", "-"),
    "view.ask": (7, "引用提问", "Ask about preview", "e"),
    "view.quality": (5, "切换画质", "Cycle quality", "R"),
    "view.trim": (5, "PDF 裁边 / 原页", "Trim PDF margins", "M"),
    "view.text": (5, "版面 / 正文", "Layout / text", "p"),
    "browser.toggle": (6, "目录", "File browser", "t"),
    "browser.enter": (6, "确认打开", "Open selected", ""),
    "browser.hidden": (6, "隐藏文件", "Hidden files", ""),
    "browser.refresh": (6, "刷新目录", "Refresh directory", ""),
    "selection.restore": (7, "恢复上次选区", "Reselect last selection", "gv"),
    "copy.to_end": (7, "复制到行尾", "Copy to end of line", "y$"),
    "selection.start": (7, "选区", "Select", "v"),
    "selection.line": (7, "行选", "Select lines", "V"),
    "selection.anchor": (7, "重设选区起点", "Reset anchor", ""),
    "selection.swap": (7, "交换端点", "Swap ends", ""),
    "copy.text": (7, "复制", "Copy", ""),
    "copy.line": (7, "复制行", "Copy lines", "Y yy"),
    "copy.path": (7, "路径", "Copy path", "c"),
    "file.open": (9, "外部打开", "Open externally", "o"),
    "file.choose": (9, "选择应用", "Open with", "O"),
    "host.agents": (10, "会话管理", "Agents", ""),
    "host.subagents": (10, "子代理列表", "Subagents", ""),
    "host.chat": (10, "原生侧聊", "Sidebar", ""),
    "host.main": (10, "主对话输入", "Main composer", ""),
    "settings.open": (1, "设置", "Settings", ""),
    "hints.toggle": (1, "提示栏开关", "Toggle hints", ""),
    "help.actions": (1, "帮助", "Help", "?"),
}
ACTIONS = {a: entry[:3] for a, entry in _SPEC.items()}
DEFAULTS = {
    "global": {"F6": "mode.toggle"},
    "preview": {k: a for a, entry in _SPEC.items() for k in entry[3].split()},
    "preview.paged": {
        k: "page.previous" if k in ("h", "Left", "Up") else "page.next"
        for k in ("h", "Left", "Up", "l", "Right", "Down")
    } | {"Space": "page.next", "Shift+Space": "page.previous"},
    "preview.paged.fullscreen": {},
    "browser": {
        "Enter": "browser.enter",
        ".": "browser.hidden",
        "r": "browser.refresh",
    },
    "visual": {"y": "copy.text", "Ctrl+c": "copy.text", "o": "selection.swap", "Space": "selection.anchor"},
    "leader": {"key": ""},
    "leader.bindings": {},
}
# Canonical actions, not the user's bindings, drive the existing document adapters.
CANONICAL = {a: entry[3].split()[0] for a, entry in _SPEC.items() if entry[3]}
CANONICAL.update(
    {a: k for scope in ("visual", "browser") for k, a in DEFAULTS[scope].items()}
)
CANONICAL["copy.text"] = "y"
PAGES = {"page.previous", "page.next"}
COMMON = (
    set(ACTIONS)
    - PAGES
    - {
        "mode.toggle",
        "mode.preview",
        "selection.swap",
        "selection.anchor",
        "browser.enter",
        "browser.hidden",
        "browser.refresh",
    }
)
MOVES = {a for a in ACTIONS if a.startswith("move.")}
ALLOWED = {
    "global": {"mode.toggle", "mode.insert", "mode.preview"},
    "preview": COMMON,
    "preview.paged": PAGES,
    "preview.paged.fullscreen": PAGES,
    "browser": MOVES
    | set(DEFAULTS["browser"].values())
    | {"search.open", "search.next", "search.previous"},
    "visual": MOVES
    | {"view.ask", "selection.anchor", "selection.swap", "selection.start", "selection.line", "copy.text", "copy.line"},
    "leader.bindings": COMMON,
}
SPECIAL = {
    b"\x1b": "Escape",
    b"\r": "Enter",
    b"\n": "Enter",
    b"\t": "Tab",
    b" ": "Space",
    b"\x7f": "Backspace",
    b"\x1b[Z": "Shift+Tab",
    b"\x1b[32;2u": "Shift+Space",
    b"\x1b[27;2;32~": "Shift+Space",
    **{
        b"\x1b[" + bytes([65 + i]): name
        for i, name in enumerate(("Up", "Down", "Right", "Left"))
    },
    **{b"\x1bO" + bytes([80 + i]): f"F{i + 1}" for i in range(4)},
    **{
        f"\x1b[{n}~".encode(): f"F{i + 1}"
        for i, n in enumerate((11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 23, 24))
    },
    **{bytes([n]): "Ctrl+" + chr(96 + n) for n in range(1, 27) if n not in (9, 10, 13)},
}
FUNCTION_KEYS = {f"F{n}" for n in range(1, 13)}


def key_name(raw):
    if raw in SPECIAL:
        return SPECIAL[raw]
    if len(raw) == 1 and 33 <= raw[0] <= 126:
        return raw.decode("ascii")
    return ""


# Only reading commands accept IME punctuation. Preserve raw text in prompts,
# searches and the viewer, and respect keys that have been rebound or removed.
READING_BRACKETS = {"【": "[", "】": "]", "［": "[", "］": "]", "｛": "{", "｝": "}"}


def reading_aliases(preview):
    for char, key in READING_BRACKETS.items():
        if preview.get(key) in (
            "history.previous", "history.next", "history.section_prev", "history.section_next"
        ):
            yield char, key


SEQUENCES = frozenset(prefix + chr(c) for prefix in "gyz" for c in range(33, 127))
REPEATABLE = (MOVES - {"move.first", "move.last", "move.start", "move.end"}) | {
    "history.previous", "history.next", "history.section_prev", "history.section_next",
    "search.next", "search.previous",
}


def validate(keys):
    if set(keys) != set(DEFAULTS) or any(
        not isinstance(m, dict) for m in keys.values()
    ):
        raise ValueError("Invalid keymap scopes")
    for scope, allowed in ALLOWED.items():
        for key, action in keys[scope].items():
            if not isinstance(action, str) or action not in allowed:
                raise ValueError(f"{scope}: invalid action {action!r}")
            if scope == "global":
                if key not in FUNCTION_KEYS:
                    raise ValueError("Mode keys: F1–F12")
            elif not (
                (scope == "preview" and key in SEQUENCES)
                or (key in SPECIAL.values() and key != "Escape")
                or (len(key) == 1 and "!" <= key <= "~")
            ):
                raise ValueError(f"Unsupported key: {key!r}")
            elif key in keys["global"]:
                raise ValueError(f"{key}: reserved mode key")
    if set(keys["global"].values()) not in (
        {"mode.toggle"},
        {"mode.insert", "mode.preview"},
    ):
        raise ValueError("Require a toggle or both Insert and Preview keys")
    if set(keys["leader"]) != {"key"}:
        raise ValueError("Invalid leader table")
    leader = keys["leader"]["key"]
    if not isinstance(leader, str) or (
        leader and not (len(leader) == 1 and "!" <= leader <= "~")
    ):
        raise ValueError("Leader: one printable ASCII key")
    used = keys["preview"]
    prefixes = {s[0] for s in SEQUENCES if s in used}
    for prefix in prefixes:
        if prefix in used:
            raise ValueError(f"{prefix} conflicts with a sequence")
    if leader and (
        leader in used
        or leader in prefixes
        or any(
            leader in keys[s]
            for s in ("browser", "preview.paged", "preview.paged.fullscreen")
        )
    ):
        raise ValueError("Leader conflicts with a binding")


def current():
    sock = os.getenv("YANZI_SOCKET")
    if sock:
        return json.loads(Path(sock).with_name("effective.json").read_text())["keys"]
    return DEFAULTS


def return_key(raw):
    return current()["global"].get(key_name(raw)) in ("mode.insert", "mode.toggle")


def events():
    """Frame input without confusing a split CSI/UTF-8 sequence with Escape."""
    pending = b""
    while True:
        if not pending:
            pending = os.read(0, 4096)
            if not pending:
                return
        if pending.startswith(b"\x1b"):
            match = re.match(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.)", pending)
            if match:
                size = match.end()
            elif (
                len(pending) < 96
                and (len(pending) == 1 or pending.startswith((b"\x1b[", b"\x1bO")))
                and select.select([0], [], [], 0.05)[0]
                and (more := os.read(0, 4096))
            ):
                pending += more
                continue
            else:
                size = 1
        else:
            n = pending[0]
            size = 1 if n < 192 else 2 if n < 224 else 3 if n < 240 else 4
            while len(pending) < size and (more := os.read(0, 4096)):
                pending += more
        event, pending = pending[:size], pending[size:]
        yield event
