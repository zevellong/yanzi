"""Staged preferences and scoped key bindings for `yanzi settings` / `keys`."""

import os
import re
import shlex
import shutil
import sys
import termios
import tty
from copy import deepcopy
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from typing import NamedTuple

from rich.cells import set_cell_size

from yanzi_cli.workspace import themes
from yanzi_cli.workspace.i18n import language, translator

MODULES = (
    ("常规", "General"),
    ("模式与焦点", "Mode & focus"),
    ("阅读导航", "Reading"),
    ("链接选择", "Links"),
    ("Side 文件", "Side files"),
    ("文件浏览器", "File browser"),
    ("选区与复制", "Selection & copy"),
    ("鼠标", "Mouse"),
    ("文件规则", "File rules"),
    ("宿主与会话", "Host & sessions"),
    ("高级", "Advanced"),
)


class Row(NamedTuple):
    module: int
    name: str
    zh: str
    en: str
    scope: str = ""


OPTIONS = (
    Row(1, "language", "语言 / Language", "Language / 语言"),
    Row(1, "default_agent", "默认 Agent", "Default agent"),
    Row(1, "theme", "预览配色", "Preview theme"),
    Row(1, "mode.scheme", "模式键方案", "Mode keys"),
    Row(1, "preset", "键位预设", "Key preset"),
    Row(1, "hints", "常驻提示栏", "Shortcut hints"),
    Row(1, "background", "关窗后继续运行", "Continue in background"),
    Row(1, "codex_speed", "Codex 滚轮倍率", "Codex wheel speed"),
    Row(2, "remember_focus", "再次进入时恢复焦点", "Remember reading focus"),
    Row(
        2,
        "count_prefix",
        "普通模式数字前缀（替代 1–6 定位）",
        "Normal counts instead of 1–6 tabs",
    ),
    Row(2, "leader.key", "Leader 前缀", "Leader prefix", "leader"),
    Row(5, "preview.quality", "渲染画质", "Render quality"),
    Row(5, "preview.local_quality", "自动 · 本地画质", "Auto · local quality"),
    Row(5, "preview.ssh_quality", "自动 · SSH 画质", "Auto · SSH quality"),
    Row(5, "preview.progressive", "连续操作时降低画质", "Fast frames during navigation"),
    Row(5, "preview.idle_upgrade_ms", "停止后恢复画质", "Upgrade after idle"),
    Row(5, "preview.diagnostics", "渲染耗时与输出量", "Frame timing and size"),
    Row(5, "side_width", "Side 宽度", "Side width"),
    Row(6, "natural", "文件名自然排序", "Natural sort"),
    Row(6, "hidden", "显示隐藏文件", "Show hidden files"),
    Row(8, "mouse_pages", "全屏多页版面鼠标翻页", "Fullscreen mouse paging"),
    Row(9, "html_text", "HTML 默认正文", "Open HTML as text"),
    Row(9, "pdf_text", "PDF 默认正文", "Open PDF as text"),
    Row(9, "terminal_browser", "本机终端浏览器", "Local terminal browser"),
    Row(11, "effective", "生效键位与帮助", "Effective keys & help"),
    Row(11, "validate", "检查键位冲突", "Check conflicts"),
    Row(11, "diagnostics", "测试终端键码", "Test terminal keys"),
    Row(11, "revert", "撤销全部修改", "Discard all edits"),
    Row(11, "reset", "恢复默认键位", "Reset all keys"),
)

ENTER = (b"\r", b"\n")
ESC = b"\x1b"
UP = (b"k", b"\x1b[A", b"\x1bOA")
DOWN = (b"j", b"\x1b[B", b"\x1bOB")
LEFT = (b"h", b"\x1b[D", b"\x1bOD")
RIGHT = (b"l", b"\x1b[C", b"\x1bOC")
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)M")
DUAL = {"F2": "mode.insert", "F6": "mode.preview"}
LEADER_SCOPES = ("preview", "browser", "preview.paged", "preview.paged.fullscreen")


def bindings(keys, row):
    table = keys[row.scope]
    if row.scope == "leader":
        return [table["key"]] if table["key"] else []
    return [k for k, v in table.items() if v == row.name]


def collides(key, other):
    return key == other or any(
        len(a) == 1 and a in "gyz" and len(b) == 2 and b.startswith(a)
        for a, b in ((key, other), (other, key))
    )


class Editor:
    def __init__(self, p, keys, registry, direct):
        self.original = p, keys
        self.p, self.keys = deepcopy(self.original)
        self.registry = registry
        self.defaults = registry.DEFAULTS
        self.events = iter(registry.events())
        self.rows = list(OPTIONS)
        for scope, allowed in registry.ALLOWED.items():
            for name, (module, zh, en) in registry.ACTIONS.items():
                if name not in allowed:
                    continue
                if scope == "global":
                    # Place the active mode keys directly below the scheme.
                    self.rows.insert(3, Row(1, name, zh, en, scope))
                else:
                    if scope == "leader.bindings":
                        module = 2
                    self.rows.append(Row(module, name, zh, en, scope))
        self.rows.sort(key=lambda r: r.module)
        self.all_keys = direct
        self.module = 1
        self.sidebar = False
        self.index = self.slot = 0
        self.query = self.notice = ""

    def tr(self, zh, en):
        return translator(language(self.p))(zh, en)

    def items(self):
        found = []
        words = self.query.casefold().split()
        for row in self.rows:
            if row.scope == "global" and row.name not in self.keys["global"].values():
                continue
            if not self.query:
                if self.all_keys:
                    if row.scope:
                        found.append(row)
                elif row.module == self.module:
                    found.append(row)
                continue
            names = bindings(self.keys, row) if row.scope else []
            text = " ".join([row.scope, row.name, row.zh, row.en, *names]).casefold()
            if all(word in text for word in words):
                found.append(row)
        if self.all_keys and not self.query:
            # Keep the effective map together, ahead of optional overrides.
            found.sort(key=lambda r: r.scope != "leader" and not bindings(self.keys, r))
        if self.query:
            # A literal key search distinguishes f from F. Prefer normal bindings
            # to the same unbound action in the optional leader table.
            found.sort(
                key=lambda r: (
                    not (r.scope and self.query in bindings(self.keys, r)),
                    self.query != r.name,
                    r.scope == "leader.bindings",
                )
            )
        return found

    def value(self, row, selected):
        tr, name = self.tr, row.name
        if row.scope:
            names = bindings(self.keys, row)
            if selected and len(names) > 1:
                names[self.slot] = f"[{names[self.slot]}]"
            if row.scope == "leader":
                return self.keys["leader"]["key"] or tr("关闭", "Off")
            if row.scope == "leader.bindings" and names:
                prefix = self.keys["leader"]["key"] or tr("关闭", "Off")
                return "  ".join(f"{prefix} → {k}" for k in names)
            return "  ".join(names) or "—"
        if name.startswith("preview."):
            v = self.p["preview"][name.split(".")[1]]
            if isinstance(v, bool):
                return tr("开", "On") if v else tr("关", "Off")
            if isinstance(v, int):
                return f"{v} ms"
            return v.upper() if v == "hd" else v.title()
        if name == "mode.scheme":
            return (
                tr("单键切换", "Toggle") if self.toggle else tr("双键定位", "Separate")
            )
        if name == "preset":
            return "Default" if self.keys == self.defaults else tr("自定义", "Custom")
        if name == "language":
            return {
                "zh": "简体中文",
                "en": "English",
                "auto": tr("跟随系统", "System"),
            }[self.p[name]]
        if name == "default_agent":
            return {
                "last": tr("上次使用", "Last used"),
                "codex": "Codex",
                "claude": "Claude Code",
                "agy": "agy",
            }[self.p[name]]
        if name == "theme":
            palette = themes.theme(self.p)
            return tr(palette.zh, palette.en)
        if name == "codex_speed":
            return f"{self.p[name]:g}×" if self.p[name] else tr("跟随 Codex", "Native")
        if name == "side_width":
            return f"{self.p[name]}%"
        if name == "terminal_browser":
            return shlex.join(self.p[name]) or tr("系统默认", "System")
        if name in self.p:
            return tr("开", "On") if self.p[name] else tr("关", "Off")
        return "›"

    @property
    def toggle(self):
        return "mode.toggle" in self.keys["global"].values()

    def detail(self, row):
        tr = self.tr
        if row.scope:
            text = f"{row.scope}  ·  {row.name}"
            names = bindings(self.keys, row)
            if len(names) > 1:
                text = f"[{self.slot + 1}/{len(names)} {names[self.slot]}]  {text}"
            if row.scope == "global":
                return text + "  ·  F1–F12"
            if row.scope.startswith("leader"):
                return text + tr(
                    "  ·  仅普通预览，d 关闭", "  ·  Preview only; d disables"
                )
            return text
        if row.name in ("background", "codex_speed", "default_agent"):
            note = tr("下次启动生效", "Next launch")
        elif row.name == "theme":
            note = tr(
                "←→ 试色，s 保存到当前和新窗口",
                "←→ Preview colours, s applies to this and future windows",
            )
        elif row.name == "count_prefix":
            note = tr(
                "1–99 次移动。用 Tab 切区，gt / gT 换标签。选区始终支持计数",
                "Repeat 1–99. Tab switches panes, gt/gT tabs. Visual always supports counts",
            )
        elif row.name == "remember_focus":
            note = tr(
                "首次进入或关闭记忆时聚焦 Output", "First entry or Off: focus Output"
            )
        elif row.name == "mouse_pages":
            note = tr(
                "仅全屏多页版面正文，客户端可能截获右键",
                "Page body only; the client may intercept right-click",
            )
        elif row.name == "terminal_browser":
            note = tr(
                "仅本机，SSH 由客户端打开", "Local only; SSH links open on the client"
            )
        elif row.name == "preview.diagnostics":
            note = tr("显示帧耗时与大小，记录在窗口私有目录", "Show times and bytes, log in private window storage")
        elif row.name == "preview.ssh_quality":
            note = tr("弱网选 Fast，停下后仍保持 Fast", "Use Fast to stay on Fast even when idle")
        elif row.name.startswith("preview."):
            note = tr("保存后应用到当前工作区及新窗口", "Applies to this workspace and future windows on save")
        elif row.name == "diagnostics":
            note = tr(
                "终端可能无法区分 Shift+Space 和 Space",
                "Shift+Space may arrive as Space",
            )
        elif row.name in self.p or row.name == "mode.scheme":
            note = tr("保存后应用到本窗口及新窗口", "On save: this and future windows")
        else:
            note = self.tr(row.zh, row.en)
        return f"{row.name}  ·  {note}"

    def draw(self, rows, prompt, hint):
        tr = self.tr
        width, height = shutil.get_terminal_size()
        width = max(1, width - 1)
        self.page = max(1, height - 4)
        self.split = 25 if width >= 86 else 0
        self.module_top = max(self.module - self.page, 0)
        self.index = min(self.index, max(0, len(rows) - 1))
        self.top = max(0, min(self.index - self.page // 2, len(rows) - self.page))
        current = rows[self.index] if rows else None
        if current and current.scope:
            self.slot = min(self.slot, max(0, len(bindings(self.keys, current)) - 1))
        color = sys.stdout.isatty()

        def cell(text, size, style="0"):
            text = set_cell_size("".join(c for c in text if c.isprintable()), size)
            return f"\033[{style}m{text}\033[0m" if color else text

        palette = themes.theme(self.p)
        accent = f"38;5;{palette.accent}"
        title = "Keys" if self.all_keys else "Settings"
        dirty = " *" if (self.p, self.keys) != self.original else ""
        section = tr(*MODULES[self.module - 1])
        if self.query:
            section = "/" + self.query
        elif self.all_keys:
            section = tr("生效键位", "Effective keys")
        if self.sidebar:
            section = tr("模块", "Modules")
        if not self.split and not self.all_keys and not self.query:
            section += f" ({self.module}/{len(MODULES)})"
        lines = [
            cell(
                f" yanzi {title}{dirty}  ·  {section}  {self.index + bool(rows)}/{len(rows)}",
                width,
                "1;" + accent,
            )
        ]
        active = palette.active
        for i in range(self.page):
            line = ""
            if self.split or self.sidebar:
                m = self.module_top + i + 1
                label = f" {m:02}  {tr(*MODULES[m - 1])}" if m <= len(MODULES) else ""
                style = active if self.sidebar else "1;" + accent
                line = cell(
                    label, self.split or width, style if m == self.module else "0"
                )
            if self.split or not self.sidebar:
                n, w = self.top + i, max(1, width - self.split)
                label = tr("无匹配项", "No matches") if not rows and i == 0 else ""
                selected = n == self.index and not self.sidebar
                if n < len(rows):
                    r = rows[n]
                    left = max(1, min(w - 2, w // 2, 38))
                    label = (
                        set_cell_size(" " + tr(r.zh, r.en), left)
                        + " "
                        + self.value(r, selected)
                    )
                    if r.scope:
                        label += "   " + r.scope
                line += cell(label, w, active if selected else "0")
            lines.append(line)
        detail = self.detail(current) if current and not self.sidebar else ""
        if self.sidebar:
            tools = tr("↑↓ 选择  Enter 进入", "↑↓ Select  Enter Open")
        elif current and current.scope:
            tools = tr(
                "Enter 录制  a 备用  ←→ 选键  d 清除  r 默认",
                "Enter Record  a Add  ←→ Pick key  d Clear  r Reset",
            )
        else:
            tools = tr(
                "↑↓ 选择  Enter 编辑  R 默认键位", "↑↓ Select  Enter Edit  R Reset keys"
            )
        footer = tr(
            "s 保存  q 取消  / 搜索  ? 键位  Tab 模块",
            "s Save  q Cancel  / Search  ? Keys  Tab Modules",
        )
        if width < 52:
            footer = tr("s存 q退 Tab模块 /搜 ?键", "s Save q Exit Tab Menu / ?")
            if current and current.scope and not self.sidebar:
                tools = tr("Enter 录制 a+ ←→ d清 r重置", "Enter Bind a+ ←→ d- r Reset")
        lines += [
            cell(" " + (self.notice or detail), width, "93" if self.notice else accent),
            cell(" " + (prompt or tools), width, "1;93" if prompt else "0"),
            cell(" " + (hint or footer), width, accent),
        ]
        if color:
            print(
                "\033[H" + "\r\n".join(lines[-height:]) + "\033[J", end="", flush=True
            )
        else:
            print("\n".join(line.rstrip() for line in lines), flush=True)

    def read(self, prompt="", hint="", *, recording=False):
        self.draw(self.items(), prompt, hint)
        self.notice = ""
        data = next(self.events)
        while data.startswith(b"\x1b[<") and data.endswith(b"m"):
            data = next(self.events)  # Ignore release after a click entered a dialog.
        if not data or (not recording and data == b"\x03"):
            raise EOFError
        if os.getenv("YANZI_SOCKET") and self.registry.return_key(data):
            from yanzi_cli.workspace.control import focus as control_focus
            control_focus(
                "input"
            )
            raise EOFError
        return data

    def text(self, name):
        tr = self.tr
        search = name == "/"
        hint = {
            "/": tr("动作、作用域或按键", "Action, scope or key"),
            "codex_speed": tr("0 原生 / 0.1–20", "0 native / 0.1–20"),
            "side_width": "20–75 %",
            "terminal_browser": tr(
                "程序和参数，留空为默认", "Program + args; empty = default"
            ),
        }[name]
        previous = self.query, self.index, self.slot
        text = shlex.join(self.p[name]) if name == "terminal_browser" else ""
        while True:
            if search:
                self.query = text
                self.index = self.slot = 0
            data = self.read(
                f"{name} › {text}▏",
                hint + tr("  Enter 确认  Esc 返回", "  Enter OK  Esc Back"),
            )
            if data == ESC:
                self.query, self.index, self.slot = previous
                return
            if data in ENTER:
                try:
                    if name == "codex_speed":
                        n = float(text)
                        if n != 0 and not 0.1 <= n <= 20:
                            raise ValueError
                        self.p[name] = n or None
                    elif name == "side_width":
                        n = int(text)
                        if not 20 <= n <= 75:
                            raise ValueError
                        self.p[name] = n
                    elif name == "terminal_browser":
                        args = shlex.split(text)
                        if not all(args):
                            raise ValueError
                        self.p[name] = args
                    elif search:
                        rows = self.items()
                        if rows and rows[0].scope:
                            names = bindings(self.keys, rows[0])
                            if self.query in names:
                                self.slot = names.index(self.query)
                    return
                except ValueError:
                    self.notice = tr("无效值 · ", "Invalid value · ") + hint
            elif data in (b"\x7f", b"\b"):
                text = text[:-1]
            elif data == b"\x15":
                text = ""
            elif (
                (char := data.decode(errors="ignore"))
                and char.isprintable()
                and len(char) == 1
            ):
                text += char
            elif search and (key := self.registry.key_name(data)):
                text = key

    def capture(self, scope):
        tr = self.tr
        prompt = tr("请按键", "Press a key") if scope else os.getenv("TERM", "?")
        key = ""
        while True:
            hint = tr("Esc 取消", "Esc Cancel")
            if key and scope:
                hint = (
                    tr("Enter 确认  其他键重录  ", "Enter Accept  Other key retry  ")
                    + hint
                )
            data = self.read(prompt, hint, recording=True)
            if data == ESC:
                return None
            if data in ENTER and key and scope:
                return key
            name = self.registry.key_name(data)
            key = (
                key + name
                if scope == "preview" and key + name in self.registry.SEQUENCES
                else name
            )
            label = key or tr("不支持", "Unsupported")
            prompt = f"{label}   ·   {data.hex(' ')}"

    def stage(self, keys):
        try:
            self.registry.validate(keys)
        except ValueError as exc:
            self.notice = str(exc)
            return
        self.keys = keys

    def rebind(self, row, names):
        """Resolve collisions on a copy. Never consume a binding implicitly."""
        tr = self.tr
        old = bindings(self.keys, row)
        if len(names) != len(set(names)):
            self.notice = tr("已绑定此键", "Already assigned to this action")
            return
        scope = row.scope
        candidate = deepcopy(self.keys)
        # Treat the leader as a key in ordinary Preview for conflict checking,
        # but persist it separately so changing it preserves the suffixes.
        prefix = candidate["leader"]["key"]
        candidate["leader"] = {prefix: "leader.key"} if prefix else {}
        for key in old:
            del candidate[scope][key]
        scopes = [scope]
        if scope == "leader":
            scopes.extend(LEADER_SCOPES)
        elif scope == "global":
            scopes = list(candidate)
        elif scope in LEADER_SCOPES:
            scopes.append("leader")
        conflicts = [
            (s, k, v)
            for s in scopes
            for k, v in candidate[s].items()
            if any(collides(k, name) for name in names)
        ]
        if conflicts:
            removed = [k for k in old if k not in names]
            can_swap = len(removed) == len(conflicts) == 1
            hint = tr("x 交换  ", "x Swap  ") if can_swap else ""
            hint += tr("o 覆盖  Esc 取消", "o Overwrite  Esc Cancel")
            prompt = tr("冲突：", "Conflict: ") + ", ".join(
                f"{k} → {v}" for _, k, v in conflicts
            )
            while (choice := self.read(prompt, hint)) not in (ESC, b"o", b"x"):
                pass
            if choice == ESC or (choice == b"x" and not can_swap):
                return
            for s, k, v in conflicts:
                del candidate[s][k]
                if choice == b"x":
                    candidate[s][removed[0]] = v
        candidate[scope].update(dict.fromkeys(names, row.name))
        candidate["leader"] = {"key": next(iter(candidate["leader"]), "")}
        self.stage(candidate)

    def edit_binding(self, row, data):
        names = bindings(self.keys, row)
        if data in LEFT + RIGHT:
            self.slot = (self.slot + (1 if data in RIGHT else -1)) % max(1, len(names))
            return
        if data == b"r":
            names = bindings(
                {"global": DUAL}
                if row.scope == "global" and not self.toggle
                else self.defaults,
                row,
            )
        elif data == b"d":
            if names:
                names.pop(self.slot)
        else:
            key = self.capture(row.scope)
            if not key:
                return
            if data == b"a" and row.scope != "leader":
                self.slot = len(names)
            names[self.slot : self.slot + 1] = [key]
        self.rebind(row, names)
        # An assignment can move an unbound row into the effective list or
        # change the first result of a key search. Keep editing this action.
        rows = self.items()
        if row in rows:
            self.index = rows.index(row)
        else:
            self.select(row.module)
            self.index = self.items().index(row)

    def edit(self, name, data):
        tr = self.tr
        if name.startswith("preview."):
            from yanzi_cli.preview.quality import MODES
            p, key = self.p["preview"], name.split(".")[1]
            value = p[key]
            if isinstance(value, bool):
                p[key] = not value
                return
            choices = MODES if key == "quality" else MODES[1:]
            if key == "idle_upgrade_ms":
                choices = sorted({200, 350, 500, 750, 1000, 1500, value})
            p[key] = choices[(choices.index(value) + (-1 if data in LEFT else 1)) % len(choices)]
        elif name == "default_agent":
            choices = ("last", "codex", "claude", "agy")
            delta = -1 if data in LEFT else 1
            self.p[name] = choices[(choices.index(self.p[name]) + delta) % len(choices)]
        elif name in ("language", "theme"):
            choices = (
                tuple(themes.THEMES) if name == "theme" else ("auto", "en", "zh")
            )
            self.p[name] = choices[
                (choices.index(self.p[name]) + (-1 if data in LEFT else 1))
                % len(choices)
            ]
        elif name in ("side_width", "codex_speed", "terminal_browser"):
            self.text(name)
        elif name == "mode.scheme":
            scheme = DUAL if self.toggle else self.defaults["global"]
            prompt = "  ".join(f"{k} → {v}" for k, v in scheme.items())
            if (
                self.read(
                    prompt,
                    tr("y 替换模式键  Esc 返回", "y Replace mode keys  Esc Back"),
                )
                == b"y"
            ):
                self.stage({**self.keys, "global": scheme.copy()})
        elif name in ("preset", "reset", "revert"):
            msg = (
                tr("撤销全部修改？", "Discard all edits?")
                if name == "revert"
                else tr("恢复默认键位？", "Restore default keys?")
            )
            if self.read(msg, tr("y 确认  Esc 返回", "y Confirm  Esc Back")) == b"y":
                if name == "revert":
                    self.p, self.keys = deepcopy(self.original)
                else:
                    self.stage(deepcopy(self.defaults))
        elif name == "diagnostics":
            self.capture("")
        elif name == "validate":
            self.notice = tr("键位检查通过", "No conflicts")
            self.stage(self.keys)
        elif name == "effective":
            self.select(self.module, not self.all_keys)
        else:
            self.p[name] = not self.p[name]

    def select(self, module, all_keys=False):
        self.module, self.all_keys = module, all_keys
        self.query = ""
        self.index = self.slot = 0
        self.sidebar = False

    def loop(self, save):
        while True:
            data = self.read()
            rows = self.items()
            if match := MOUSE.fullmatch(data):
                button, x, y = map(int, match.groups())
                if button in (64, 65):
                    data = b"k" if button == 64 else b"j"
                elif button == 0 and 2 <= y <= self.page + 1:
                    if x <= self.split or (not self.split and self.sidebar):
                        m = self.module_top + y - 1
                        if m <= len(MODULES):
                            self.select(m)
                        continue
                    index = self.top + y - 2
                    if index >= len(rows):
                        continue
                    self.sidebar, self.index, self.slot = False, index, 0
                    data = b"\r"
            if data in (b"s", b"\x13"):
                try:
                    self.registry.validate(self.keys)
                    save(self.p, self.keys)
                    return
                # Persistence and hot-reload failures must leave the draft editable.
                except Exception as exc:  # noqa: BLE001
                    self.notice = self.tr("未保存：", "Not saved: ") + str(exc)
            elif data == ESC and self.query:
                self.select(self.module, self.all_keys)
            elif data == ESC and self.sidebar:
                self.sidebar = False
            elif data in (ESC, b"q"):
                return
            elif data == b"/":
                self.sidebar = False
                self.text("/")
            elif data == b"?":
                self.edit("effective", data)
            elif data == b"R":
                self.edit("reset", data)
            elif data == b"\t":
                if self.sidebar:
                    self.select(self.module)
                else:
                    self.sidebar = True
            elif data in UP + DOWN + (b"\x1b[5~", b"\x1b[6~"):
                if data in UP + DOWN:
                    step = -1 if data in UP else 1
                else:
                    step = -self.page if data == b"\x1b[5~" else self.page
                if self.sidebar:
                    self.select((self.module - 1 + step) % len(MODULES) + 1)
                    self.sidebar = True
                else:
                    self.slot = 0
                    self.index = (self.index + step) % max(1, len(rows))
            elif self.sidebar:
                if data in ENTER + RIGHT:
                    self.select(self.module)
            elif rows:
                row = rows[self.index]
                if data in ENTER + LEFT + RIGHT + (b" ", b"a", b"d", b"r"):
                    if row.scope:
                        self.edit_binding(row, data)
                    elif data not in (b"a", b"d", b"r"):
                        self.edit(row.name, data)


def run(p, keys, save, direct=False):
    from yanzi_cli.workspace import keymap as registry
    editor = Editor(p, keys, registry, direct)
    old = termios.tcgetattr(0) if sys.stdin.isatty() else None
    try:
        if old:
            tty.setraw(0, termios.TCSANOW)
        if sys.stdout.isatty():
            print("\033[?1049h\033[?25l\033[?1000h\033[?1006h", end="", flush=True)
        editor.loop(save)
    except (StopIteration, EOFError, KeyboardInterrupt):
        pass
    finally:
        if old:
            termios.tcsetattr(0, termios.TCSADRAIN, old)
        if sys.stdout.isatty():
            print("\033[?1006l\033[?1000l\033[?25h\033[?1049l", end="", flush=True)
