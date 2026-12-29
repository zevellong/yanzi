"""Read a semantic file URI from this tmux instance, then open one Side tab."""

import fcntl
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from urllib.parse import unquote, urlsplit

from yanzi_cli.workspace.scope import MAIN, directory
from yanzi_cli.workspace.scope import state as window_state

SELF = Path(__file__).resolve()
from yanzi_cli.workspace import web

open_web = web.open_web


from yanzi_cli.workspace.i18n import tr


def agent_hints():
    from yanzi_cli.workspace.keymap import current as keymap_current

    keys = keymap_current()
    back = next(k for k, a in keys["global"].items() if a != "mode.preview")
    return f"{back} Input   /exit 关闭"


def tm(*args):
    return subprocess.check_output(
        ["tmux", "-S", os.environ["YANZI_SOCKET"], *args], text=True, timeout=3
    ).rstrip("\n")


class OutsideProject(ValueError):
    pass


class MissingTarget(ValueError):
    pass


def local_target(uri, *, project=None):
    from yanzi_cli.preview import targets as path_targets

    fragment_line = None
    if uri.startswith("/"):
        raw = uri
        if any(ord(c) < 32 or 127 <= ord(c) < 160 for c in raw):
            raise ValueError("invalid path")
    else:
        parsed = urlsplit(uri)
        hosts = {"", "localhost", socket.gethostname().lower()}
        if (
            parsed.scheme != "file"
            or parsed.netloc.lower() not in hosts
            or parsed.query
        ):
            raise ValueError("not a local file")
        if parsed.fragment:
            frag = path_targets.LINE_FRAGMENT.fullmatch(parsed.fragment)
            if frag:
                fragment_line = path_targets.parse_line_number(frag[1])
        raw = unquote(parsed.path, errors="strict")
        if not raw.startswith("/") or any(
            ord(c) < 32 or 127 <= ord(c) < 160 for c in raw
        ):
            raise ValueError("invalid path")

    candidates = [(raw, fragment_line)]
    stripped, suffix_line = path_targets.split_line_suffix(raw)
    if stripped != raw and stripped.startswith("/"):
        candidates.append(
            (stripped, suffix_line if fragment_line is None else fragment_line)
        )

    for candidate, line in candidates:
        path = Path(candidate)
        if project is not None and not path.resolve().is_relative_to(project):
            raise OutsideProject
        if not (path.is_file() or path.is_dir()):
            continue
        if not os.access(path, os.R_OK | (os.X_OK if path.is_dir() else 0)):
            raise MissingTarget("unreadable file")
        resolved = path.resolve(strict=True)
        return resolved, (line if resolved.is_file() else None)
    raise MissingTarget("missing file")


def local_path(uri):
    return local_target(uri)[0]


def main():
    uri = tm("show-options", "-wqv", "-t", MAIN, "@side_uri")
    tm("set-option", "-wu", "-t", MAIN, "@side_uri")
    open_target(uri)


def open_target(uri):
    if uri.lower().startswith(("https://", "http://")):
        notice = open_web(uri)
        if notice:
            tm("display-message", notice)
        return
    path, line = local_target(uri)
    show(path, line=line)


def show(path=None, action="side", line=None, *, passive_main=None):
    """One datagram per operation. Only cold starts enter the critical section."""
    main = passive_main or MAIN
    if (
        action not in ("chat", "yield", "prepare")
        and os.getenv("YANZI_HOST") == "codex"
        and tm("display", "-p", "-t", main, "#{E:@native_side}") == "1"
    ):
        tm("send-keys", "-t", main, "C-x", "o")
    state = directory(Path(os.environ["YANZI_SOCKET"]).parent, main)
    address = str(state / "side")
    if path is not None and line is not None:
        message = f"open-line {int(line)} ".encode() + os.fsencode(path)
    elif path is not None:
        message = b"open " + os.fsencode(path)
    else:
        message = action.encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(3)

        def deliver():
            try:
                if path is not None and passive_main is None:
                    # Keep the tmux key queue on this action until Side has
                    # selected its pane. Do not resend an already delivered open.
                    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as request:
                        request.bind("")  # Linux autobind, no filesystem record
                        request.settimeout(.65)
                        request.sendto(message, address)
                        with suppress(TimeoutError):
                            request.recv(16)
                else:
                    client.sendto(message, address)
                return True
            except (FileNotFoundError, ConnectionRefusedError):
                return False

        if deliver():
            return
        fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if deliver():
                return
            if action in ("chat", "yield"):
                return
            if action in ("later", "earlier"):
                tm("display", "No preview tabs")
                return
            if tm("list-panes", "-t", main, "-F", "#{pane_id}") != main:
                raise ValueError("occupied split")
            # Only reclaim files after tmux confirms the previous pane is gone.
            ready = state / "init"
            ready.unlink(missing_ok=True)
            (state / "side").unlink(missing_ok=True)
            client.bind(str(ready))
            try:
                from yanzi_cli.workspace.settings import load as load_settings

                tm(
                    "split-window",
                    "-dh",
                    "-e",
                    "YANZI_MAIN=" + main,
                    "-e",
                    "YANZI_HOST=" + os.environ.get("YANZI_HOST", "codex"),
                    "-l",
                    str(load_settings()["side_width"]) + "%",
                    "-t",
                    main,
                    "--",
                    sys.executable,
                    "-I",
                    str(SELF),
                    "--pane",
                )
                if client.recv(16) != b"ready" or not deliver():
                    raise ValueError("viewer unavailable")
            finally:
                ready.unlink(missing_ok=True)
        finally:
            os.close(fd)


class Side:
    """All changes to the tab list and visibility happen in the viewer."""

    def __init__(self, inbox, wake):
        self.inbox = inbox
        self.wake = wake
        self.pane = os.environ["TMUX_PANE"]
        from yanzi_cli.preview.kitty import Layer
        self.layer = Layer(self.pane, window_state(), tm)
        self.hidden = False
        self.monitor = None
        self.clients = {}
        self.active_agent = None
        from yanzi_cli.workspace import settings

        self.settings = settings
        from yanzi_cli.workspace import control

        self.control = control
        from yanzi_cli.preview.quality import Quality
        self.prefs = self.settings.load()
        self.quality = Quality(self.prefs.get("preview"))
        self.keys = self.settings.load_keys()
        self.hint_api = None
        self.suspended = False
        from yanzi_cli.workspace.reading import Reading

        self.reading = Reading()
        self.thread = None
        self.books = {}
        self.next_tabs = None
        self.prefix = ""
        self.count = 0
        tm("set", "-p", "-t", self.pane, "@viewer", "1")

    @property
    def theme(self):
        return self.settings.themes.theme(self.prefs)

    def hints(self, text, *, paged=False):
        compact = "  ".join(text.split("  ")[:4])
        pages = self.keys["preview.paged"]
        if (
            paged
            and pages.get("Space") == "page.next"
            and pages.get("Shift+Space") == "page.previous"
        ):
            text = "Space/Shift+Space  " + text
        if text != getattr(self, "last_hints", None):
            tm(
                "set",
                "-p",
                "-t",
                self.pane,
                "@side_hints",
                text,
                ";",
                "set",
                "-p",
                "-t",
                self.pane,
                "@side_compact",
                compact,
            )
            self.last_hints = text

    def fullscreen(self):
        return (
            tm(
                "display",
                "-p",
                "-t",
                self.pane,
                "#{@preview}#{@fullscreen}#{window_zoomed_flag}#{pane_active}",
            )
            == "1111"
        )

    def activate(self, *, focus=True):
        preview, active, zoom, hidden = tm(
            "display",
            "-p",
            "-t",
            self.pane,
            "#{@preview}|#{pane_active}|#{window_zoomed_flag}|#{@side_hidden}",
        ).split("|")
        if hidden or self.hidden:
            tm("set", "-wu", "-t", MAIN, "@side_hidden")
            self.hidden = False
            if zoom == "1":
                tm("resize-pane", "-Z", "-t", MAIN)
        if focus and preview and active == "0":
            tm(
                "set",
                "-wu",
                "-t",
                MAIN,
                "@fullscreen",
                ";",
                "select-pane",
                "-t",
                self.pane,
            )

    def browse(self, tabs, path, select=None):
        if not tabs.browser.active:
            active, zoom = tm(
                "display", "-p", "-t", self.pane, "#{pane_active} #{@fullscreen}0"
            ).split()
            self.origin = (active == "1", zoom == "10", self.hidden or not tabs.items)
        tabs.browser.open(path, select=select)

    def browser_return(self, tabs):
        side, zoom, hidden = self.origin
        if tabs.items:
            tabs.current.was_text = False
            tabs.current.dirty = True
        if hidden or not tabs.items:
            self.hide(empty=not tabs.items)
            return
        if not side:
            self.control.focus("focus.output")
        if zoom != (tm("display", "-p", "#{@fullscreen}") == "1"):
            self.control.zoom()

    def open_agent(self, sid, cwd):
        """An official TUI owns the right terminal while its conversation is open."""
        if sid not in self.clients:
            pid = tm("display", "-p", "-t", MAIN, "#{pane_pid}")
            argv = Path("/proc", pid, "cmdline").read_bytes().split(b"\0")
            if b"--no-daemon" in argv:
                connection = ["--no-daemon"]
            elif b"unix://" in argv or b"--remote=unix://" in argv:
                connection = ["--remote", "unix://"]
            else:
                raise ValueError("unrecognized Codex connection")
            # This window is private to yanzi. Park the picker here when
            # swapping a native chat into the very same right-hand rectangle.
            pane, pid, parked = tm(
                "new-window",
                "-d",
                "-P",
                "-F",
                "#{pane_id} #{pane_pid} #{window_id}",
                "-c",
                cwd,
                "--",
                os.environ.get("YANZI_CODEX") or "codex",
                *connection,
                *self.settings.speed_args(self.settings.load()),
                "-c",
                'tui.terminal_title=["thread-id"]',
                "resume",
                sid,
            ).split()
            try:
                tm(
                    "set",
                    "-w",
                    "-t",
                    parked,
                    "@owner",
                    MAIN,
                    ";",
                    "set",
                    "-p",
                    "-t",
                    pane,
                    "remain-on-exit",
                    "on",
                    ";",
                    "set",
                    "-p",
                    "-t",
                    pane,
                    "@editing",
                    "1",
                    ";",
                    "set",
                    "-p",
                    "-t",
                    pane,
                    "@side_hints",
                    agent_hints(),
                )
                self.clients[sid] = pane, os.pidfd_open(int(pid))
            except Exception:
                with suppress(subprocess.SubprocessError):
                    tm("kill-pane", "-t", pane)
                raise
        pane, _ = self.clients[sid]
        self.layer.clear()
        tm("swap-pane", "-d", "-s", pane, "-t", self.pane)
        self.active_agent = sid
        tm(
            "select-pane",
            "-t",
            pane,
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

    def restore(self, tabs):
        pane, _ = self.clients[self.active_agent]
        tm("swap-pane", "-d", "-s", self.pane, "-t", pane)
        self.active_agent = None
        if tm("display", "-pt", MAIN, "#{window_active}#{@preview}") == "11":
            tm(
                "set",
                "-g",
                "key-table",
                "preview",
                ";",
                "switch-client",
                "-T",
                "preview",
            )
        tabs.current.dirty = True
        if tabs.current.monitor:
            tabs.current.monitor.due = 0

    def reap(self, tabs, sid):
        pane, fd = self.clients[sid]
        if sid == self.active_agent:
            self.restore(tabs)
        del self.clients[sid]
        os.close(fd)
        with suppress(subprocess.SubprocessError):
            tm("kill-pane", "-t", pane)

    def hide(self, empty=False):
        self.layer.clear()
        self.prefix = ""
        if empty:
            os.write(1, b"\033[2J\033[H")
        if self.hidden:
            return
        self.hidden = True
        tm(
            "set",
            "-w",
            "-t",
            MAIN,
            "@side_hidden",
            "1",
            ";",
            "set",
            "-wu",
            "-t",
            MAIN,
            "@fullscreen",
            ";",
            "select-pane",
            "-t",
            MAIN,
            ";",
            "if-shell",
            "-F",
            "#{==:#{window_zoomed_flag},0}",
            f"resize-pane -Z -t {MAIN}",
        )

    def history_action(self, tabs, action):
        if action == "tab.search":
            self.control.panel(action, tabs)
            return
        restore = action == "tab.restore"
        op = self.reading.reopen if restore else self.reading.compare
        if op(tabs):
            self.activate()
        else:
            tm("display", tr("没有关闭的文件" if restore else "没有上个标签"))

    def sync_thread(self, tabs, *, passive=False):
        """An in-place Codex /resume may replace a thread without a new pane."""
        if os.environ.get("YANZI_HOST") != "codex":
            return tabs
        import sqlite3

        from yanzi_cli.workspace import answer
        from yanzi_cli.workspace.reading import Reading

        meta = tm("display", "-pt", MAIN, "#{@agents}|#{pane_title}")
        if not meta.startswith("1|"):
            return tabs
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        try:
            sid = answer.session(home.resolve(), meta[2:])[0]
        except (answer.Unavailable, OSError, sqlite3.Error, ValueError):
            return tabs
        if not self.thread or sid == self.thread:
            self.thread = sid
            return tabs
        if self.active_agent:
            self.restore(tabs)
        if tabs.items:
            tabs.items[tabs.index].release_raster()
        self.books[self.thread] = (
            tabs,
            self.reading,
            self.hidden,
            getattr(self, "origin", None),
        )
        self.thread = sid
        self.prefix = ""
        self.count = 0
        self.text_click = self.text_press = None
        self.last_hints = None
        if sid in self.books:
            tabs, self.reading, hidden, self.origin = self.books.pop(sid)
        else:
            tabs = type(tabs)(tabs.temp, tabs.ref)
            self.reading = Reading()
            hidden = True
        self.next_tabs = tabs
        tm(
            "set",
            "-wu",
            "-t",
            MAIN,
            "@LAST_SELECTION",
            ";",
            "set",
            "-wu",
            "-t",
            MAIN,
            "@FOLLOW",
        )
        if (
            hidden
            or not tabs.available
            or tm("display", "-pt", MAIN, "#{E:@native_side}") == "1"
        ):
            self.hide(empty=True)
        else:
            tabs.current.dirty = True
            tabs.current.was_text = False
            self.activate(focus=not passive)
        return tabs

    def receive(self, tabs):
        msg, peer = self.inbox.recvfrom(160 * 1024)
        try:
            self.process(tabs, msg, peer)
        finally:
            if isinstance(peer, bytes) and msg.startswith((b"open ", b"open-line ")):
                with suppress(OSError):
                    self.inbox.sendto(b"done", socket.MSG_DONTWAIT, peer)

    def process(self, tabs, msg, peer):
        if msg == b"prepare":
            return
        if msg.startswith(b"mcp "):
            from yanzi_cli.workspace.passive import receive
            receive(self, tabs, msg[4:], peer)
            return
        if msg in (
            b"thread",
            b"resume",
            b"browser",
            b"review",
            b"side",
            b"subagents",
        ) or msg.startswith((b"open", b"tab.", b"batch ")):
            tabs = self.sync_thread(tabs)
            if msg == b"thread":
                return
        if msg in (b"terminal", b"pause", b"suspend"):
            self.layer.clear()
        if msg == b"terminal":
            from yanzi_cli.preview import side_view

            terminal = json.loads(
                Path(os.environ["YANZI_SOCKET"]).with_name("terminal.json").read_text()
            )
            for key, value in terminal.items():
                if value:
                    os.environ[key] = value
                else:
                    os.environ.pop(key, None)
            side_view.REMOTE = web.client_web()
            side_view.CLIENT_LINK = web.valid_url if web.client_web() else None
            side_view.graphics = side_view.graphics_lib.Graphics()
            for view in tabs.items:
                view.dirty = True
                view.was_text = False
            self.prefix = ""
            self.count = 0
            self.text_click = self.text_press = None
            return
        if msg.startswith(b"hints "):
            if self.hint_api is None:
                from yanzi_cli.workspace.hints import (
                    side_request as _hints_side_request,
                )

                self.hint_api = _hints_side_request
            self.hint_api(tabs, msg)
            return
        if msg in (b"reset", b"preferences"):
            self.count = 0
            self.prefix = ""
        if msg == b"preferences":
            self.prefs = self.settings.load()
            self.quality.configure(self.prefs.get("preview", {}))
            self.keys = self.settings.load_keys()
            os.environ["YANZI_LANG"] = self.settings.language(self.prefs)
            for pane, _ in self.clients.values():
                with suppress(subprocess.SubprocessError):
                    tm("set", "-p", "-t", pane, "@side_hints", agent_hints())
            tabs.browser.dot = self.prefs["hidden"]
            for view in [*tabs.items, tabs.browser]:
                view.dirty = True
                if view.monitor:
                    view.monitor.due = 0
                    if view.monitor.sid is None:
                        view.src = Path(tr("子代理"))
            return
        if msg == b"reset":
            self.text_click = self.text_press = None
            self.prefix = ""
            for view in [*tabs.items, tabs.browser]:
                if view.query is not None or view.visual is not None:
                    if view.visual:
                        from yanzi_cli.workspace.passive import capture
                        view.recent_selection = capture(view)
                    view.query = view.visual = None
                    view.dirty = True
                    view.notice = ""
            return
        if msg == b"pause":
            if tabs.items:
                tabs.items[tabs.index].release_raster()
            self.suspended = True
            self.prefix = ""
            self.count = 0
            return
        if msg in (b"suspend", b"resume"):
            self.suspended = msg == b"suspend"
            if self.suspended:
                os.write(1, b"\033[2J\033[H")
            elif tabs.available:
                tabs.current.was_text = False
                tabs.current.dirty = True
            return
        if self.active_agent:
            if msg == b"side":
                if tm("display", "-pt", MAIN, "#{window_active}#{@preview}") == "11":
                    tm(
                        "select-pane",
                        "-t",
                        self.clients[self.active_agent][0],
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
                return
            self.restore(tabs)
        if msg in (b"hide", b"chat", b"yield"):
            self.hide()
            if msg == b"chat":
                tm("send-keys", "-t", MAIN, "C-x", "s")
            return
        if msg.startswith(b"action "):
            tabs.dispatch(msg[7:].decode())
            return
        if msg.startswith(b"open /"):
            if not tabs.add(Path(os.fsdecode(msg[5:]))):
                tm("display", "Preview unavailable")
                if not tabs.available:
                    self.hide(empty=True)
                return
        elif msg.startswith(b"open-line "):
            num, sep, raw_path = msg[10:].partition(b" ")
            try:
                line_no = int(num)
                target_path = Path(os.fsdecode(raw_path))
            except ValueError:
                line_no, target_path = 0, None
            if (
                not sep
                or line_no < 1
                or target_path is None
                or not tabs.add(target_path, line=line_no)
            ):
                tm("display", "Preview unavailable")
                if not tabs.available:
                    self.hide(empty=True)
                return
        elif msg.startswith(b"batch "):
            try:
                paths = json.loads(msg[6:])
            except ValueError:
                paths = []
            added = False
            if isinstance(paths, list):
                for raw in paths:
                    if (
                        isinstance(raw, str)
                        and Path(raw).is_file()
                        and tabs.add(Path(raw))
                    ):
                        added = True
            if not added:
                tm("display", "Preview unavailable")
                if not tabs.available:
                    self.hide(empty=True)
                return
        elif msg == b"review":
            from yanzi_cli.workspace import review
            if not review.show(tabs, self.thread):
                tm("display", tr("当前会话无可用的结构化记录"))
                if not tabs.available:
                    self.hide(empty=True)
                return
        elif msg == b"subagents":
            if self.monitor is None:
                from yanzi_cli.workspace.subagents import Monitor

                self.monitor = Monitor
            tabs.add(Path(tr("子代理")), monitor=self.monitor(tm))
            tabs.current.monitor.due = 0
        elif msg in (b"tab.search", b"tab.restore", b"tab.last"):
            self.history_action(tabs, msg.decode())
            return
        elif msg.startswith(b"tab."):
            if not tabs.items:
                tm("display", "No preview tabs")
                return
            if msg == b"tab.more":
                self.control.panel("tab.more", tabs)
                return
            if msg == b"tab.close":
                return
            if msg in (b"tab.next", b"tab.previous"):
                index = tabs.index + (1 if msg == b"tab.next" else -1)
            elif msg[-1:] in (b"1", b"2", b"3", b"4") and int(msg[-1:]) <= len(
                tabs.items
            ):
                index = int(msg[-1:]) - 1
            else:
                tm("display", "No such tab")
                return
            tabs.select(index)
        elif msg == b"browser" and not tabs.browser.active:
            cwd = Path(tm("display", "-p", "-t", MAIN, "#{pane_current_path}"))
            if cwd.is_absolute() and cwd.is_dir():
                self.browse(tabs, cwd)
        if not tabs.available:
            self.hide(empty=True)
            tm("display", "Preview unavailable")
            return
        if self.hidden:
            if tabs.current.monitor:
                tabs.current.monitor.due = 0
            tabs.current.dirty = True
        self.activate()
        if msg.startswith((b"open ", b"open-line ")) and not self.control.fmt("#{@preview}"):
            self.control.toast("INSERT · Click Side to focus" if os.getenv("YANZI_LANG") == "en"
                               else "INSERT · 点击 Side 聚焦后操作")

    def frame_obsolete(self):
        return bool(select.select([0, self.inbox, self.wake], [], [], 0)[0])

    def wait(self, tabs):
        timeout = None
        watch_text = False
        if (
            tabs.available
            and not self.hidden
            and not self.active_agent
            and not self.suspended
        ):
            view = tabs.current
            if tabs.browser.active:
                timeout = tabs.browser.timeout()
            elif view.monitor:
                timeout = view.monitor.refresh(view)
            elif view.text and not (view.web or view.paged or view.browsing or view.note):
                # Only stat the visible file after a quiet second, never on drag events.
                watch_text = True
                timeout = 1.0
            raster = not tabs.browser.active and not view.text and not view.browsing
            if raster:
                timeout = view.motion.wait(view, web.client_web())
            if view.dirty and (not raster or (view.motion.pending is None and not self.frame_obsolete())):
                if tabs.browser.active:
                    self.layer.clear()
                view.draw()
                if raster and view.motion.upgrade is not None:
                    # Rendering time counts towards the user's idle interval.
                    timeout = max(0, view.motion.upgrade - time.monotonic())
        watched = {fd: sid for sid, (_, fd) in self.clients.items()}
        ready = select.select([0, self.inbox, self.wake, *watched], [], [], timeout)[0]
        if watch_text and not ready:
            self.reading.refresh_changed(tabs)
        for fd, sid in watched.items():
            if fd in ready:
                self.reap(tabs, sid)
        if self.wake in ready:
            self.wake.recv(4096)
        if self.inbox in ready:
            self.receive(tabs)
        return self.next_tabs is None and 0 in ready


def pane():
    state = window_state()
    address = state / "side"
    cache = state / "cache"
    if cache.exists():
        shutil.rmtree(cache)
    cache.mkdir(mode=0o700)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as inbox:
        wake, writer = socket.socketpair()
        with wake, writer:
            writer.setblocking(False)
            previous = signal.set_wakeup_fd(writer.fileno())
            inbox.bind(str(address))
            try:
                inbox.sendto(b"ready", str(state / "init"))
                from yanzi_cli.preview import side_view
                from yanzi_cli.workspace import visual
                from yanzi_cli.workspace.browser import Browser

                side_view.run_pane(
                    Side(inbox, wake),
                    cache,
                    visual,
                    Browser,
                    tr,
                    open_web,
                    web.valid_url if web.client_web() else None,
                )
            finally:
                signal.set_wakeup_fd(previous)
                address.unlink(missing_ok=True)
                shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pane"]:
        pane()
        sys.exit(0)
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        tm("display-message", "Preview unavailable · check file and pane")
