"""Read a semantic file URI from this tmux instance, then open one Side tab."""

import fcntl
import json
import os
import runpy
import select
import shutil
import signal
import socket
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from urllib.parse import unquote, urlsplit

VIEW = Path(__file__).resolve().parents[1] / "preview/side-view.py"


SELF = Path(__file__).resolve()
web = runpy.run_path(str(SELF.with_name("web.py")))
open_web = web["open_web"]


tr = runpy.run_path(str(SELF.with_name("i18n.py")))["tr"]


def agent_hints():
    keys = runpy.run_path(str(SELF.with_name("keymap.py")))["current"]()
    back = next(k for k, a in keys["global"].items() if a != "mode.preview")
    return f"{back} Input   /exit 关闭"


def tm(*args):
    return subprocess.check_output(
        ["tmux", "-S", os.environ["YANZI_SOCKET"], *args], text=True, timeout=3
    ).rstrip("\n")


def local_path(uri):
    parsed = urlsplit(uri)
    hosts = {"", "localhost", socket.gethostname().lower()}
    if parsed.scheme != "file" or parsed.netloc.lower() not in hosts or parsed.query:
        raise ValueError("not a local file")
    raw = unquote(parsed.path, errors="strict")
    if not raw.startswith("/") or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in raw):
        raise ValueError("invalid path")
    path = Path(raw)
    if not (path.is_file() or path.is_dir()):
        raise ValueError("missing file")
    if not os.access(path, os.R_OK | (os.X_OK if path.is_dir() else 0)):
        raise ValueError("unreadable file")
    return path.resolve(strict=True)


def main():
    uri = tm("show-options", "-gqv", "@side_uri")
    tm("set-option", "-gu", "@side_uri")
    open_target(uri)


def open_target(uri):
    if uri.lower().startswith(("https://", "http://")):
        notice = open_web(uri)
        if notice:
            tm("display-message", notice)
        return
    path = local_path(Path(uri).as_uri() if uri.startswith("/") else uri)
    show(path)


def show(path=None, action="side"):
    """One datagram per operation. Only cold starts enter the critical section."""
    if (
        action not in ("chat", "yield")
        and os.getenv("YANZI_HOST") == "codex"
        and tm("display", "-p", "-t", "%0", "#{E:@native_side}") == "1"
    ):
        tm("send-keys", "-t", "%0", "C-x", "o")
    state = Path(os.environ["YANZI_SOCKET"]).parent
    address = str(state / "side")
    message = b"open " + os.fsencode(path) if path is not None else action.encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(3)

        def deliver():
            try:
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
            if tm("list-panes", "-t", "%0", "-F", "#{pane_id}") != "%0":
                raise ValueError("occupied split")
            # Only reclaim files after tmux confirms the previous pane is gone.
            ready = state / "init"
            ready.unlink(missing_ok=True)
            (state / "side").unlink(missing_ok=True)
            client.bind(str(ready))
            try:
                tm(
                    "split-window",
                    "-dh",
                    "-l",
                    str(
                        runpy.run_path(str(SELF.with_name("settings.py")))["load"]()[
                            "side_width"
                        ]
                    )
                    + "%",
                    "-t",
                    "%0",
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
        self.hidden = False
        self.monitor = None
        self.clients = {}
        self.active_agent = None
        self.settings = runpy.run_path(str(SELF.with_name("settings.py")))
        self.control = runpy.run_path(str(SELF.with_name("control.py")))
        self.prefs = self.settings["load"]()
        self.keys = self.settings["load_keys"]()
        self.hint_api = None
        self.suspended = False
        self.reading = runpy.run_path(str(SELF.with_name("reading.py")))["Reading"]()
        self.prefix = ""
        self.count = 0
        tm("set", "-p", "-t", self.pane, "@viewer", "1")

    @property
    def theme(self):
        return self.settings["themes"]["theme"](self.prefs)

    def hints(self, text, *, paged=False):
        pages = self.keys["preview.paged"]
        if paged and pages.get("Space") == "page.next" and pages.get("Shift+Space") == "page.previous":
            text = "Space/Shift+Space  " + text
        if text != getattr(self, "last_hints", None):
            tm("set", "-p", "-t", self.pane, "@side_hints", text)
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

    def activate(self):
        preview, active, zoom, hidden = tm(
            "display",
            "-p",
            "-t",
            self.pane,
            "#{@preview}|#{pane_active}|#{window_zoomed_flag}|#{@side_hidden}",
        ).split("|")
        if hidden or self.hidden:
            tm("set", "-gu", "@side_hidden")
            self.hidden = False
            if zoom == "1":
                tm("resize-pane", "-Z")
        if preview and active == "0":
            tm("set", "-gu", "@fullscreen", ";", "select-pane", "-t", self.pane)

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
            self.control["focus"]("focus.output")
        if zoom != (tm("display", "-p", "#{@fullscreen}") == "1"):
            self.control["zoom"]()

    def open_agent(self, sid, cwd):
        """An official TUI owns the right terminal while its conversation is open."""
        if sid not in self.clients:
            pid = tm("display", "-p", "-t", "%0", "#{pane_pid}")
            argv = Path("/proc", pid, "cmdline").read_bytes().split(b"\0")
            if b"--no-daemon" in argv:
                connection = ["--no-daemon"]
            elif b"unix://" in argv or b"--remote=unix://" in argv:
                connection = ["--remote", "unix://"]
            else:
                raise ValueError("unrecognized Codex connection")
            # This window is private to yanzi. Park the picker here when
            # swapping a native chat into the very same right-hand rectangle.
            pane, pid = tm(
                "new-window",
                "-d",
                "-P",
                "-F",
                "#{pane_id} #{pane_pid}",
                "-c",
                cwd,
                "--",
                os.environ.get("YANZI_CODEX") or "codex",
                *connection,
                *self.settings["speed_args"](self.settings["load"]()),
                "-c",
                'tui.terminal_title=["thread-id"]',
                "resume",
                sid,
            ).split()
            try:
                tm(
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
        if tm("display", "-p", "#{@preview}"):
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
        self.prefix = ""
        if empty:
            os.write(1, b"\033[2J\033[H")
        if self.hidden:
            return
        self.hidden = True
        tm(
            "set",
            "-g",
            "@side_hidden",
            "1",
            ";",
            "set",
            "-gu",
            "@fullscreen",
            ";",
            "select-pane",
            "-t",
            "%0",
            ";",
            "if-shell",
            "-F",
            "#{==:#{window_zoomed_flag},0}",
            "resize-pane -Z -t %0",
        )

    def history_action(self, tabs, action):
        if action == "tab.search":
            self.control["panel"](action, tabs)
            return
        restore = action == "tab.restore"
        op = self.reading.reopen if restore else self.reading.compare
        if op(tabs):
            self.activate()
        else:
            tm("display", tr("没有关闭的文件" if restore else "没有上个标签"))

    def receive(self, tabs):
        msg = self.inbox.recv(65536)
        if msg.startswith(b"hints "):
            if self.hint_api is None:
                self.hint_api = runpy.run_path(str(SELF.with_name("hints.py")))[
                    "side_request"
                ]
            self.hint_api(tabs, msg)
            return
        if msg in (b"reset", b"preferences"):
            self.count = 0
            self.prefix = ""
        if msg == b"preferences":
            self.prefs = self.settings["load"]()
            self.keys = self.settings["load_keys"]()
            os.environ["YANZI_LANG"] = self.settings["language"](self.prefs)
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
                    view.query = view.visual = None
                    view.dirty = True
                    view.notice = ""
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
                if tm("display", "-p", "#{@preview}"):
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
                tm("send-keys", "-t", "%0", "C-x", "s")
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
        elif msg.startswith(b"batch "):
            try:
                paths = json.loads(msg[6:])
            except ValueError:
                paths = []
            added = False
            if isinstance(paths, list):
                for raw in paths:
                    if isinstance(raw, str) and Path(raw).is_file() and tabs.add(Path(raw)):
                        added = True
            if not added:
                tm("display", "Preview unavailable")
                if not tabs.available:
                    self.hide(empty=True)
                return
        elif msg == b"subagents":
            if self.monitor is None:
                self.monitor = runpy.run_path(str(SELF.with_name("subagents.py")))[
                    "Monitor"
                ]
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
                self.control["panel"]("tab.more", tabs)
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
            cwd = Path(tm("display", "-p", "-t", "%0", "#{pane_current_path}"))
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
            elif view.text and not (view.web or view.paged or view.browsing):
                # Only stat the visible file after a quiet second, never on drag events.
                watch_text = True
                timeout = 1.0
            if view.dirty:
                view.draw()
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
        return 0 in ready


def pane():
    state = Path(os.environ["YANZI_SOCKET"]).parent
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
                runpy.run_path(
                    str(VIEW),
                    run_name="__main__",
                    init_globals={
                        "OPEN_WEB": open_web,
                        "CLIENT_LINK": web["valid_url"]
                        if web["client_web"]()
                        else None,
                        "TRANSLATE": tr,
                        "SIDE_UI": runpy.run_path(str(SELF.with_name("visual.py"))),
                        "BROWSER": runpy.run_path(str(SELF.with_name("browser.py")))[
                            "Browser"
                        ],
                        "SIDE_CHANNEL": Side(inbox, wake),
                        "SIDE_CACHE": cache,
                    },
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
