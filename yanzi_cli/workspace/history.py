"""Read-only turn history with an optional in-memory prompt editor."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import tty
from contextlib import closing
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from typing import ClassVar, NamedTuple

from markdown_it import MarkdownIt
from rich.cells import cell_len, set_cell_size
from rich.console import Console
from rich.markdown import Heading, Markdown
from rich.text import Text
from rich.theme import Theme

from yanzi_cli.workspace.scope import MAIN

LAB = Path(__file__).resolve().parent
from yanzi_cli.workspace import answer, control, web

km = control.km
from yanzi_cli.workspace import visual

en = os.getenv("YANZI_LANG") == "en"


def clean(text):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", text)


def paginated(home, sid):
    # Include follow-up user messages from the same turn. Ignore tool output,
    # commentary, and unfinished or interrupted assistant messages.
    with closing(answer.readonly(home / "thread_history_1.sqlite")) as db:
        rows = db.execute(
            """
            SELECT t.turn_id,i.item_type,i.item_json
            FROM thread_turns t JOIN thread_items i
              ON t.thread_id=i.thread_id AND t.turn_id=i.turn_id
            WHERE t.thread_id=? AND (i.item_type='userMessage' OR
              (t.status='completed' AND i.item_type='agentMessage'
               AND i.item_id=t.final_agent_item_id))
            ORDER BY t.rollout_ordinal, i.rollout_ordinal
        """,
            (sid,),
        )
        turns = {}
        for turn, kind, raw in rows:
            prompts, _ = turns.setdefault(turn, ([], ""))
            item = json.loads(raw)
            if kind == "userMessage":
                prompts.extend(
                    part.get("text", "")
                    for part in item.get("content", [])
                    if part.get("type") == "text"
                )
            elif item.get("phase") in (None, "final_answer"):
                turns[turn] = prompts, item.get("text") or ""
    for prompts, reply in turns.values():
        yield "\n\n".join(prompts), reply


def legacy(events):
    prompts, pending, running = [], "", False
    for event in events:
        kind = event.get("type")
        if kind == "task_started":
            if prompts:
                yield "\n\n".join(prompts), ""
            prompts, pending, running = [], "", True
        elif kind == "user_message":
            prompts.append(event.get("message") or "")
        elif kind == "agent_message" and event.get("phase") in (None, "final_answer"):
            pending = event.get("message") or ""
            if not running and pending:
                yield "\n\n".join(prompts), pending
                prompts, pending = [], ""
        elif kind in ("task_complete", "turn_aborted"):
            reply = (
                (event.get("last_agent_message") or pending)
                if kind == "task_complete"
                else ""
            )
            if prompts or running and reply:
                yield "\n\n".join(prompts), reply
            prompts, pending, running = [], "", False
    if prompts:
        yield "\n\n".join(prompts), ""


def read_turns():
    title = control.fmt("#{pane_title}")
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    sid, _, mode, rollout = answer.session(home, title)
    if mode == "paginated":
        records = paginated(home, sid)
    elif mode == "legacy" and rollout:
        records = legacy(answer.legacy_events(home, sid, rollout))
    else:
        return []
    turns = [(clean(p), clean(a)) for p, a in records if p.strip() or a.strip()]
    return turns if title == control.fmt("#{pane_title}") else []


def sections(reply):
    fence = None
    for i, line in enumerate(reply.split("\n")):
        mark = answer.FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line[mark.end() :].strip():
                fence = None
        elif mark:
            fence = mark[1]
        elif re.match(r"^ {0,3}#{1,6}[ \t]+\S", line):
            yield i, line.strip()


class Anchor(NamedTuple):
    name: str
    start: int
    end: int
    text: str


def blocks(reply):
    """Source lines are half-open. Parse only the answer being read."""
    rows = reply.split("\n")
    tokens = MarkdownIt("commonmark").enable("table").parse(reply)
    titles = [t.map[0] for t in tokens if t.type == "heading_open" and t.level == 0]
    ends = dict(zip(titles, titles[1:] + [len(rows)]))
    for token in tokens:
        if not token.map or token.level:
            continue
        a, b = token.map
        if token.type in ("fence", "code_block"):
            if token.content.strip():
                yield Anchor(
                    "Code" if en else "代码块", a, b, token.content.removesuffix("\n")
                )
            continue
        if token.type == "heading_open":
            label = "Section" if en else "章节"
            b = ends[a]
        elif token.type == "blockquote_open":
            label = "Quote" if en else "引用"
        elif token.type == "table_open":
            label = "Table" if en else "表格"
        else:
            continue
        yield Anchor(label, a, b, "\n".join(rows[a:b]).rstrip("\n"))


class LeftHeading(Heading):
    LEVEL_ALIGN: ClassVar = {f"h{i}": "left" for i in range(1, 7)}


class Response(Markdown):
    elements: ClassVar = {**Markdown.elements, "heading_open": LeftHeading}


class Row(NamedTuple):
    plain: str
    styled: str


def layout(text, width, accent, *, prompt=False, client_links=False):
    """Render by top-level block, mapping Markdown source lines to screen rows.
    Keep source for copying. Rebuild only validated SSH web links.
    """
    console = Console(
        width=width,
        force_terminal=True,
        color_system="truecolor",
        emoji=False,
        markup=False,
        highlight=False,
        theme=Theme({f"markdown.h{i}": f"bold color({accent})" for i in range(1, 7)}),
    )
    if prompt:
        return [
            Row(line.plain, line.plain)
            for line in Text(text.expandtabs(4)).wrap(console, width, overflow="fold")
        ], []
    document = Response(text, hyperlinks=True, code_theme="ansi_dark")
    tokens = document.parsed
    for token in tokens:
        for child in token.children or ():
            if child.type == "softbreak":
                child.type = "hardbreak"
    starts = [
        i for i, t in enumerate(tokens) if t.level == 0 and t.map and t.nesting >= 0
    ]
    rows, offsets = [], [0] * (len(text.splitlines()) + 2)
    for i, stop in zip(starts, starts[1:] + [len(tokens)]):
        token = tokens[i]
        a, b = token.map
        if rows and rows[-1].plain.strip():
            rows.append(Row("", ""))
        first = len(rows)
        document.parsed = tokens[i:stop]
        for segments in console.render_lines(
            document, options=console.options.update(width=width), pad=False
        ):
            plain, styled = [], []
            for part, style, control_code in segments:
                if control_code:
                    continue
                part = clean(part)
                plain.append(part)
                # Do not replay Rich's raw hyperlinks. Only attach a checked
                # HTTP(S) destination to the visible label on the SSH client.
                uri = style.link if style else None
                if uri:
                    style = style.update_link(None)
                piece = style.render(part) if style else part
                if client_links and uri and web.valid_url(uri):
                    piece = f"\033]8;;{uri}\033\\{piece}\033]8;;\033\\"
                styled.append(piece)
            line = "".join(plain)
            if len(rows) == first and not line.strip():
                continue
            rows.append(Row(line, "".join(styled)))
        while len(rows) > first and not rows[-1].plain.strip():
            rows.pop()
        for j in range(a, b):
            offsets[j] = first
        next_line = tokens[stop].map[0] if stop < len(tokens) else len(offsets) - 1
        for j in range(b, next_line + 1):
            offsets[j] = len(rows)
    return rows or [Row("", "")], offsets


def paint(color, value, width):
    if isinstance(value, Row):
        if not color and cell_len(value.plain) <= width:
            return value.styled + "\033[0m" + " " * (width - cell_len(value.plain))
        value = value.plain
    return color + set_cell_size(value, width) + "\033[0m"


class Pointer:
    """Keep a press tied to its original rendered row, including across scrolls."""

    def __init__(self):
        self.press = self.mark = self.cursor = None
        self.moved = False

    def event(self, button, x, y, up, rows, top, size):
        body = 2 <= y <= size + 1
        row = top + y - 2
        if button == 0 and not up:
            self.press = (x, y, top)
            self.moved = False
            if body:
                self.mark = self.cursor = None
                if row < len(rows):
                    self.cursor = (row, x)
                return "point"
            return
        if not self.press or button not in (0, 32):
            return
        sx, sy, origin = self.press
        if up:
            self.press = None
        changed = (sx, sy, origin) != (x, y, top)
        self.moved |= changed
        if not self.moved:
            return "click" if up else None
        first = origin + sy - 2
        if not (2 <= sy <= size + 1 and first < len(rows)):
            return
        if not changed:
            self.mark = None
            return
        self.cursor = None
        if self.mark is None:
            mark = self.mark = visual.Selection([r.plain for r in rows], first)
            mark.dragged = True
            mark.point(first, sx - 1)
            mark.anchor = mark.row, mark.col
        self.mark.point(min(top + size - 1, max(top, row)), x - 1)
        if up:
            if self.mark.text().strip():
                return "copy"
            self.mark = None


def reading_key(keys, key, copyable):
    """Share Preview's bindings. Query text is handled before this translation."""
    if key in ("Escape", "Enter", "Space") or (
        key == "J" and key not in keys["preview"]
    ):
        return key
    if copyable and keys["visual"].get(key) == "copy.text":
        return "y"
    action = keys["preview"].get(key)
    if not action and key == "g":
        action = keys["preview"].get("gg")
    if action in (
        "focus.output",
        "focus.switch",
        "tab.1",
        "tab.2",
        "tab.3",
        "tab.4",
        "tab.more",
    ):
        return action
    if action is None:
        return "Ctrl+c" if key == "Ctrl+c" else ""
    return {
        "move.first": "g",
        "move.left": "Left",
        "move.right": "Right",
        "move.down": "Down",
        "move.up": "Up",
    }.get(action, km.CANONICAL.get(action, ""))


def composer_state(title, *, preview):
    """A dim transcript can hide a real draft. Always verify again in Insert."""
    state = control.fmt(
        "#{window_active}|#{pane_current_command}|#{pane_active}|#{pane_in_mode}|"
        "#{bracket_paste_flag}|#{E:@native_side}|#{cursor_flag}|#{@preview}|#{pane_title}"
    )
    prefix = "1|codex|1|0|1|0|"
    visible = state == prefix + ("1|1|" if preview else "1||") + title
    if not visible:
        # Only a verified pager can be closed safely. A visible empty
        # composer is valid even when Side was opened without the pager.
        if not (preview and state == prefix + "0|1|" + title
                and control.fmt("#{E:@transcript}") == "1"):
            return "unavailable"
    from yanzi_cli.workspace import hints
    raw = control.tm("capturep", "-peN", "-t", MAIN)
    lines = [line.rstrip() for line, _ in hints.parse(raw)]
    box = hints.composer(lines, raw)
    if len(box) < 3 or not lines[box.start + 1].startswith("›"):
        return "unavailable"
    if visible:
        x, y = control.fmt("#{cursor_x}:#{cursor_y}").split(":")
        if y != str(box.start + 1):
            return "unavailable"
        if x != "2":
            return "draft"
    body = raw.split("\n")[box.start + 1:box.stop - 1]
    body[0] = body[0].partition("›")[2]
    return "empty" if placeholder_only(body) else "draft"


def placeholder_only(rows):
    """Wrapped placeholders can inherit dim from the preceding terminal row."""
    dim = False
    for line in rows:
        for token in re.split(r"(\x1b\[[0-9;]*m)", line):
            if not token.startswith("\x1b["):
                if token.strip() and not dim:
                    return False
                continue
            codes = iter(token[2:-1].split(";"))
            for code in codes:
                if code in ("", "0", "22"):
                    dim = False
                elif code == "2":
                    dim = True
                elif code in ("38", "48", "58"):
                    # RGB's 2 is a color mode, never a dim instruction.
                    mode = next(codes, None)
                    if mode not in ("2", "5"):
                        return False
                    for _ in range(3 if mode == "2" else 1):
                        next(codes, None)
    return True


def edit_prompt(text, title):
    """Paste plain text through tmux's private buffer. Never issue Enter."""
    if not text.strip() or not title:
        return "unavailable"
    state = composer_state(title, preview=True)
    if state != "empty":
        return state
    control.focus("mode.insert")
    control.await_flag("#{cursor_flag}")
    tm = control.tm
    state = composer_state(title, preview=False)
    if state != "empty":
        if state == "draft":
            control.preview_mode(restore=False)
        return state
    name = "yanzi-prompt-" + str(os.getpid())
    try:
        subprocess.run(
            ["tmux", "-S", os.environ["YANZI_SOCKET"], "load-buffer", "-b", name, "-"],
            input=clean(text).encode(), check=True, timeout=3,
        )
        state = composer_state(title, preview=False)
        if state == "empty":
            ok = tm("if-shell", "-t", MAIN, "-F",
                    "#{==:#{window_active}#{pane_active}#{pane_in_mode}#{bracket_paste_flag}"
                    "#{cursor_flag}#{E:@native_side}#{@preview}#{pane_current_command},110110codex}",
                    f"paste-buffer -t {MAIN} -r -p -b {name} ; display -p pasted")
            if ok == "pasted":
                return "filled"
    finally:
        tm("delete-buffer", "-b", name)
    if state == "draft":
        control.preview_mode(restore=False)
        return "draft"
    return "unavailable"


def browse(turns, error="", outline=False, title_id=None):
    from yanzi_cli.workspace import settings
    theme = settings.themes.theme(settings.load())
    keys = km.current()
    aliases = dict(km.reading_aliases(keys["preview"]))

    def label(action, scope="preview"):
        return next((key for key, value in keys[scope].items() if value == action), "")

    select_hint = label("move.down") + "/" + label("move.up")
    turn_hint = label("move.left") + "/" + label("move.right")
    copy_hint = label("copy.text", "visual") or "Enter"
    list_hint = label("history.open")
    search_hint = label("search.open")
    stream = km.events()
    entries = []
    for n in reversed(range(len(turns))):
        prompt, reply = turns[n]
        if outline:
            entries.extend(
                (n, line, label, label.casefold()) for line, label in sections(reply)
            )
        else:
            entries.append((n, 0, prompt or reply, (prompt + "\n" + reply).casefold()))
    query, editing = "", False
    pos = top = 0
    detail = None  # 0 prompt, 1 answer
    direct = False
    if not outline:
        for i, (n, *_) in enumerate(entries):
            if turns[n][1].strip():
                pos, detail, direct = i, 1, True
                break
    block, parsed, notice = None, None, ""
    cache = highlight = None
    missing = "(no completed answer)" if en else "（尚无已完成的回答）"
    title = "Turn history" if en else "问答历史"
    if outline:
        title = "Headings" if en else "章节目录"
    from yanzi_cli.workspace.compose import Draft
    draft = None
    pointer = Pointer()
    previous, geometry, last_query = [], None, None
    last_cursor = None
    start, wrapped = 0, []
    tty.setraw(0)
    print("\033[?2004h\033[?1002h\033[?1006h\033[?25l", end="")
    while True:
        width, height = os.get_terminal_size()
        width, size = max(1, width - 1), max(1, height - 2)
        if geometry != (width, size):
            geometry, previous, pointer = (width, size), [], Pointer()
        if query != last_query:
            last_query, start = query, 0
            terms = query.casefold().split()
            found = [e for e in entries if all(t in e[3] for t in terms)]
            if len(terms) > 1:
                phrase = query.strip().casefold()
                found.sort(key=lambda entry: phrase not in entry[3])
        pos = min(max(0, pos), max(0, len(found) - 1))
        lines, buttons = [], []
        body_width = max(1, width - 2)
        if detail is None:
            start = max(0, pos - size + 1, min(start, pos, len(found) - size))
            heading = f" {title}  {len(found)}/{len(entries)}"
            if query or editing:
                heading += "  / " + query + ("▏" if editing else "")
            for i, (n, _, label, _) in enumerate(found[start : start + size], start):
                label = " ".join(label[: width * 3].split())
                lines.append(
                    (
                        theme.selected if i == pos else "",
                        f"{'❯' if i == pos else ' '} {n + 1:>3}  {label}",
                    )
                )
            if not found:
                empty = (
                    ("No headings" if en else "没有匹配的章节")
                    if outline
                    else ("No matching turns" if en else "没有匹配的问答")
                )
                lines.append((theme.dim, error or empty))
            footer = (
                " ↑↓  Enter Answer   J Jump   G End   p Prompt   / Search   Esc Close"
                if en
                else " ↑↓  Enter 回答开头   J 定位   G 末尾   p 提示词   / 搜索   Esc 关闭"
            )
            if outline:
                footer = (
                    " ↑↓  Enter Heading   J Jump   / Search   Esc Close"
                    if en
                    else " ↑↓  Enter 章节   J 定位   / 搜索标题   Esc 关闭"
                )
            if editing:
                footer = (
                    " ↑↓  Enter Open  Esc Cancel"
                    if en
                    else " ↑↓  Enter 打开  Esc 取消搜索"
                )
        else:
            n, line_no, _, _ = found[pos]
            if parsed != n:
                anchors = list(blocks(turns[n][1])) if not outline else []
                parsed = n
            if cache != (n, detail, width):
                text = turns[n][detail] or (missing if detail else "—")
                wrapped, offsets = layout(
                    text,
                    body_width,
                    theme.accent,
                    prompt=not detail,
                    client_links=web.client_web(),
                )
                cache = (n, detail, width)
            limit = max(0, len(wrapped) - size)
            active = anchors[block] if block is not None else None
            if top == "heading":
                top = offsets[line_no]
                highlight = top
            if top == "block":
                top = max(0, offsets[active.start] - 1)
            selected = (
                range(offsets[active.start], offsets[active.end]) if active else ()
            )
            top = limit if top == "end" else min(max(top, 0), limit)
            name = (("Prompt", "Answer") if en else ("提示词", "回答"))[detail]
            if active:
                name = active.name
            elif detail and not outline:
                name = "Whole answer" if en else "完整回答"
            if pointer.mark:
                name = "Selection" if en else "选区"
            # Keep question and answer on the same left margin as Output.
            # Only the two-cell gutter changes on a block jump.
            question = " ".join(turns[n][0][: width * 3].split())
            counter = (
                f" {n + 1}/{len(turns)} "
                if not outline
                else f" {pos + 1}/{len(found)} "
            )
            room = max(0, width - cell_len(counter) - 13)
            if cell_len(question) > room:
                question = set_cell_size(question, max(0, room - 1)) + "…"
            heading = "› " + set_cell_size(question, room)
            for key, item in (
                ("p", "  "),
                ("[", " ‹ "),
                ("list", counter),
                ("]", " › "),
                ("q", " ×"),
            ):
                left = 1 if key == "p" else cell_len(heading) + 1
                heading += item
                buttons.append((1, left, cell_len(heading) + 1, key))
            for i, row in enumerate(wrapped[top : top + size], top):
                marked = pointer.mark.paint(i) if pointer.mark else None
                glyph = (
                    "▎ "
                    if i in selected or i == highlight
                    else "• "
                    if not i and detail
                    else "  "
                )
                gutter = theme.label + glyph + "\033[0m"
                lines.append(
                    ("", Row(glyph + row.plain, gutter + (marked or row.styled)))
                )
            footer = ""
            tools = [
                ("J", "J Jump" if en else "J 定位"),
                ("input", "i Write" if en else "i 写提问") if not outline else ("input", "i Input" if en else "i 输入"),
                ("edit", "e Edit prompt" if en else "e 编辑提问"),
                (
                    "Enter",
                    f"{copy_hint} Copy {name}" if en else f"{copy_hint} 复制{name}",
                ),
                ("list", f"{list_hint} List" if en else f"{list_hint} 列表"),
                ("/", f"{search_hint} Find" if en else f"{search_hint} 搜索"),
                ("q", "q Return" if en else "q 原位"),
                ("", f"{turn_hint} Turns" if en else f"{turn_hint} 换轮"),
                ("", f"{select_hint} Blocks" if en else f"{select_hint} 选块"),
                ("g", "g Start" if en else "g 开头"),
                ("G", "G End" if en else "G 末尾"),
            ]
            for key, item in tools:
                if outline and (not key or key == "edit" or key == "Enter" and not pointer.mark):
                    continue
                if outline and key == "list":
                    item = "Esc Headings" if en else "Esc 目录"
                if cell_len(footer + item) + 2 > width:
                    break
                left = cell_len(footer) + 2
                footer += " " + item + " "
                if key:
                    buttons.append((size + 2, left, cell_len(footer) + 1, key))
        message = notice
        if notice:
            buttons = [b for b in buttons if b[0] == 1]
            footer = " " + notice
            notice = ""
        lines.extend([("", "")] * (size - len(lines)))
        if detail is not None and not outline:
            # Keep the same body coordinates for selection and put the prompt
            # on the bottom row, like the native composer.
            buttons = [(size + 3 - y, a, b, k) for y, a, b, k in buttons]
            frame = [(theme.dim, footer), *lines, (theme.label, heading)]
        else:
            frame = [(theme.label, heading), *lines, (theme.dim, footer)]
        composing = draft is not None and draft.active
        if composing:
            line, column = draft.line(width)
            frame[-1] = (theme.label, line)
            frame[0] = (theme.dim, " " + (message or (
                "Enter → Codex   Esc Read   Ctrl+J Newline   Ctrl+Y Copy   Ctrl+C Discard" if en
                else "Enter 放入 Codex   Esc 阅读   Ctrl+J 换行   Ctrl+Y 复制   Ctrl+C 放弃"
            )))
        elif draft is not None:
            buttons = [b for b in buttons if b[0] != height]
            buttons.append((height, 1, width + 1, "input"))
            frame[-1] = (theme.label, (" i Resume draft · " if en else " i 继续草稿 · ") +
                         draft.text.replace("\n", "↵"))
        # A mouse motion normally changes only the two ends of the range.
        updates = [
            f"\033[{i + 1};1H" + paint(*line, width)
            for i, line in enumerate(frame[:height])
            if i >= len(previous) or previous[i] != line
        ]
        cursor = None
        if composing:
            cursor = f"\033[{height};{column}H\033[?25h"
        elif detail is not None and pointer.cursor:
            row, x = pointer.cursor
            if top <= row < top + size:
                cursor = f"\033[{row - top + 2};{x + 2}H\033[?25h"
        if updates or cursor != last_cursor:
            print("".join(updates) + (cursor or "\033[?25l"), end="", flush=True)
        last_cursor = cursor
        previous = frame
        raw = next(stream, b"")
        if not raw:
            return
        key = km.key_name(raw)
        if raw == b"\x1b[200~":
            data = bytearray()
            for part in stream:
                if part == b"\x1b[201~":
                    break
                data.extend(part)
            value = data.decode(errors="replace")
            if composing:
                draft.insert(value)
            elif editing:
                query = (query + clean(value).replace("\n", " "))[:128]
                pos = 0
            continue
        to_input = keys["global"].get(key) in ("mode.insert", "mode.toggle")
        if composing and not raw.startswith(b"\x1b[<"):
            if raw == b"\x03" or (key == "Escape" and not draft.text):
                draft = None
            elif key == "Escape":
                draft.active = False
            elif raw == b"\x19" and draft.text:
                notice = visual.copy(draft.text)
                if en:
                    notice = "Copy failed" if notice == "复制失败" else "Copied to tmux"
            elif raw == b"\r" or to_input:
                if not draft.text.strip():
                    if to_input:
                        control.focus("mode.insert")
                        return
                elif edit_prompt(draft.text, title_id) == "filled":
                    return
                else:
                    notice = ("Codex input unavailable · Ctrl+Y Copy draft" if en
                              else "无法确认 Codex 输入框为空，已保留草稿 · Ctrl+Y 复制")
            else:
                draft.handle(raw)
            continue
        if to_input:
            if draft is not None:
                draft.active = True
                continue
            control.focus("mode.insert")
            return
        if match := re.fullmatch(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])", raw):
            button, x, y = map(int, match.groups()[:3])
            up = match[4] == b"m"
            if button in (64, 65) and not up:
                step = -3 if button == 64 else 3
                if detail is None:
                    pointer.press = None
                    start = max(0, min(start + step, len(found) - size))
                    pos = max(start, min(start + size - 1, pos + step))
                else:
                    top = min(limit, max(0, top + step))
                    if pointer.press:
                        pointer.event(32, max(1, x - 2), y, False, wrapped, top, size)
                continue
            if composing:
                if y == height and button == 0 and not up:
                    draft.click(x)
                continue
            action = pointer.event(
                button,
                max(1, x - 2) if 2 <= y <= size + 1 else x,
                y,
                up,
                wrapped if detail is not None else [],
                top,
                size,
            )
            if action == "point":
                block = highlight = None
                continue
            if action == "copy":
                key = "Enter"
            elif action != "click":
                continue
            elif detail is None and 2 <= y <= size + 1 and start + y - 2 < len(found):
                pos, key = start + y - 2, "Enter"
            elif detail is not None and y in (1, size + 2):
                key = next((k for r, a, b, k in buttons if r == y and a <= x < b), "")
                if key == "input":
                    key = "i"
            else:
                continue
        elif raw.startswith(b"\x1b[<"):
            continue
        elif not editing:
            pointer.press = None
            if not key:
                key = aliases.get(raw.decode(errors="ignore"), "")
            if key == "e" and keys["preview"].get(key) in (None, "view.ask"):
                key = "edit"
            else:
                key = reading_key(
                    keys, key, detail is not None and (not outline or pointer.mark)
                )
        if draft is not None and not editing and (
            key in ("q", "J", "Ctrl+c", "edit") or key.startswith(("focus.", "tab."))
            or (key == "Escape" and not pointer.mark and (detail is None or direct))
        ):
            notice = "Draft · i Resume · Ctrl+C in editor to discard" if en else "草稿未提交 · i 继续 · 编辑时 Ctrl+C 放弃"
            continue
        if key.startswith(("focus.", "tab.")) and not editing:
            control.focus(key)
            return
        if key in ("i", "edit") and not editing:
            if draft is not None:
                draft.active = True
            elif outline or detail is None:
                control.focus("mode.insert")
                return
            else:
                draft = Draft(turns[n][0] if key == "edit" else "")
            pointer = Pointer()
            continue
        if key == "J" and found and not editing and title_id:
            target, line, *_ = found[pos]
            part = detail if detail is not None else int(bool(turns[target][1]))
            fragment = None
            if part and outline and (detail is None or highlight is not None):
                fragment = turns[target][1].split("\n")[line]
            elif part and detail and active:
                fragment = active.text
            elif part and detail and (pointer.cursor or top):
                at = pointer.cursor[0] if pointer.cursor else top
                fragment = next(
                    (r.plain for r in wrapped[at:] if r.plain.strip()), None
                )
            from yanzi_cli.workspace import navigation
            print(
                f"\033[{height};1H"
                + paint(theme.dim, " Locating…" if en else " 正在定位…", width),
                end="",
                flush=True,
            )
            previous = []
            if navigation.locate(title_id, turns, target, part, fragment):
                return
            notice = (
                "No unique position in Output"
                if en
                else "未能在 Output 唯一定位，请选择更具体的内容"
            )
            continue
        if key == "Escape" and pointer.mark:
            pointer.mark = None
            continue
        if key and key not in ("y", "Enter", "u", "d", "Space"):
            pointer.mark = pointer.cursor = None
        if key == "Ctrl+c":
            if draft is not None:
                query, editing, pos = "", False, 0
                draft.active = True
                continue
            return
        if key == "Escape":
            if editing:
                query, editing, pos = "", False, 0
            elif detail is not None and not direct:
                detail, block, highlight = None, None, None
            else:
                return
        elif key == "list" or (detail is not None and not outline and key == "a"):
            detail, direct, block, highlight = None, False, None, None
        elif (
            detail is not None
            and (not outline or pointer.mark)
            and key in ("Enter", "y")
        ):
            payload = (
                pointer.mark.text()
                if pointer.mark
                else active.text
                if active
                else turns[n][detail]
            )
            if payload:
                result = visual.copy(payload)
                notice = (
                    result
                    if not en
                    else ("Copy failed" if result == "复制失败" else "Copied to tmux")
                )
        elif (
            detail is not None
            and not outline
            and not match
            and key in ("Up", "Down", "k", "j")
        ):
            # Prompt -> individual answer blocks -> whole answer.
            index = -1 if not detail else (block if active else len(anchors))
            index += 1 if key in ("Down", "j") else -1
            if index < -1 or index > len(anchors):
                continue
            block = index if 0 <= index < len(anchors) else None
            detail, top = int(index != -1), ("block" if block is not None else 0)
        elif key in ("Up", "Down"):
            step = 1 if key == "Down" else -1
            if detail is None:
                pos += step
            else:
                top += step
        elif editing and key != "Enter":
            if key == "Backspace":
                query = query[:-1]
            elif (char := raw.decode(errors="ignore")).isprintable() and len(
                query
            ) < 128:
                query += char
            pos = 0
        elif key == "q":
            return
        elif key == "/":
            detail, editing, pos, query = None, True, 0, ""
            direct, block, highlight = False, None, None
        elif key in ("u", "d", "Space"):
            delta = {
                "u": -max(1, size // 2),
                "d": max(1, size // 2),
                "Space": size,
            }[key]
            if detail is None:
                pos += delta
            else:
                top += delta
        elif found and key in ("Enter", "g", "G", "p", "[", "]", "Left", "Right"):
            key = {"Left": "[", "Right": "]"}.get(key, key)
            block = None
            if key in ("[", "]"):
                pos += (1 if key == "[" else -1) * (-1 if outline else 1)
                pos = min(max(0, pos), len(found) - 1)
            detail, top, editing = int(key != "p"), ("end" if key == "G" else 0), False
            highlight = None
            if outline and key in ("Enter", "[", "]"):
                top = "heading"
            if key != "p" and not turns[found[pos][0]][1]:
                detail = 0


if __name__ == "__main__":
    initial_title = None
    try:
        initial_title = control.fmt("#{pane_title}")
        turns = read_turns()
        if initial_title != control.fmt("#{pane_title}"):
            turns = []
    except (
        answer.Unavailable,
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ):
        turns = []
    browse(
        turns,
        ""
        if turns
        else ("No local history available" if en else "当前会话暂无可读的本地记录"),
        outline="history.sections" in sys.argv,
        title_id=initial_title,
    )
