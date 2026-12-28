"""Drive real tmux clients, two local Codex fixtures and stand-in agy/Claude."""

import os
import runpy
import sqlite3
import tempfile
import time
from pathlib import Path

util = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
Terminal = util["Terminal"]
F6 = b"\x1b[17~"


def run(root, env):
    t = Terminal(root, env, ["--agy", "new"])

    def fmt(pattern):
        return t.tm("display", "-p", pattern).strip()

    def wait(pattern):
        t.wait(
            lambda _: pattern in fmt("#{@main_pane}/#{@host}/#{@preview}/#{@badge}"), 4
        )

    def key(k):
        t.buf = b""
        os.write(t.fd, k)
        time.sleep(0.16)
        t.read()

    def popup(k, label):
        key(k)
        t.wait(lambda _: label.encode() in t.buf, 4)

    def side(pane):
        return t.tm("capture-pane", "-pt", pane)

    def document(pane, name, line):
        folder = root / name
        folder.mkdir(exist_ok=True)
        path = folder / "same.py"
        path.write_text("".join(f"# {name}-{i:03}\n" for i in range(1, 201)))
        t.tm("set", "-w", "@side_uri", str(path) + ":" + str(line))
        t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
        t.wait(lambda _: f"{name}-{line:03}" in side(pane))

    def pids():
        return t.tm("list-panes", "-a", "-F", "#{pane_id}:#{pane_pid}")

    def reconnect():
        nonlocal t
        t = Terminal(root, {**env, "SSH_CLIENT": "fixture"}, [])
        t.wait(lambda _: b"Reattach" in t.buf, 4)
        key(b"\r")
        t.wait(lambda _: fmt("#{session_attached}") == "1")

    def disconnect():
        os.close(t.fd)
        os.waitpid(t.pid, 0)

    try:
        t.wait(lambda s: "READY" in s)
        wait("%0/agy//")
        key(b"A<>draft")
        assert "A<>draft" in t.read()
        key(F6)
        wait("%0/agy/1/")
        popup(b"<", "Single window")
        popup(b"A", "Agent windows")
        assert b"New session" in t.buf
        popup(b"n", "Claude Code")
        popup(b"\x1b", "Agent windows")
        assert not (t.sock.parent / "persistent").exists()
        popup(b"n", "Claude Code")
        popup(b"r", "Projects")
        popup(b"\x1b", "Agent windows")
        popup(b"n", "Claude Code")
        key(b"l")
        key(b"\r")
        wait("%1/codex//[2/2]")
        t.wait(lambda _: "offline-demo" in t.tm("capturep", "-p"), 6)
        print("PASS agy to Codex")
        key(F6)
        wait("%1/codex/1/")
        key(b"t")
        t.wait(lambda _: fmt("#{window_panes}") == "2")
        key(b"<")
        wait("%0/agy/1/[1/2]")
        key(b"t")
        t.wait(lambda _: fmt("#{window_panes}") == "2")
        key(b">")
        wait("%1/codex/1/[2/2]")
        assert fmt("#{pane_id}") == "%2"
        assert (t.sock.parent / "w1/side").is_socket() and (
            t.sock.parent / "w0/side"
        ).is_socket()
        document("%2", "alpha", 120)
        key(b"jj")
        anchor = side("%2").splitlines()[2:8]
        key(b"<")
        wait("%0/agy/1/[1/2]")
        document("%3", "beta", 17)
        assert "alpha-" not in side("%3")
        key(b">")
        wait("%1/codex/1/[2/2]")
        t.wait(lambda _: side("%2").splitlines()[2:8] == anchor)
        assert "beta-" not in side("%2")
        print(
            "PASS separate Side sockets, same filenames, independent positions and focus"
        )
        popup(b"A", "Agent windows")
        popup(b"n", "Claude Code")
        key(b"\r")
        wait("%4/codex//[3/3]")
        t.wait(lambda _: "offline-demo" in t.tm("capturep", "-p"))
        key(F6)
        wait("%4/codex/1/")
        popup(b"A", "Agent windows")
        popup(b"n", "Claude Code")
        key(b"l")
        other=root/"Other project"
        other.mkdir()
        popup(b"p", "Tab Complete")
        key(b"Oth\t\r")
        wait("%5/claude//[4/4]")
        assert fmt("#{pane_current_path}")==str(other)
        assert len(t.tm("list-windows").splitlines()) == 4
        # A second client can browse but cannot steal an attached workspace.
        other = Terminal(root, env, [])
        try:
            other.wait(lambda _: b"Attached" in other.buf)
            os.write(other.fd, b"\r")
            other.wait(lambda _: b"Already attached" in other.buf)
            assert fmt("#{session_attached}") == "1"
            os.write(other.fd, b"q")
        finally:
            os.close(other.fd)
            os.waitpid(other.pid, 0)
        print("PASS mixed host windows and concurrent attach protection")
        key(F6)
        popup(b"A", "Agent windows")
        key(b"/agy")
        key(b"\r")
        wait("%0/agy/1/[1/4]")
        popup(b"A", "Agent windows")
        key(b"4")
        wait("%5/claude/1/[4/4]")
        popup(b"A", "Agent windows")
        popup(b"\x1bQ", "Detach and keep")
        key(b"\x1b")
        t.wait(lambda _: b"PREVIEW" in t.buf, 3)
        popup(b"A", "Agent windows")
        key(b"1")
        wait("%0/agy/1/[1/4]")
        popup(b"Q", "Detach and keep")
        key(b"\x1b")
        t.wait(lambda _: b"PREVIEW" in t.buf, 3)
        before = pids()
        popup(b"Q", "Detach and keep")
        key(b"\r")
        disconnect()
        assert fmt("#{session_attached}") == "0"
        reconnect()
        assert pids() == before
        wait("%0/agy/1/[1/4]")
        assert fmt("#{@client_web}") == "1"
        disconnect()
        reconnect()
        assert pids() == before
        print("PASS detach, SSH reattach, PTY close and reconnect")
        key(b"i")
        wait("%0/agy//[1/4]")
        assert "A<>draft" in t.read()
        key(b"\r")
        wait("%5/claude/1/[3/3]")
        assert not (t.sock.parent / "w0").exists()
        assert (t.sock.parent / "w1/side").is_socket()
        assert side("%2").splitlines()[2:8] == anchor
        print("PASS native primary exit and last-used fallback, other Side intact")
        popup(b"A", "Agent windows")
        key(b"k")
        popup(b"x", "Confirm")
        key(b"y")
        wait("%5/claude/1/[2/2]")
        t.wait(lambda _: b"Persistent" in t.buf)
        key(b"\x1b<")
        wait("%1/codex/1/[1/2]")
        assert fmt("#{pane_id}") == "%2"
        popup(b"Q", "Detach and keep")
        popup(b"Q", "Confirm")
        key(b"y")
        t.wait(lambda _: not t.sock.parent.exists())
        print("PASS close one and close all")
    finally:
        if t.sock and t.sock.is_socket():
            print(
                "cleanup",
                t.tm(
                    "list-panes",
                    "-a",
                    "-F",
                    "#{window_id}:#{pane_id}:#{@main_pane}:#{@host}:#{@preview}:#{@badge}:#{pane_dead}",
                ),
                t.tm("show-messages")[:400],
                t.buf[-900:],
            )
            t.tm("kill-server")
        try:
            disconnect()
        except OSError:
            pass


def detached_exit(root, env):
    t = Terminal(root, env, ["--agy", "new"])
    t.wait(lambda s: "READY" in s)
    try:
        for k in (F6, b"A", b"d"):
            os.write(t.fd, k)
            time.sleep(0.32)
            t.read()
        t.wait(
            lambda _: t.tm("list-sessions", "-F", "#{session_attached}").strip() == "0"
        )
        t.tm("send-keys", "-t", "%0", "-X", "cancel")
        t.tm("send-keys", "-t", "%0", "Enter")
        t.wait(lambda _: not t.sock.parent.exists(), 5)
        print("PASS final agent exiting while detached removes server and files")
    finally:
        if t.sock and t.sock.exists():
            t.tm("kill-server")
        os.close(t.fd)
        os.waitpid(t.pid, 0)


def identities(root, env):
    # Use two verified offline thread IDs and simulate the native title transition.
    from uuid import uuid4

    ids = [str(uuid4()) for _ in range(2)]
    folder = root / "isolated"
    folder.mkdir()
    local, _ = util["fixture"](folder)
    local.update(TMPDIR=str(folder), TMUX_TMPDIR=str(folder))
    with sqlite3.connect(folder / "home/state_5.sqlite") as db:
        db.execute("CREATE TABLE threads(id,cwd,history_mode,rollout_path,title)")
        db.executemany(
            "INSERT INTO threads VALUES(?,?,'paginated','','title')",
            [(sid, str(folder)) for sid in ids],
        )
    fake = folder / "codex"
    fake.write_text("#!/bin/sh\necho READY\nread line\n")
    fake.chmod(0o700)
    local["PATH"] = str(folder) + ":" + local["PATH"]
    with Terminal(folder, local, ["--no-daemon", "new"]) as t:
        t.wait(lambda s: "READY" in s)

        def title(sid):
            t.tm("select-pane", "-t", "%0", "-T", sid)

        def show(name):
            path = root / f"{name}.txt"
            path.write_text(name)
            t.tm("set", "-w", "@side_uri", str(path))
            t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
            t.wait(lambda _: name in right())

        def right():
            return t.tm("capture-pane", "-pt", "%1")

        title(ids[0])
        show("THREAD_ONE")
        title(ids[1])
        show("THREAD_TWO")
        assert "THREAD_ONE" not in right()
        title(ids[0])
        t.wait(lambda _: "THREAD_ONE" in right() and "THREAD_TWO" not in right(), 6)
        print("PASS in-place Codex thread Side isolation")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        env, _ = util["fixture"](root)
        env.update(
            PATH=temp + ":" + env["PATH"],
            TMPDIR=temp,
            TMUX_TMPDIR=temp,
            LC_MESSAGES="C",
        )
        cfg = root / "home/.config/yanzi/settings.toml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('background=false\nlanguage="en"\n')
        for host in ["agy", "claude"]:
            exe = root / host
            exe.write_text("#!/bin/sh\necho READY\nread line\n")
            exe.chmod(0o700)
        run(root, env)
        detached_exit(root, env)
        identities(root, env)
