"""One private tmux server per workspace. Only registered primary panes count."""

import fcntl
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.agents import AGENTS, HOSTS, indexes
from yanzi_cli.workspace import scope, settings, web

LAB = Path(__file__).resolve().parent
ISSUES = (OSError, ValueError, subprocess.SubprocessError)
CLIENT_KEYS = (
    "SSH_TTY",
    "SSH_CLIENT",
    "SSH_CONNECTION",
    "SIDE_REMOTE",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS",
    "YANZI_IMAGE",
    "YANZI_BROWSER",
    "KONSOLE_VERSION",
    "KONSOLE_DBUS_SESSION",
)
# Reserve tmux pane IDs without competing for a session still owned by
# the original foreground CLI. The new server is detached during staging.
STANDBY = ("/bin/sleep", "60")
WAITING = {"waitingOnApproval", "waitingOnUserInput"}


@dataclass
class Window:
    wid: str
    main: str
    host: str
    active: bool
    preview: bool
    local: bool
    dead: bool
    follow: str
    sid: str
    title: str
    state: str = ""
    turn: tuple = ()
    label: str = ""
    live_thread: bool = False


@dataclass
class Workspace:
    root: Path
    attached: bool
    count: int
    waiting: int
    project: str


def runtime():
    base = os.getenv("XDG_RUNTIME_DIR")
    if base and Path(base).is_absolute() and private(Path(base)):
        return Path(base) / "yanzi"
    # A non-interactive login may lack XDG_RUNTIME_DIR on the same host.
    standard = Path("/run/user") / str(os.getuid())
    if not os.getenv("TMPDIR") and private(standard):
        return standard / "yanzi"
    return Path(tempfile.gettempdir())


def private(path):
    try:
        st = path.lstat()
        return (
            not path.is_symlink()
            and path.is_dir()
            and st.st_uid == os.getuid()
            and st.st_mode & 0o077 == 0
        )
    except OSError:
        return False


@contextmanager
def lock(root, name, *, wait=True):
    with (root / name).open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield


def tm(root, *args, env=None):
    return subprocess.run(
        ["tmux", "-S", root / "mux", *args],
        stdin=subprocess.DEVNULL,
        text=True,
        env=env,
        capture_output=True,
        check=True,
        timeout=4,
        errors="replace",
    ).stdout.rstrip("\n")


def windows(root, details=False):
    # Title is untrusted. Keep it last and never interpolate it into a command.
    rows = tm(
        root,
        "list-panes",
        "-a",
        "-f",
        "#{==:#{pane_id},#{@main_pane}}",
        "-F",
        "#{window_id}|#{pane_id}|#{@host}|#{window_active}|#{@preview}|#{@agents}|"
        "#{pane_dead}|#{@FOLLOW}|#{@resume}|#{pane_title}",
    )
    result = []
    for row in rows.split("\n"):
        parts = row.split("|", 9)
        if len(parts) != 10:
            continue
        wid, main, host, active, preview, local, dead, follow, sid, title = parts
        if (
            host not in HOSTS
            or not re.fullmatch(r"@\d+", wid)
            or not re.fullmatch(r"%\d+", main)
        ):
            continue
        result.append(
            Window(
                wid,
                main,
                host,
                active == "1",
                preview == "1",
                local == "1",
                dead == "1",
                follow,
                sid,
                indexes.clean(title),
            )
        )
    if details:
        from yanzi_cli.workspace.turn_status import populate

        populate(result, Path((root / "codex-home").read_text()))
        for w in result:
            if not w.label and w.sid:
                with suppress(OSError, ValueError):
                    sid, label = (
                        (scope.directory(root, w.main) / "caption")
                        .read_text()
                        .split("\n", 1)
                    )
                    if sid == w.sid:
                        w.label = indexes.clean(label)
    return sorted(result, key=lambda w: int(w.wid[1:]))


def validate(root):
    if not private(root) or not re.fullmatch(r"yanzi-[a-z0-9_]{8}", root.name):
        return False
    sock = root / "mux"
    if sock.is_symlink() or not sock.is_socket() or sock.stat().st_uid != os.getuid():
        return False
    marker = root / "identity"
    return (
        marker.is_file()
        and not marker.is_symlink()
        and marker.stat().st_size < 128
        and marker.read_text() == f"{root.name}:{sock.stat().st_ino}"
    )


def inspect(root):
    if not validate(root) or tm(root, "show", "-gqv", "@workspace") != root.name:
        raise ValueError("Invalid workspace")
    return bool(tm(root, "list-clients", "-F", "#{client_pid}"))


def refused(root):
    # Timeouts, missing permissions and malformed entries are not evidence
    # of a dead workspace. Only ECONNREFUSED permits an explicit cleanup.
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(0.15)
        try:
            client.connect(str(root / "mux"))
        except ConnectionRefusedError:
            return True
    return False


def discover(*, stale=None, clean=False):
    found = []
    for root in runtime().glob("yanzi-????????"):
        try:
            if not validate(root):
                continue
            if refused(root):
                if stale is not None:
                    stale.append(root.name)
                if clean:
                    with (
                        lock(root, "client", wait=False),
                        lock(root, "operations", wait=False),
                    ):
                        if validate(root) and refused(root) and validate(root):
                            shutil.rmtree(root)
                continue
            if not (root / "persistent").exists() and stale is None:
                continue
            attached = inspect(root)
            rows = [w for w in windows(root, True) if not w.dead]
            if not rows:
                continue
            focus = next((w for w in rows if w.active), rows[0])
            cwd = tm(root, "display", "-pt", focus.main, "#{pane_current_path}")
            found.append(
                Workspace(
                    root,
                    attached,
                    len(rows),
                    sum(w.state in WAITING for w in rows),
                    indexes.clean(Path(cwd).name),
                )
            )
        except ISSUES:
            continue
    return sorted(found, key=lambda w: (w.attached, w.root.name))


def send(root, main, msg):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s, suppress(OSError):
        s.settimeout(0.12)
        s.sendto(msg, str(scope.directory(root, main) / "side"))


def erase_layer(root, main):
    # Wait only when a direct image exists. tmux suppresses passthrough
    # from an invisible pane, so deletion must precede the window switch.
    marker = scope.directory(root, main) / "kitty"
    if not marker.exists():
        return False
    send(root, main, b"suspend")
    until = time.monotonic() + 0.35
    while marker.exists() and time.monotonic() < until:
        time.sleep(0.005)
    return True


@contextmanager
def image_overlay(root, main):
    hidden = erase_layer(root, main)
    try:
        yield
    finally:
        if hidden and (root / "mux").is_socket():
            with suppress(*ISSUES):
                if tm(root, "display", "-pt", main, "#{window_active}") == "1":
                    send(root, main, b"resume")


def promote(root):
    if not (root / "persistent").exists():
        tm(
            root,
            "set",
            "-g",
            "destroy-unattached",
            "off",
            ";",
            "set",
            "-g",
            "@persistent",
            "1",
        )
        (root / "persistent").touch(mode=0o600)
        return True
    return False


def register(root, spec, wid, main, picker=None):
    folder = scope.directory(root, main)
    folder.mkdir(mode=0o700)
    if picker:
        settings.atomic(folder / "picker.json", json.dumps(picker))
    # Keep the untrusted title out of tmux format strings. Only use a
    # caption for the exact resumed session, never for another thread.
    if indexes.ID.fullmatch(spec.sid):
        with suppress(OSError, ValueError, sqlite3.Error):
            # The picker already read the index. Only a direct resume may
            # need a lookup, and it must match the exact UUID.
            label = spec.caption or next(
                (r.title for r in AGENTS[spec.host].index() if r.sid == spec.sid), ""
            )
            if label and label != spec.sid[:8]:
                settings.atomic(
                    folder / "caption", spec.sid + "\n" + indexes.clean(label)
                )
    args = []
    for key, value in (
        ("main_pane", main),
        ("host", spec.host),
        ("standalone", int("--no-daemon" in spec.command)),
        ("agents", int(spec.local)),
        ("sidebar", int(spec.sidebar)),
        ("resume", spec.sid if indexes.ID.fullmatch(spec.sid) else ""),
    ):
        args += ["set", "-w", "-t", wid, "@" + key, str(value), ";"]
    tm(root, *args, "set", "-p", "-t", main, "remain-on-exit", "on")
    if tm(root, "display", "-pt", main, "#{pane_dead}") == "1":
        raise ValueError("Agent exited during startup")


def activate(root, target, *, reading=False, connected=True, rows=None):
    # Key tables and gesture buffers belong to the client, never to a hidden view.
    table = "preview" if target.preview else "root"
    args = []
    for w in rows if rows is not None else windows(root):
        if w.active and w.wid != target.wid:
            erase_layer(root, w.main)
            send(root, w.main, b"pause")
    for key in (
        "OUT_LAST",
        "OUT_COUNT",
        "OUT_PRESS",
        "OUT_INSERT",
        "NATIVE_PRESS",
        "SIDE_CLICK",
        "MOUSE_MARK",
        "REPEAT",
        "TURN_TITLE",
        "TURN",
    ):
        args += ["setenv", "-gu", "YANZI_" + key, ";"]
    for name, value in (("MAIN", target.main), ("HOST", target.host)):
        args += ["setenv", "-g", "YANZI_" + name, value, ";"]
    args += ["select-window", "-t", target.wid, ";", "set", "-g", "key-table", table]
    if connected:
        args += [";", "switch-client", "-T", table]
    tm(root, *args)
    previous = (
        (root / "recent").read_text().split() if (root / "recent").exists() else []
    )
    settings.atomic(
        root / "recent",
        " ".join([target.wid] + [x for x in previous if x != target.wid][:100]),
    )
    send(root, target.main, b"resume")
    if reading and not target.preview and connected:
        env = dict(os.environ, YANZI_MAIN=target.main, YANZI_HOST=target.host)
        subprocess.run(
            [sys.executable, "-I", LAB / "control.py", "mode.preview"],
            env=env,
            timeout=4,
            capture_output=True,
        )


def badges(root, rows):
    waiting = sum(w.state in WAITING for w in rows)
    updates = []
    for i, w in enumerate(rows, 1):
        other = waiting - int(w.state in WAITING)
        suffix = f" · ⚠{other}" if other else ""
        badge = f"[{i}/{len(rows)}{suffix}] " if len(rows) > 1 else ""
        updates += [
            "set",
            "-w",
            "-t",
            w.wid,
            "@badge",
            badge,
            ";",
            "set",
            "-w",
            "-t",
            w.wid,
            "@warn",
            str(int(other > 0)),
            ";",
        ]
    if updates:
        tm(root, *updates[:-1])


def resume_existing(root, host, sid):
    with lock(root, "operations"):
        match = next(
            (
                w
                for w in windows(root, True)
                if w.host == host and w.sid == sid and not w.dead
            ),
            None,
        )
        if not match:
            return False
        if not match.active:
            activate(root, match, reading=True)
        return True


def spawn(root, spec, cwd, picker=None, *, staged=False):
    """Create a hidden candidate. It cannot change focus or persistence."""
    from yanzi_cli.workspace import projects

    projects.track(root, cwd)
    command = STANDBY if staged and spec.sid else spec.command
    wid, main = tm(
        root,
        "new-window",
        "-dP",
        "-F",
        "#{window_id} #{pane_id}",
        "-c",
        cwd.replace("#", "##"),
        "-e",
        "YANZI_HOST=" + spec.host,
        "--",
        *command,
    ).split()
    try:
        register(root, spec, wid, main, picker)
    except Exception:
        with suppress(*ISSUES):
            tm(root, "kill-window", "-t", wid)
        shutil.rmtree(scope.directory(root, main), ignore_errors=True)
        raise
    return wid, main


def require_ready(root, panes, timeout=6):
    """Require a live primary pane with a rendered screen before retiring anything."""
    if not panes:
        return
    start = time.monotonic()
    ready = set()
    while time.monotonic() - start < timeout:
        alive = {w.main: w for w in windows(root, any(panes.values())) if not w.dead}
        if not alive.keys() >= panes.keys():
            raise ValueError("Agent exited during startup")
        for main, sid in panes.items():
            if sid and not (alive[main].live_thread and alive[main].sid == sid):
                ready.discard(main)
            elif main not in ready:
                text = tm(root, "capturep", "-p", "-t", main)
                if (
                    sid
                    and "retry" in text
                    and "fork" in text
                    and "Close it there" in text
                ):
                    raise ValueError("Session locked in another client")
                if text.strip():
                    ready.add(main)
        if len(ready) == len(panes) and time.monotonic() - start >= 0.35:
            return
        time.sleep(0.06)
    raise ValueError("Agent did not render a screen")


def remove_window(root, target):
    # Include any parked native Side window belonging to this primary pane.
    parked = tm(root, "list-windows", "-F", "#{window_id} #{@owner}").splitlines()
    for row in parked:
        if row.split()[1:] == [target.main]:
            with suppress(*ISSUES):
                tm(root, "kill-window", "-t", row.split()[0])
    tm(root, "kill-window", "-t", target.wid)
    shutil.rmtree(scope.directory(root, target.main), ignore_errors=True)


def create(root, spec, cwd, *, picker=None, replace=None):
    from yanzi_cli.workspace import sessions

    with lock(root, "operations"):
        previous = None
        if replace:
            rows = windows(root, True)
            previous = next(
                (
                    w
                    for w in rows
                    if w.active and not w.dead and (w.main, w.sid) == replace
                ),
                None,
            )
            if not previous:
                raise ValueError("Active window changed")
            if spec.sid:
                existing = next(
                    (
                        w
                        for w in rows
                        if w.host == spec.host and w.sid == spec.sid and not w.dead
                    ),
                    None,
                )
                if existing:
                    if not existing.active:
                        activate(root, existing, reading=True, rows=rows)
                    return False
        wid, main = spawn(root, spec, cwd, picker)
        try:
            if previous:
                require_ready(root, {main: spec.sid if spec.local else ""})
            else:
                time.sleep(0.09)
            rows = windows(root, True)
            target = next((w for w in rows if w.main == main and not w.dead), None)
            if not target:
                raise ValueError("Agent exited during startup")
            if previous and not any(
                w.active
                and w.main == previous.main
                and w.sid == previous.sid
                and not w.dead
                for w in rows
            ):
                raise ValueError("Active session changed")
            first = not previous and promote(root)
            activate(root, target, rows=rows)
        except Exception:
            with suppress(*ISSUES):
                tm(root, "kill-window", "-t", wid)
            shutil.rmtree(scope.directory(root, main), ignore_errors=True)
            raise
        if previous:
            remove_window(root, previous)
            rows = windows(root, True)
        badges(root, rows)
        if first:
            tr = sessions.translator(os.getenv("YANZI_LANG"))
            tm(
                root,
                "display",
                tr(
                    "yanzi · 已留驻，断线后可接回",
                    "yanzi · Persistent · reconnect with yanzi",
                ),
            )
        with suppress(OSError):
            settings.atomic(sessions.state_file(), spec.host + "\n")
        return True


def destroy(root):
    from yanzi_cli.workspace import projects

    # Never stop a shared Agent daemon.
    # tmux signals its run-shell jobs during shutdown. The last pane hook
    # must outlive that signal, including when nobody is attached.
    old = {
        sig: signal.signal(sig, signal.SIG_IGN)
        for sig in (signal.SIGTERM, signal.SIGHUP)
    }
    try:
        if (root / "mux").is_socket():
            try:
                tm(root, "kill-server")
            except ISSUES:
                with socket.socket(socket.AF_UNIX) as probe:
                    probe.settimeout(0.2)
                    try:
                        probe.connect(str(root / "mux"))
                    except (FileNotFoundError, ConnectionRefusedError):
                        pass
                    else:
                        return
        projects.cleanup(root)
        shutil.rmtree(root, ignore_errors=True)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def close(root, main, expected=None, *, dead=False):
    with lock(root, "operations"):
        rows = windows(root)
        target = next((w for w in rows if w.main == main), None)
        if not target or (dead and not target.dead):
            return
        if expected is not None and [w.main for w in rows] != expected:
            raise ValueError("Window list changed")
        others = [w for w in rows if w.main != main and not w.dead]
        if expected is not None or not others:
            destroy(root)
            return
        if target.active:
            recent = (root / "recent").read_text().split()
            prev = next(
                (w for wid in recent for w in others if w.wid == wid), others[0]
            )
            activate(root, prev, connected=bool(tm(root, "list-clients")))
        remove_window(root, target)
        badges(root, windows(root, True))


def client_env():
    return {
        **{k: os.environ.get(k, "") for k in CLIENT_KEYS},
        "YANZI_CLIENT_WEB": str(int(web.client_web())),
    }


def reconnect(root):
    env = client_env()
    settings.atomic(root / "terminal.json", json.dumps(env))
    args = []
    for k, v in env.items():
        args += ["setenv", "-u", k, ";"]
        args += ["setenv", "-g", k, v, ";"] if v else ["setenv", "-gu", k, ";"]
    tm(root, *args, "set", "-g", "@client_web", env["YANZI_CLIENT_WEB"])
    rows = windows(root, True)
    for w in rows:
        send(root, w.main, b"terminal")
    target = next((w for w in rows if w.active and not w.dead), None)
    if not target:
        raise ValueError("No active window")
    activate(root, target, connected=False)
    badges(root, rows)


def attach(root, first=False, *, rollback=None, incomplete=False):
    # Import the poller and its dependencies before the client starts. No
    # later update of a source checkout should change this parent's code.
    from yanzi_cli.workspace import restart
    from yanzi_cli.workspace.turn_status import wait_for_client

    with lock(root, "client", wait=False):
        if inspect(root):
            raise ValueError("Already attached")
        (root / "reload.json").unlink(missing_ok=True)
        (root / "reload-supported").touch(mode=0o600)
        if not first:
            with lock(root, "operations"):
                reconnect(root)
                if rollback and not rollback["persistent"]:
                    tm(root, "set", "-gu", "@persistent")
                    (root / "persistent").unlink(missing_ok=True)
        child = None

        stopped = False

        def stop(*_):
            nonlocal stopped
            stopped = True
            if child and child.poll() is None:
                child.terminate()

        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, stop)
        try:
            child = subprocess.Popen(
                ["tmux", "-S", root / "mux", "attach", "-E", "-t", "codex"]
            )
            if rollback or incomplete:
                from yanzi_cli.workspace.i18n import translator

                tr = translator(settings.language(settings.load()))
                for _ in range(40):
                    if child.poll() is not None:
                        break
                    if tm(root, "list-clients"):
                        tm(
                            root,
                            "display",
                            "-d",
                            "3500",
                            tr(
                                "部分窗口未确认恢复，请按 F6 → A 检查",
                                "Some windows may not have resumed. Check F6 → A.",
                            )
                            if incomplete
                            else tr(
                                "重载失败，已返回原工作区",
                                "Reload failed. Original workspace kept.",
                            ),
                        )
                        break
                    time.sleep(0.025)
            code = wait_for_client(child, root, Path((root / "codex-home").read_text()))
            if not stopped and code == 0 and (root / "reload.json").exists():
                with lock(root, "operations"):
                    return restart.pending(root)
            return code
        finally:
            if root.exists():
                with suppress(FileNotFoundError), lock(root, "operations"):
                    if not (root / "persistent").exists():
                        destroy(root)


def start(spec, opts, *, directory="", picker=None, restore=None):
    from yanzi_cli.workspace import projects, restart, sessions

    base = runtime()
    base.mkdir(mode=0o700, exist_ok=True)
    if base.name == "yanzi" and not private(base):
        raise ValueError("Unsafe runtime directory")
    root = Path(tempfile.mkdtemp(dir=base, prefix="yanzi-"))
    starting = True
    try:
        lab = restart.pin(root, LAB)
        if restore:
            restart.preflight(lab)
        projects.track(root, directory)
        sock = str(root / "mux")
        if len(os.fsencode(sock)) > 85:
            raise ValueError("Runtime directory too long for a tmux socket")
        keys = settings.load_keys()
        settings.snapshot(sock, opts, keys)
        settings.atomic(
            root / "codex-home",
            str(Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()),
        )
        source = (lab / "tmux.conf").read_text().partition("# BEGIN click")[0]
        source += 'set -as terminal-features ",*:hyperlinks"\n'
        if os.getenv("YANZI_BROWSER") == "1":
            source += 'set -as terminal-features ",xterm*:sixel,RGB"\n'
        source += settings.bindings(
            opts, spec.host, spec.local, spec.sidebar, keys, lab=lab
        )
        source += (lab / "sidebar.conf").read_text()
        if spec.picker:
            source += settings.localize((lab / "picker.conf").read_text(), opts)
        source += "set -g set-titles off\nset -g status-interval 2\n"
        source += "set -g status " + ("on" if opts["hints"] else "off") + "\n"
        source += "set -g @workspace " + root.name + "\n"
        source += "set -g @client_web " + client_env()["YANZI_CLIENT_WEB"] + "\n"
        cfg = root / "tmux.conf"
        cfg.write_text(source)
        env = dict(
            os.environ,
            YANZI=str(lab),
            YANZI_PYTHON=sys.executable,
            YANZI_SOCKET=sock,
            YANZI_HOST=spec.host,
            YANZI_MAIN="%0",
            YANZI_CLIENT_WEB=client_env()["YANZI_CLIENT_WEB"],
        )
        cols, lines = os.get_terminal_size()
        wid, main = tm(
            root,
            "-f",
            cfg,
            "new-session",
            "-dP",
            "-F",
            "#{window_id} #{pane_id}",
            "-s",
            "codex",
            "-x",
            str(cols),
            "-y",
            str(lines),
            "--",
            *(STANDBY if restore and spec.sid else spec.command),
            env=env,
        ).split()
        settings.atomic(root / "identity", f"{root.name}:{Path(sock).stat().st_ino}")
        register(root, spec, wid, main, picker)
        settings.atomic(root / "recent", wid)
        host, incomplete = (
            restart.complete(root, *restore) if restore else (spec.host, False)
        )
        with suppress(OSError):
            settings.atomic(sessions.state_file(), host + "\n")
        starting = False
        return attach(root, first=True, incomplete=incomplete)
    except BaseException:
        if starting or not (root / "persistent").exists():
            destroy(root)
        raise


if __name__ == "__main__":
    root = Path(os.environ["YANZI_SOCKET"]).parent
    with suppress(*ISSUES):
        close(root, sys.argv[1], dead=True)
