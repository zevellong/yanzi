"""Read-only launcher indexes. No backend or CLI runs while browsing sessions."""

import curses
import json
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from rich.cells import cell_len, set_cell_size

HOSTS = ("codex", "claude", "agy")
LABELS = ("Codex", "Claude Code", "agy")
ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


class Session(NamedTuple):
    sid: str
    title: str
    cwd: str
    updated: float


def clean(text):
    # User prompts and native titles are untrusted terminal content.
    text = re.sub(
        r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(text or "")
    )
    text = re.sub(r"\b(?:sk-|ghp_|github_pat_)[\w-]{12,}", "••••", text)
    return " ".join(text.split())[:300]


def readonly(file):
    return sqlite3.connect(file.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.2)


def codex():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    dbfile = home / "state_5.sqlite"
    if not dbfile.is_file():
        return
    with closing(readonly(dbfile)) as db:
        cols = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
        # Optional columns vary between CLI releases.
        title = "coalesce(nullif(name,''),title)" if "name" in cols else "title"
        stamp = (
            "coalesce(recency_at,updated_at)" if "recency_at" in cols else "updated_at"
        )
        where = ["archived=0"]
        if "source" in cols:
            where.append("source NOT LIKE '%subagent%'")
        if "thread_source" in cols:
            where.append(
                "coalesce(thread_source,'user') NOT IN ('subagent','tui_side_chat')"
            )
        if "attached_thread_parent_id" in cols:
            where.append("attached_thread_parent_id IS NULL")
        query = (
            f"SELECT id,substr({title},1,400),cwd,{stamp} FROM threads WHERE "
            + " AND ".join(where)
        )
        for sid, title, cwd, stamp in db.execute(query):
            if ID.fullmatch(sid or ""):
                yield Session(sid, clean(title) or sid[:8], cwd or "", stamp or 0)


def records(file, limit, tail=False):
    with file.open("rb") as stream:
        if tail:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - limit))
        for line in stream.read(limit).splitlines():
            if line.startswith(b"{"):
                try:
                    obj = json.loads(line)
                except (UnicodeError, ValueError):
                    continue
                if isinstance(obj, dict):
                    yield obj


def claude():
    home = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    history = home / "history.jsonl"
    index = {}
    if history.is_file():
        for row in records(history, 4 << 20, tail=True):
            sid = row.get("sessionId")
            if isinstance(sid, str) and row.get("project"):
                index.setdefault(sid, (row["project"], row.get("display")))
    # Never walk subagent, tool-output or file-history directories.
    for file in (home / "projects").glob("*/*.jsonl"):
        sid = file.stem
        if not ID.fullmatch(sid) or file.is_symlink() or not file.is_file():
            continue
        cwd, prompt = index.get(sid, ("", ""))
        title = auto = ""
        try:
            info = file.stat()
            if not info.st_size:
                continue
            # Only sample the edges of transcripts, which can be hundreds of MB.
            for tail in [False, True] if info.st_size > 65536 else [False]:
                for r in records(file, 65536, tail):
                    if r.get("isSidechain") or r.get("sessionId", sid) != sid:
                        continue
                    cwd = cwd or r.get("cwd")
                    title = r.get("customTitle") or title
                    auto = r.get("aiTitle") or auto
                    if not prompt and r.get("type") == "user" and not r.get("isMeta"):
                        msg = r.get("message")
                        body = msg.get("content") if isinstance(msg, dict) else ""
                        if isinstance(body, list):
                            body = next(
                                (
                                    b.get("text")
                                    for b in body
                                    if isinstance(b, dict) and b.get("type") == "text"
                                ),
                                "",
                            )
                        if isinstance(body, str) and not body.startswith("<"):
                            prompt = body
            if cwd or title or auto or prompt:
                yield Session(
                    sid,
                    clean(title or auto or prompt) or sid[:8],
                    cwd or "",
                    info.st_mtime,
                )
        except OSError:
            continue


def agy():
    home = Path.home() / ".gemini/antigravity-cli"
    folder = home / "conversations"
    dbfile = home / "conversation_summaries.db"
    meta = {}
    if dbfile.is_file():
        with closing(readonly(dbfile)) as db:
            for sid, title, preview, uris, stamp in db.execute(
                "SELECT conversation_id,title,substr(preview,1,400),workspace_uris,"
                "last_modified_time FROM conversation_summaries "
                "WHERE coalesce(parent_conversation_id,'')=''"
            ):
                cwd = ""
                try:
                    for uri in json.loads(uris or "[]"):
                        url = urlsplit(uri)
                        if url.scheme == "file" and url.netloc in ("", "localhost"):
                            cwd = unquote(url.path)
                            break
                except (ValueError, TypeError, AttributeError):
                    pass
                try:
                    updated = datetime.fromisoformat(stamp).timestamp()
                except (OSError, OverflowError, ValueError, TypeError):
                    updated = 0
                meta[sid] = (clean(title or preview), cwd, updated)
            children = {
                r[0]
                for r in db.execute(
                    "SELECT conversation_id FROM conversation_summaries WHERE parent_conversation_id<>''"
                )
            }
    else:
        children = set()
    # The summaries database retains stale entries after a conversation is removed.
    for file in folder.glob("*.db"):
        sid = file.stem
        if not ID.fullmatch(sid) or sid in children or not file.is_file():
            continue
        title, cwd, updated = meta.get(sid, ("", "", 0))
        yield Session(
            sid, title or sid[:8], cwd, updated if updated > 0 else file.stat().st_mtime
        )


def sessions(host):
    rows = (codex, claude, agy)[HOSTS.index(host)]()
    return sorted(rows, key=lambda r: r.updated, reverse=True)


def state_file():
    return (
        Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
        / "yanzi/last-agent"
    )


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
    if row is None:
        return ["new"] if host in ("codex", "agy") else []
    return {
        "codex": ["resume", row.sid],
        "claude": ["--resume", row.sid],
        "agy": ["--conversation", row.sid],
    }[host]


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


def render(screen, rows, tab, pos, query, filtering, notice, tr, active, accent):
    height, width = screen.getmaxyx()
    screen.erase()

    def put(y, x, text, style=0):
        if 0 <= y < height and x < width - 1:
            try:
                screen.addstr(y, x, fit(text, width - 1 - x).rstrip(), style)
            except curses.error:
                pass

    host = HOSTS[tab]
    page = max(1, height - 8)
    top = max(0, min(pos - page // 2, len(rows) - page))
    selected = rows[pos] if rows else None
    hits = []
    x = 2
    for i, label in enumerate(LABELS):
        tag = " " + label + " "
        put(1, x, tag, active | curses.A_BOLD if i == tab else curses.A_DIM)
        hits.append((x, x + len(tag)))
        x += len(tag) + 2
    if width > 60:
        put(
            1,
            width - 22,
            "yanzi   " + (f"{pos + 1}/{len(rows)}" if rows else "0/0"),
            accent,
        )
    put(2, 2, "─" * max(0, width - 5), curses.A_DIM)
    project = min(32, width // 4) if width >= 70 else 0
    date = 12 if width >= 58 else 0
    label = max(1, width - 9 - project - date)

    def columns(title, cwd, stamp):
        return fit(title, label) + "  " + fit(cwd, project) + " " + fit(stamp, date)

    put(
        3,
        4,
        columns(
            tr("会话", "Session"), tr("项目", "Project"), tr("最近活动", "Updated")
        ),
        accent,
    )
    if not rows:
        put(4, 4, tr("暂无匹配会话   n 新建", "No matching sessions   n New"))
    for i, item in enumerate(rows[top : top + page], top):
        when = (
            time.strftime("%m-%d %H:%M", time.localtime(item.updated))
            if item.updated
            else "—"
        )
        text = columns(item.title, clean(Path(item.cwd).name) or "—", when)
        put(
            4 + i - top,
            1,
            (" › " if i == pos else "   ") + text,
            active | curses.A_BOLD if i == pos else 0,
        )
    if selected:
        put(
            height - 4,
            2,
            tr("会话目录  ", "Session directory  ")
            + short(selected.cwd or os.getcwd())
            + "   ·   "
            + selected.sid[:8],
            accent,
        )
    info = notice or ("" if available(host) else tr("未安装 ", "Missing ") + host)
    put(
        height - 3,
        2,
        ("/ " + query + ("▏" if filtering else ""))
        if filtering or query
        else info
        or (
            tr("当前目录  ", "Current directory  ") + short(os.getcwd())
            if not selected or selected.cwd != os.getcwd()
            else ""
        ),
        accent,
    )
    if notice and (filtering or query):
        put(height - 4, 2, notice, accent)
    put(
        height - 2,
        2,
        tr(
            "←→ Agent   ↑↓ 会话   Enter 继续   n 新建   / 搜索   r 刷新   q 退出",
            "←→ Agent   ↑↓ Session   Enter Resume   n New   / Find   r Refresh   q Quit",
        ),
    )
    screen.refresh()
    return page, top, hits


def picker(screen, start, en, theme):
    def tr(zh, english):
        return english if en else zh

    curses.set_escdelay(65)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    curses.mouseinterval(60)
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    active, accent = curses.A_REVERSE, curses.A_BOLD
    if curses.has_colors() and curses.COLORS >= 256:
        try:
            curses.use_default_colors()
            curses.init_pair(1, theme.fg, theme.bg)
            curses.init_pair(2, theme.accent, -1)
            active, accent = curses.color_pair(1), curses.color_pair(2) | curses.A_BOLD
        except curses.error:
            pass

    tab = HOSTS.index(start)
    cache, positions = {}, [0, 0, 0]
    query, filtering, notice = "", False, ""
    while True:
        host = HOSTS[tab]
        if host not in cache:
            try:
                cache[host] = sessions(host)
            except (OSError, sqlite3.Error, TypeError, ValueError):
                cache[host] = []
                notice = tr("读取会话失败 · r 重试", "Cannot read sessions · r retry")
        rows = [
            r
            for r in cache[host]
            if query.casefold() in f"{r.title} {r.cwd} {r.sid}".casefold()
        ]
        pos = positions[tab] = min(positions[tab], max(0, len(rows) - 1))
        page, top, hits = render(
            screen, rows, tab, pos, query, filtering, notice, tr, active, accent
        )
        key = screen.get_wch()
        if key == "\x1b":
            # Some terminals send CSI arrows even with application keypad enabled.
            screen.nodelay(True)
            try:
                if screen.get_wch() in ("[", "O"):
                    key = {
                        "A": curses.KEY_UP,
                        "B": curses.KEY_DOWN,
                        "C": curses.KEY_RIGHT,
                        "D": curses.KEY_LEFT,
                    }.get(screen.get_wch(), key)
            except curses.error:
                pass
            finally:
                screen.nodelay(False)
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
                tab = next((i for i, (lo, hi) in enumerate(hits) if lo <= x < hi), tab)
                filtering = False
                continue
            elif 4 <= y < 4 + min(page, len(rows)):
                positions[tab] = top + y - 4
                filtering = False
                key = "\n"
            else:
                continue
        if filtering:
            if key in ("\n", "\r", curses.KEY_ENTER, curses.KEY_DOWN, curses.KEY_UP):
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
            else:
                return
        elif key in ("h", "l", curses.KEY_LEFT, curses.KEY_RIGHT):
            tab = (tab + (-1 if key in ("h", curses.KEY_LEFT) else 1)) % len(HOSTS)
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
        elif key == "r":
            cache.pop(host, None)
        elif key in ("n", "\n", "\r", curses.KEY_ENTER):
            if not available(host):
                notice = tr("未安装 ", "Missing ") + host
                continue
            if not rows and key != "n":
                continue
            row = None if key == "n" else rows[positions[tab]]
            if (
                row
                and row.cwd
                and (not os.path.isabs(row.cwd) or not os.path.isdir(row.cwd))
            ):
                notice = tr(
                    "原目录不可用，按 n 在当前目录新建",
                    "Directory unavailable. Press n to start here",
                )
                continue
            return host, arguments(host, row), row.cwd if row else ""


def choose(opts, prefs):
    try:
        return curses.wrapper(
            picker,
            preferred(opts),
            prefs["language"](opts) == "en",
            prefs["themes"]["theme"](opts),
        )
    except KeyboardInterrupt:
        return None
