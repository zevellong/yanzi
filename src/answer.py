"""Open one local Codex answer. No transcript capture, clipboard or model calls."""

import hashlib
import json
import os
import re
import runpy
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import UUID


class Unavailable(Exception):
    pass


def readonly(file):
    return sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=0.5)


def session(home, title):
    # The TUI truncates long terminal title components to 29 characters + "...".
    # Resolve a unique prefix, never guess by directory, mtime or recency.
    prefix = title.removesuffix("...").removesuffix("…")
    if not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{5,12}", prefix
    ):
        raise Unavailable("无法确认当前 Codex 会话，请重新打开 yanzi")
    with closing(readonly(home / "state_5.sqlite")) as db:
        rows = db.execute(
            "SELECT id,cwd,history_mode,rollout_path FROM threads WHERE id GLOB ? LIMIT 2",
            (prefix + "*",),
        ).fetchall()
    if len(rows) != 1 or str(UUID(rows[0][0])) != rows[0][0]:
        raise Unavailable("没有唯一匹配的本地会话")
    return rows[0]


def legacy_events(home, sid, rollout, *, links_only=False):
    path = Path(rollout).resolve()
    if not path.is_relative_to(
        (home / "sessions").resolve()
    ) or not path.name.endswith(f"-{sid}.jsonl"):
        raise Unavailable("会话文件路径不匹配")
    with path.open("rb") as f:
        if json.loads(f.readline())["payload"].get("id") != sid:
            raise Unavailable("会话文件 ID 不匹配")
        for line in f:
            if links_only and b"](" not in line:
                continue
            if line.endswith(b"\n") and b'"event_msg"' in line[:150]:
                rec = json.loads(line)
                if rec.get("type") == "event_msg":
                    yield rec["payload"]


def linked_messages(home, sid, mode, rollout):
    """Only assistant Markdown for the verified thread, never prompts or tools."""
    if mode == "paginated":
        with closing(readonly(home / "thread_history_1.sqlite")) as db:
            rows = db.execute(
                "SELECT item_json FROM thread_items WHERE thread_id=? "
                "AND item_type='agentMessage' AND instr(item_json, '](')>0",
                (sid,),
            )
            for (raw,) in rows:
                yield json.loads(raw).get("text") or ""
    elif mode == "legacy" and rollout:
        for event in legacy_events(home, sid, rollout, links_only=True):
            if event.get("type") == "agent_message":
                yield event.get("message") or ""
            elif event.get("type") == "task_complete":
                yield event.get("last_agent_message") or ""


def recent_answer(home, sid, mode, rollout):
    if mode == "paginated":
        with closing(readonly(home / "thread_history_1.sqlite")) as db:
            # Join the final item by turn, so partial streams, tool output and
            # aborted turns cannot replace the last completed response.
            rows = db.execute(
                """
                SELECT i.item_json FROM thread_turns t JOIN thread_items i
                ON i.thread_id=t.thread_id AND i.turn_id=t.turn_id
                AND i.item_id=t.final_agent_item_id
                WHERE t.thread_id=? AND t.status='completed' AND i.item_type='agentMessage'
                ORDER BY t.rollout_ordinal DESC
            """,
                (sid,),
            )
            for (raw,) in rows:
                item = json.loads(raw)
                if (
                    item.get("phase") in ("final_answer", None)
                    and (item.get("text") or "").strip()
                ):
                    return item["text"]
    elif mode == "legacy" and rollout:
        # Older JSONL histories only have task and message events.
        last = None
        running = False
        pending = None
        for payload in legacy_events(home, sid, rollout):
            kind = payload.get("type")
            if kind == "task_started":
                running = True
                pending = None
            elif kind == "turn_aborted":
                pending = None
                running = False
            elif kind == "agent_message" and payload.get("phase") in (None, "final_answer"):
                pending = payload.get("message")
                if not running and pending:
                    last = pending
            elif kind == "task_complete":
                last = payload.get("last_agent_message") or pending or last
                pending = None
                running = False
        if last and last.strip():
            return last
    raise Unavailable("当前会话还没有已完成的回答")


# Only change local destinations. Keep the original Markdown, including fenced
# examples, inline code, tables and math, rather than serializing rendered HTML.
LINK = re.compile(
    r"(?P<code>`+)(?:(?!`)[^\n])*?(?P=code)|"
    r"(?<!\\)(?P<image>!?)(?P<label>\[(?:\\.|[^\\\]\n])*\])\("
    r'(?P<dest><[^>\n]+>|(?:[^()\s<>]|\([^()\n]*\))+)(?P<title>[ \t]+"[^"\n]*")?\)'
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def markdown(text, cwd):
    def replace(m):
        if m["code"]:
            return m[0]
        raw = m["dest"].removeprefix("<").removesuffix(">")
        if raw.startswith(("#", "//")):
            return m[0]
        try:
            url = urlsplit(raw)
            if url.scheme not in ("", "file") or url.netloc or url.query:
                return m[0]
            name = unquote(url.path, errors="strict")
            if not name or any(ord(c) < 32 for c in name):
                return m[0]
            path = Path(name).expanduser() if name.startswith("~/") else Path(name)
            if not path.is_absolute():
                if not cwd.is_absolute():
                    return m[0]
                path = cwd / path
            if not path.exists():
                return m[0]
        except (OSError, ValueError, RuntimeError):
            return m[0]
        target = path.as_uri() + ("#" + url.fragment if url.fragment else "")
        suffix = path.suffix.lower()
        image = m["image"]
        if suffix == ".pdf":
            image = ""
        if (
            suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
            and path.is_file()
        ):
            image = "!"
        return f"{image}{m['label']}({target}{m['title'] or ''})"

    block = None
    result = []
    for line in text.splitlines(keepends=True):
        fence = FENCE.match(line)
        if block:
            if fence and fence[1].startswith(block) and not line[fence.end() :].strip():
                block = None
        elif fence:
            block = fence[1]
        elif not line.startswith(("    ", "\t")):
            line = LINK.sub(replace, line)
        result.append(line)
    return "".join(result)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise Unavailable("临时预览目录需要仅本人可访问")


def unchanged(path, expected):
    info = path.lstat()
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and digest(path.read_bytes()) == expected
    )


def temporary_markdown(sid, text):
    root = Path("/tmp") / f"yanzi-{os.getuid()}"
    folder = root / sid
    for d in (root, folder):
        private_dir(d)
    data = text.encode()
    checksum = digest(data)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        tmp.write(data)
    try:
        for n in range(1000):
            path = folder / ("answer-" + checksum[:16] + (f"-{n}" if n else "") + ".md")
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                if not unchanged(path, checksum):
                    continue
                os.utime(path, follow_symlinks=False)
            break
        else:
            raise Unavailable("临时预览版本过多")
    finally:
        os.unlink(tmp.name)
    return path


def tm(*args):
    return subprocess.check_output(
        ["tmux", "-S", os.environ["YANZI_SOCKET"], *args], text=True, timeout=2
    ).strip()


def viewer(ask=False):
    if any(
        os.getenv(k) for k in ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "SIDE_REMOTE")
    ):
        raise Unavailable("SSH 无法调用客户端的 Markdown 阅读器，请在终端阅读")
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise Unavailable("当前终端没有可用的桌面，请在终端阅读")
    if ask:
        script = (
            Path(__file__).resolve().parents[1]
            / "preview/targets.py"
        )
        desktop = runpy.run_path(str(script))["desktop"]

        def choose(path):
            try:
                desktop(path, ask=True, original=path.stat())
            except (ImportError, OSError, ValueError):
                raise Unavailable("无法调用桌面应用选择器") from None

        return choose
    typora = shutil.which("typora")
    if not typora:
        raise Unavailable("未找到 Typora · 按 O 选择程序")

    def launch(path):
        try:
            proc = subprocess.Popen(
                [typora, str(path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if proc.wait(timeout=0.35) != 0:
                raise Unavailable("无法启动 Typora · 按 O 选择程序")
        except subprocess.TimeoutExpired:
            pass  # A new editor window is still running, independent of tmux.
        except OSError:
            raise Unavailable("无法启动 Typora · 按 O 选择程序") from None

    return launch


def open_answer(ask=False):
    launch = viewer(ask)
    title = tm("display", "-p", "-t", "%0", "#{pane_title}")
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    sid, cwd, mode, rollout = session(home, title)
    text = recent_answer(home, sid, mode, rollout)
    path = temporary_markdown(sid, markdown(text, Path(cwd)))
    if tm("display", "-p", "-t", "%0", "#{pane_title}") != title:
        raise Unavailable("会话已切换，请重试")
    launch(path)


if __name__ == "__main__":
    tr = runpy.run_path(str(Path(__file__).with_name("i18n.py")))["tr"]
    try:
        open_answer(ask=sys.argv[1:] == ["--choose"])
    except Unavailable as exc:
        tm("display-message", "-d", "1800", tr(str(exc)))
    except (ValueError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError):
        tm("display-message", "-d", "1800", tr("yanzi · 无法读取或打开当前回答"))
