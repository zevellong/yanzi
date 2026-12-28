"""Local Codex agent picker. Read only thread metadata and public messages."""

import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, nullcontext
from dataclasses import dataclass
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rich.cells import cell_len, set_cell_size
from rich.text import Text

from yanzi_cli.workspace import i18n as labels
from yanzi_cli.workspace.scope import MAIN

tr = labels.tr
from yanzi_cli.workspace import answer as source

STATUS = labels.STATUS

COLORS = {
    "completed": "#82d6ae",
    "inProgress": "#68cfff",
    "failed": "#ff8787",
    "interrupted": "#ebaa80",
    "waitingOnApproval": "#ffcb77",
    "waitingOnUserInput": "#ffcb77",
}
MUTED = "#abbaCE"
ACCENT = "#77d9e8"


def safe(value):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", value)


def fit(value, width):
    if width <= 0:
        return ""
    if cell_len(value) > width:
        return set_cell_size(value, width - 1) + "…"
    return set_cell_size(value, width)


@dataclass(frozen=True)
class Agent:
    sid: str
    name: str
    nickname: str
    status: str
    duration: str
    message: str

    @property
    def state(self):
        return tr(STATUS.get(self.status, "未知"))

    @property
    def color(self):
        return COLORS.get(self.status, MUTED)


def family(home, title):
    current = source.session(home, title)[0]
    parent = current
    with closing(source.readonly(home / "state_5.sqlite")) as state:
        # Resolve the same family even while Codex is displaying a child.
        seen = set()
        while parent not in seen:
            seen.add(parent)
            edge = state.execute(
                """
                SELECT e.parent_thread_id FROM thread_spawn_edges e
                JOIN threads t ON t.id=e.child_thread_id
                WHERE e.child_thread_id=? AND t.thread_source='subagent'
            """,
                (parent,),
            ).fetchone()
            if not edge:
                break
            parent = edge[0]
        else:
            raise ValueError("cyclic thread family")
        children = state.execute(
            """
            SELECT t.id, t.agent_path, t.agent_nickname
            FROM thread_spawn_edges e JOIN threads t ON t.id=e.child_thread_id
            WHERE e.parent_thread_id=? AND t.thread_source='subagent' AND NOT t.archived
            ORDER BY t.created_at_ms DESC, t.id
        """,
            (parent,),
        ).fetchall()
    return current, parent, children


def agents(home, title, target=None):
    _, parent, children = family(home, title)
    rows = []
    path_db = home / "thread_history_1.sqlite"
    with (
        closing(source.readonly(path_db))
        if path_db.exists()
        else nullcontext(None) as history
    ):
        for sid, path, nickname in children:
            if target and sid != target:
                continue
            # A fork can carry earlier turns. Only expose a message from this
            # child's own latest turn. Never fall back to a prior successful run.
            latest = (
                history.execute(
                    """
                SELECT t.status, t.duration_ms, (
                    SELECT substr(json_extract(i.item_json,'$.text'),1,?)
                    FROM thread_items i
                    WHERE i.thread_id=t.thread_id AND i.turn_id=t.turn_id
                      AND i.item_type='agentMessage'
                      AND ((t.status='completed' AND i.item_id=t.final_agent_item_id)
                        OR (t.status!='completed' AND json_extract(i.item_json,'$.phase')='commentary'))
                    ORDER BY i.rollout_ordinal DESC LIMIT 1)
                FROM thread_turns t WHERE t.thread_id=?
                  AND NOT EXISTS (SELECT 1 FROM thread_turns p
                      WHERE p.thread_id=? AND p.turn_id=t.turn_id)
                ORDER BY t.rollout_ordinal DESC LIMIT 1
            """,
                    (65537 if target else 321, sid, parent),
                ).fetchone()
                if history
                else None
            )
            status, duration, message = latest or (None, None, None)
            name = safe((path or sid).rsplit("/", 1)[-1]) or sid[:8]
            elapsed = "—"
            if isinstance(duration, int):
                secs = duration // 1000
                elapsed = (
                    f"{duration / 1000:.1f}s"
                    if secs < 60
                    else f"{secs // 60}m{secs % 60:02d}s"
                )
            text = (
                message if isinstance(message, str) and message else tr("暂无公开消息")
            )
            rows.append(
                Agent(
                    sid,
                    name,
                    safe(nickname or "—"),
                    status,
                    elapsed,
                    text[:65536] + ("…" if len(text) > 65536 else ""),
                )
            )
    return parent, rows


class Monitor:
    def __init__(self, tm, sid=None):
        self.tm = tm
        self.home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
        self.sid = sid
        self.parent = self.selected = None
        self.entries = []
        self.due = 0
        self.first = 0
        self.visible = 0
        self.opened = set()
        self.hints = (
            "↑↓ 选择   i 主输入   Alt+F 放大   q 收起"
            if not sid
            else "j/k 滚动   i 主输入   H/L 标签   q 收起"
        )
        self.footer = (
            "Enter 打开对话   Space 只读预览   Esc 返回"
            if not sid
            else "Enter 打开对话   Esc 返回列表"
        )

    @property
    def index(self):
        return next(
            (i for i, row in enumerate(self.entries) if row.sid == self.selected), 0
        )

    @property
    def title(self):
        if self.sid:
            return tr("子代理预览   /   ") + (
                self.entries[0].name if self.entries else tr("不可用")
            )
        if not self.entries:
            return tr("子代理   /   当前会话")
        opened = sum(row.sid in self.opened for row in self.entries)
        extra = f"    ◆ {tr('已打开')} {opened}" if opened else ""
        return f"{tr('已选')} {self.index + 1} / {len(self.entries)}" + extra

    def render(self, width, height, theme=None):
        """Use cell widths throughout, including the mouse hit area and CJK names."""
        if not self.entries:
            return Text(self.empty, style=MUTED)
        entry = self.entries[self.index]
        doc = Text()
        if self.sid:
            doc.append("● " + entry.state, style="bold " + entry.color)
            doc.append(
                "   " + entry.nickname + "   " + entry.duration + "\n\n", style=MUTED
            )
            doc.append(entry.message)
            return doc
        # Reserve space for details even when the task list is long.
        self.visible = min(
            len(self.entries), max(1, height - 8 if height >= 11 else height - 2)
        )
        self.first = max(
            0, min(self.first, self.index, len(self.entries) - self.visible)
        )
        self.first = max(self.first, self.index - self.visible + 1)
        n_time = 9 if width >= 36 else 0
        n_alias = min(16, width // 4) if width >= 50 else 0
        n_status = 12 if width >= 30 else 8
        n_name = max(1, width - 3 - n_status - n_time - n_alias)
        if width < 18:
            n_status = 0
            n_name = width - 3

        def row(name, alias, state, duration, color, selected=False, header=False):
            start = len(doc)
            bg = " on #234f70" if selected else ""
            fg = "bold #f1fbff" if selected else MUTED if header else "#d9e4f0"
            doc.append(" ❯ " if selected else "   ", style="bold " + ACCENT + bg)
            doc.append(fit(name, n_name - 1) + " ", style=fg + bg)
            if n_alias:
                doc.append(
                    fit(alias, n_alias - 1) + " ",
                    style=(MUTED if header else "#b8b2ea") + bg,
                )
            if n_status:
                doc.append(fit(state, n_status), style=color + bg)
            if n_time:
                val = fit(duration, n_time - 1).rstrip()
                doc.append(
                    " " * (n_time - cell_len(val) - 1) + val + " ",
                    style=(MUTED if header else "#b4d2df") + bg,
                )
            if selected and theme:
                doc.stylize(f"bold color({theme.fg}) on color({theme.bg})", start, len(doc))
            doc.append("\n")

        row(tr("任务"), tr("代理"), tr("状态"), tr("用时"), MUTED, header=True)
        doc.append("─" * width + "\n", style="#43576c")
        for item in self.entries[self.first : self.first + self.visible]:
            row(
                ("◆ " if item.sid in self.opened else "") + item.name,
                item.nickname,
                "● " + item.state,
                item.duration,
                item.color,
                item.sid == self.selected,
            )
        if height > self.visible + 4:
            doc.append("\n")
            label = tr("最新回复") if entry.status == "completed" else tr("最近进展")
            doc.append("  " + label, style="bold " + ACCENT)
            if n_alias == 0:
                doc.append("   " + entry.nickname, style=MUTED)
            if n_time == 0 and entry.duration != "—":
                doc.append("   " + entry.duration, style=MUTED)
            if cell_len(entry.name) >= n_name:
                doc.append("\n  " + entry.name, style="bold #dae6f1")
            doc.append("\n" + "─" * width + "\n", style="#43576c")
            doc.append(entry.message, style="#d3deea")
        return doc

    def thread_title(self):
        return self.tm("display", "-p", "-t", MAIN, "#{pane_title}")

    def refresh(self, view):
        opened = set(view.tabs.channel.clients)
        if opened != self.opened:
            view.dirty = True
            self.opened = opened
        now = time.monotonic()
        if self.due <= now:
            try:
                title = self.thread_title()
                parent, rows = agents(self.home, title, self.sid)
                if self.thread_title() != title:
                    raise ValueError("thread changed")
                self.empty = (
                    tr("已切换会话或该子代理已不可用。")
                    if self.sid
                    else tr("暂无子代理。可在主会话中请求委派任务。")
                )
            except (
                OSError,
                ValueError,
                sqlite3.Error,
                source.Unavailable,
                subprocess.SubprocessError,
            ):
                parent, rows = None, []
                self.empty = tr("无法确认当前会话，请在 Codex 使用 /subagents。")
            if parent != self.parent or not rows:
                self.selected = view.visual = None
                view.top = 0
                view.search = ""
            if (
                rows != self.entries
                or parent != self.parent
                or getattr(self, "old_empty", None) != self.empty
            ):
                view.dirty = True
            self.entries = rows
            self.parent = parent
            self.old_empty = self.empty
            self.due = time.monotonic() + 2
        if self.entries:
            self.selected = self.entries[self.index].sid
        if view.dirty and view.visual is None:
            view.rows.clear()
            if not self.sid:
                view.top = 0
        return max(0, self.due - time.monotonic())

    def handle(self, tabs, key):
        view = tabs.current
        if key in (b"c", b"C", b"o", b"O", b"t", b"\x1bd"):
            return True
        if self.sid:
            if key in (b"\r", b"\n") and self.entries:
                self.open_chat(tabs, self.entries[0])
                return True
            if key in (b"\x1b", b"h") and not view.search:
                tabs.add(Path(tr("子代理")), monitor=Monitor(self.tm))
                return True
            return False
        if key == b"\x1b":
            tabs.channel.hide()
            return True
        if key in (
            b"v",
            b"V",
            b"/",
            b"n",
            b"N",
            b"Y",
            b"y",
            b"d",
            b"u",
            b"\x06",
            b"\x02",
        ):
            return True
        if not self.entries:
            return False
        idx = self.index
        click = re.fullmatch(rb"\x1b\[<0;\d+;(\d+)M", key)
        if click and int(click[1]) >= 4:
            slot = int(click[1]) - 6
            if not 0 <= slot < self.visible:
                return True
            idx = self.first + slot
        elif key in (b"k", b"\x1b[A") or key.startswith(b"\x1b[<64;"):
            idx = max(0, idx - 1)
        elif key in (b"j", b"\x1b[B") or key.startswith(b"\x1b[<65;"):
            idx = min(len(self.entries) - 1, idx + 1)
        elif key in (b"g", b"\x1b[H"):
            idx = 0
        elif key in (b"G", b"\x1b[F"):
            idx = len(self.entries) - 1
        elif key not in (b"\r", b"\n", b" ", b"l", b"\x1b[C"):
            return False
        entry = self.entries[idx]
        self.selected = entry.sid
        view.dirty = True
        view.notice = ""
        if click or key in (b"\r", b"\n"):
            self.open_chat(tabs, entry)
        elif key in (b" ", b"l", b"\x1b[C"):
            tabs.add(Path(entry.name), monitor=Monitor(self.tm, entry.sid))
        return True

    def open_chat(self, tabs, entry):
        try:
            title = self.thread_title()
            _, parent, children = family(self.home, title)
            if parent != self.parent or not any(
                row[0] == entry.sid for row in children
            ):
                raise ValueError("session changed")
            sid, cwd, _, _ = source.session(self.home, entry.sid)
            if (
                sid != entry.sid
                or self.thread_title() != title
                or not Path(cwd).is_dir()
            ):
                raise ValueError("invalid session")
            tabs.channel.open_agent(sid, cwd)
        except (
            OSError,
            ValueError,
            sqlite3.Error,
            source.Unavailable,
            subprocess.SubprocessError,
        ):
            tabs.current.notice = "无法打开该会话 · Space 查看详情"
            tabs.current.dirty = True
