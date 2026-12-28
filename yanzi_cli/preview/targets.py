"""Resolve clicked local paths and URLs. Never interpret terminal text as commands."""

import html
import json
import mmap
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import unicodedata
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

HOSTS = {"", "localhost", socket.gethostname().lower()}
LINE_FRAGMENT = re.compile(r"^L?(\d+)(?:-L?\d+)?$")
LINE_SUFFIX = re.compile(r"(?::(\d+)(?::\d+)?|#L?(\d+)(?:-L?\d+)?)$")


class FileTarget(NamedTuple):
    path: Path
    line: int

    def __str__(self):
        return f"{self.path.as_uri()}#L{self.line}"


def parse_line_number(raw):
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if 1 <= value <= 10_000_000 else None


def split_line_suffix(raw):
    cleaned = raw.rstrip(".,:;，。：；")
    match = LINE_SUFFIX.search(cleaned)
    if match:
        line = parse_line_number(match[1] or match[2])
        if line is not None:
            return cleaned[: match.start()], line
    stripped = re.sub(r"#[-\w.]+$", "", cleaned)
    return stripped, None
ANSI = re.compile(r"\x1b(?:\[[0-9;:?]*[ -/]*[@-~]|\]8;[^\x1b\x07]*(?:\x07|\x1b\\))")
LINK = re.compile(
    r"\[([^\]\n]{1,280})\]\(\s*(?:<([^>\n]+)>|((?:[^()\s]|\([^()\n]*\))+))(?:\s+\"[^\"]*\")?\s*\)"
)
TOKEN = re.compile(r"""[^\s()\[\]<>"'`，。；：（）【】]+""")


WEB = re.compile(r'''https?://[^\s<>"'`，。；：（）【】]+''', re.I)


def web_spans(line):
    # A balanced pair, e.g. a Wikipedia slug, belongs to the URL. Drop
    # unmatched delimiters added by surrounding prose, not the query after it.
    for match in WEB.finditer(line):
        url = match[0].rstrip(".,;")
        for left, right in (("(", ")"), ("[", "]")):
            excess = url.count(right) - url.count(left)
            if excess > 0:
                url = url[: max(len(url.rstrip(right)), len(url) - excess)]
        yield match.start(), match.start() + len(url), url


def offset(line, col):
    for i, c in enumerate(line):
        col -= (
            0
            if unicodedata.combining(c)
            else 2
            if unicodedata.east_asian_width(c) in "WF"
            else 1
        )
        if col < 0:
            return i
    return len(line)


def normal(name, base):
    if not name or len(name) > 8192 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        return
    if name.lower().startswith(("http://", "https://")):
        try:
            url = urlsplit(name)
            _ = url.port
        except ValueError:
            return
        if url.hostname and url.username is None and "\\" not in name:
            return name
        return
    fragment_line = None
    if name.startswith("file:"):
        url = urlsplit(name)
        if url.netloc.lower() not in HOSTS or url.query:
            return
        if url.fragment:
            frag = LINE_FRAGMENT.fullmatch(url.fragment)
            if frag:
                fragment_line = parse_line_number(frag[1])
        name = unquote(url.path)
        if not name.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in name):
            return
    elif "://" in name or name.startswith(
        ("//", "~root", "mailto:", "data:", "javascript:")
    ):
        return
    stripped, suffix_line = split_line_suffix(name)
    candidates = [(name, fragment_line)]
    if stripped != name:
        candidates.append((stripped, suffix_line if fragment_line is None else fragment_line))
    for raw, line in candidates:
        if not raw or raw in (".", ".."):
            continue
        try:
            path = Path(raw).expanduser()
            if not path.is_absolute():
                if base is None:
                    continue
                path = Path(base) / path
            path = Path(os.path.abspath(path))
            if path.is_symlink():
                path = path.resolve(strict=True)
            if path.is_file():
                return FileTarget(path, line) if line is not None else path
            if path.is_dir():
                return path
        except (ValueError, RuntimeError, OSError):
            continue


def labels(text):
    for m in LINK.finditer(text):
        name = html.unescape(m[1].replace("`", "").replace("**", "")).strip()
        target = html.unescape(m[2] or m[3])
        if name:
            yield name, target


def local_click(line, col, base, links=()):
    """Click inside a title, a quoted path, or a path token. Return all exact choices."""
    return at_position(line, offset(line, col), base, links)


def at_position(line, pos, base, links):
    pairs = list(labels(line)) + list(links)
    matches = []
    for label, target in pairs:
        if not label or label not in line:
            continue
        for m in re.finditer(re.escape(label), line):
            if m.start() <= pos < m.end():
                path = normal(target, base)
                if path:
                    matches.append((len(label), path))
    if matches:
        maxlen = max(n for n, _ in matches)
        return list(dict.fromkeys(x for n, x in matches if n == maxlen))
    for first, last, url in web_spans(line):
        if first <= pos < last:
            return [url] if normal(url, base) else []
    for m in re.finditer(r"""(["'`])([^\n]+?)\1|[（(<]([^()<>（）\n]+)[）)>]""", line):
        if m.start() <= pos < m.end():
            part = m[2] or m[3]
            if "/" in part or "." in part:
                path = normal(part, base)
                if path:
                    return [path]
    # A bare absolute path may itself contain spaces. Prefer the longest existing object.
    for m in re.finditer(
        r"(?:^|[\s（(\[<])((?:file:///|/|~/|[.][.]?/)[^\n<>，。；（）]+)", line
    ):
        if not m.start(1) <= pos < m.end(1):
            continue
        raw = m[1]
        if " " in raw and len(raw) < 4096:
            ends = [len(raw)] + [stop.start() for stop in re.finditer(r"\s+", raw)][
                ::-1
            ][:16]
            for end in ends:
                if m.start(1) + end <= pos:
                    continue
                candidate = normal(raw[:end], base)
                if candidate:
                    return [candidate]
    for m in TOKEN.finditer(line):
        if m.start() <= pos < m.end():
            word = m[0]
            if ("/" in word or "." in word) and not word.startswith(
                ("//", "/btw", "/side.")
            ):
                path = normal(word, base)
                if path:
                    return [path]
    return []


def link_spans(line, base, links, web_only=False):
    """Candidate starts in logical text. Redraw must not stat arbitrary file names."""
    labels_here = [(label, uri) for label, uri in links if label and label in line]
    spans = {}
    for label, uri in labels_here:
        for m in re.finditer(re.escape(label), line):
            spans.setdefault(m.span(), set()).add(uri)
    for a, b, url in web_spans(line):
        spans.setdefault((a, b), {url})
    for m in TOKEN.finditer(line):
        if ("/" in m[0] or "." in m[0]) and not WEB.match(m[0]):
            spans.setdefault(m.span(), {m[0]})
    end = 0
    for a, b in sorted(spans, key=lambda pair: (pair[0], -pair[1])):
        if a < end:
            continue
        if web_only:
            choices = list(spans[a, b])
            end = b
            if len(choices) == 1 and choices[0].startswith(("http://", "https://")):
                yield a, b, choices[0]
        else:
            choices = at_position(line, a, base, labels_here)
            if len(choices) == 1:
                yield a, b, choices[0]
                end = b


def frontend_logs(pid):
    home = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")).resolve()
    for fd in (Path("/proc") / str(pid) / "fd").iterdir():
        try:
            log = fd.readlink()
            if log.parent != home / "log/tui" or log.suffix != ".log":
                continue
            with log.open("rb") as f:
                f.seek(max(0, log.stat().st_size - 4 * 1024 * 1024))
                yield f.read()
        except OSError:
            continue


def thread_file(pid):
    """Only look up the session owned by this exact frontend. No global transcript scan."""
    proc = Path("/proc") / str(pid)
    home = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")).resolve()
    tid = None
    for buf in frontend_logs(pid):
        ids = re.findall(rb'(?:thread_id=|requestedThreadId":")([a-f0-9-]{36})', buf)
        if ids:
            tid = ids[-1].decode()
    if not tid:
        argv = (proc / "cmdline").read_bytes().decode("utf8", "replace").split("\0")
        if "resume" in argv:
            tid = next(
                (
                    t
                    for t in argv[argv.index("resume") + 1 :]
                    if re.fullmatch(r"[\da-f-]{36}", t)
                ),
                None,
            )
    if not tid:
        return
    for db in sorted(home.glob("state_[0-9]*.sqlite"), reverse=True):
        try:
            conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.05)
            try:
                row = conn.execute(
                    "select rollout_path,cwd from threads where id=?", (tid,)
                ).fetchone()
            finally:
                conn.close()
            if not row:
                continue
            file = Path(row[0]).resolve()
            if (
                file.is_relative_to(home / "sessions")
                and file.name.endswith(tid + ".jsonl")
                and file.is_file()
            ):
                return file, Path(row[1])
        except (sqlite3.Error, OSError):
            continue


def assistant_text(obj):
    """Only rendered assistant messages, never tool calls or user input."""
    p = obj.get("payload", {})
    kind = p.get("type")
    if obj.get("type") == "response_item":
        if kind == "message" and p.get("role") == "assistant":
            return "".join(
                x["text"]
                for x in p.get("content", [])
                if x.get("type") == "output_text"
            )
    elif obj.get("type") == "event_msg":
        if kind == "agent_message":
            return p.get("message") or ""
        if kind == "task_complete":
            return p.get("last_agent_message") or ""
        item = p.get("item") or {}
        if kind == "item_completed" and item.get("type") == "AgentMessage":
            return "".join(
                x["text"] for x in item.get("content", []) if x.get("type") == "Text"
            )
    return ""


def streamed_links(pid):
    # A new frontend sometimes logs text deltas before logging its thread ID.
    for buf in frontend_logs(pid):
        parts = []
        for item in re.finditer(
            rb'(?m)^\S+ TRACE push_delta: ("(?:[^"\\]|\\.)*")\s*$', buf
        ):
            try:
                parts.append(json.loads(item[1]))
            except ValueError:
                continue
        yield from labels("".join(parts))


def transcript_links(pid, line, col, folder):
    """Index only Markdown links in assistant messages. Keep the index in this private session."""
    origin = thread_file(pid)
    if not origin:
        return local_click(
            line, col, Path("/proc", str(pid), "cwd").resolve(), streamed_links(pid)
        )
    src, cwd = origin
    cache = folder / "links.json"
    info = src.stat()
    tag = [2, str(src), info.st_ino]
    data = {}
    try:
        data = json.loads(cache.read_text())
    except (ValueError, OSError):
        pass
    if data.get("tag") != tag or data.get("offset", 0) > info.st_size:
        data = {"tag": tag, "offset": 0, "links": []}
    if info.st_size > data["offset"]:
        with (
            src.open("rb") as f,
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm,
        ):
            pos = data["offset"]
            end = mm.rfind(b"\n", pos) + 1
            while pos < end:
                hit = mm.find(b"](", pos, end)
                if hit < 0:
                    break
                start = mm.rfind(b"\n", pos, hit) + 1
                start = max(start, pos)
                pos = mm.find(b"\n", hit, end) + 1
                if pos - start > 5000000:
                    continue
                try:
                    obj = json.loads(mm[start:pos])
                except ValueError:
                    continue
                for label, target in labels(assistant_text(obj)):
                    if not target.startswith(
                        ("http://", "https://", "file://", "/", "~/")
                    ):
                        target = str(cwd / target)
                    data["links"].append([label, target])
            data["offset"] = max(data["offset"], end)
        data["links"] = list(dict.fromkeys(tuple(v) for v in data["links"]))[-8000:]
        tmp = cache.with_suffix(f".{os.getpid()}.part")
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.chmod(0o600)
        tmp.replace(cache)
    return local_click(line, col, cwd, data["links"])


def portal_open(target, ask):
    try:
        import dbus
    except ImportError:
        # GNOME installations often ship PyGObject without dbus-python.
        from gi.repository import Gio, GLib

        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            fds = Gio.UnixFDList.new()
            uri = isinstance(target, str)
            params = GLib.Variant(
                "(ssa{sv})" if uri else "(sha{sv})",
                (
                    "",
                    target if uri else fds.append(target),
                    {"ask": GLib.Variant("b", ask)},
                ),
            )
            bus.call_with_unix_fd_list_sync(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.OpenURI",
                "OpenURI" if uri else "OpenFile",
                params,
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                fds,
                None,
            )
        except GLib.Error as exc:
            raise OSError("Desktop portal unavailable") from exc
        return

    try:
        obj = dbus.SessionBus().get_object(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            introspect=False,
        )
        portal = dbus.Interface(obj, "org.freedesktop.portal.OpenURI")
        options = dbus.Dictionary({"ask": dbus.Boolean(ask)}, signature="sv")
        if isinstance(target, str):
            portal.OpenURI("", target, options, signature="ssa{sv}", timeout=3)
        else:
            portal.OpenFile(
                "", dbus.types.UnixFd(target), options, signature="sha{sv}", timeout=3
            )
    except dbus.DBusException as exc:
        raise OSError("Desktop portal unavailable") from exc


def desktop(target, ask=False, original=None, *, follow_desktop=False):
    if isinstance(target, str):
        if not target.startswith(("http://", "https://")):
            raise ValueError
        return portal_open(target, ask)
    fd = os.open(target, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        if not stat.S_ISDIR(s.st_mode) and (
            not stat.S_ISREG(s.st_mode)
            or s.st_mode & 0o111
            or target.suffix.lower()
            in (".desktop", ".lnk", ".url", ".exe", ".appimage")
        ):
            raise ValueError
        if original:
            keys = (
                ("st_dev", "st_ino")
                if stat.S_ISDIR(s.st_mode)
                else ("st_dev", "st_ino", "st_ctime_ns", "st_size")
            )
            if any(getattr(s, k) != getattr(original, k) for k in keys):
                raise ValueError
        if follow_desktop and not ask:
            # Respect the local desktop's associations for every file type.
            # A full path keeps even names beginning with '-' out of argv options.
            command = ["xdg-open"] if shutil.which("xdg-open") else ["gio", "open"]
            if shutil.which(command[0]):
                if not os.path.samestat(s, target.lstat()):
                    raise ValueError("File changed")
                subprocess.Popen(
                    [*command, str(target.absolute())],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return "已请求默认程序打开"

        portal_open(fd, ask)
        return "请选择打开程序" if ask else "已请求系统打开"
    finally:
        os.close(fd)
