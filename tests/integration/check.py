"""Offline integration checks with private history, tmux and browser recorders."""

import fcntl
import json
import os
import pty
import select
import signal
import struct
import subprocess as sp
import sys
import tempfile
import termios
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cairo


def fixture(root):
    home = root / "home"
    home.mkdir()
    (root / "sample-dir").mkdir()
    (root / "sample-dir" / "DIR_OK.txt").touch()
    (root / "report.md").write_text("PROBE_OK\n")
    (root / "中文 说明.md").write_text("SECOND_OK\n")
    (home / "config.toml").write_text(f'''check_for_update_on_startup = false
model = "offline-demo"
model_provider = "local-test"
[model_providers.local-test]
name = "offline"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
requires_openai_auth = false
[projects."{root}"]
trust_level = "trusted"
[tui]
fullscreen_transcript = true
screen_reader_detection_done = true
''')
    (root / "page.html").write_text("<h1>HTML_OK</h1><p>Static page</p>")
    for kind in ("pdf", "png"):
        surface = (
            cairo.PDFSurface(str(root / "plot.pdf"), 240, 160)
            if kind == "pdf"
            else cairo.ImageSurface(cairo.FORMAT_RGB24, 240, 160)
        )
        ctx = cairo.Context(surface)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        ctx.set_source_rgb(0.2, 0.4, 0.65)
        ctx.arc(125, 80, 40, 0, 6.284)
        ctx.fill()
        if kind == "png":
            surface.write_to_png(str(root / "plot.png"))
        else:
            ctx.show_page()
        surface.finish()
    t = datetime.now(UTC)
    stamp = t.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    sid = str(getattr(uuid, "uuid7", uuid.uuid4)())
    dest = (
        home
        / "sessions"
        / t.strftime("%Y/%m/%d")
        / f"rollout-{t:%Y-%m-%dT%H-%M-%S}-{sid}.jsonl"
    )
    dest.parent.mkdir(parents=True)
    msg = f"""- [ReportLabel](<{root}/report.md>)
- [中文标签](<{root}/中文 说明.md>)
- [NoAngle]({root}/report.md)
- BarePath {root}/report.md
- Code `{root}/report.md`
- [PDFLabel](<{root}/plot.pdf>)
- [PNGLabel](<{root}/plot.png>)
- [HTMLLabel](<{root}/page.html>)
- FolderPath {root}/sample-dir/
- [FolderLabel](<{root}/sample-dir/>)
- [WebLabel](https://example.org/)"""
    with dest.open("w") as f:

        def rec(kind, **payload):
            print(
                json.dumps({"timestamp": stamp, "type": kind, "payload": payload}),
                file=f,
            )

        rec(
            "session_meta",
            id=sid,
            timestamp=stamp,
            cwd=str(root),
            originator="codex_cli_rs",
            cli_version="0.180.0",
            source="cli",
            model_provider="local-test",
        )
        rec(
            "response_item",
            type="message",
            role="user",
            content=[{"type": "input_text", "text": "Link test"}],
        )
        rec(
            "event_msg",
            type="user_message",
            message="Link test",
            images=[],
            local_images=[],
            text_elements=[],
        )
        rec(
            "response_item",
            type="message",
            role="assistant",
            content=[{"type": "output_text", "text": msg}],
        )
        rec("event_msg", type="agent_message", message=msg)
    env = {
        "HOME": str(home),
        "CODEX_HOME": str(home),
        "USER": os.environ["USER"],
        "LANG": "C.UTF-8",
        "LC_MESSAGES": "zh_CN.UTF-8",
        "TERM": "xterm-256color",
        "SHELL": "/bin/sh",
        "PATH": "/usr/bin:/bin",
    }
    return env, sid


LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"


def run(mode, ssh=False):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture(root)
        if ssh:
            env.update(SSH_TTY="/dev/pts/1", SSH_CONNECTION="127.0.0.1 2 127.0.0.1 22")
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        if mode in ("web", "browser", "ssh"):
            fake = root / "xdg-open"
            fake.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@" >> "$HOME/urls"\n')
            fake.chmod(0o700)
            env.update(PATH=d + ":" + env["PATH"], DISPLAY=":987")
            if mode in ("browser", "ssh"):
                prefs = root / "home/.config/yanzi/settings.json"
                prefs.parent.mkdir(parents=True)
                prefs.write_text(
                    json.dumps({"terminal_browser": [str(fake), "--text"]})
                )
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(d)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 37, 150, 0, 0))
            os.execve(LAB / "yanzi", ["yanzi", "--no-daemon", "resume", sid], env)
        buf = b""

        def drain():
            nonlocal buf
            if fd < 0:
                return
            while select.select([fd], [], [], 0.01)[0]:
                try:
                    b = os.read(fd, 65536)
                except OSError:
                    break
                if not b:
                    break
                buf = (buf + b)[-65536:]

        def until(test, timeout=4):
            start = time.monotonic()
            while time.monotonic() - start < timeout:
                drain()
                if test():
                    return True
                time.sleep(0.06)
            return False

        def tm(*args):
            return sp.run(
                ["tmux", "-S", sock, *args],
                check=False,
                env=env,
                capture_output=True,
                text=True,
                timeout=4,
            ).stdout.rstrip("\n")

        def capture(p="%0"):
            return tm("capture-pane", "-p", "-t", p)

        def click(tag, button=0):
            text = capture().splitlines()
            y = next(i for i, l in enumerate(text) if tag in l)
            x = text[y].index(tag)
            press = f"\x1b[<{button};{x + 1};{y + 1}"
            os.write(fd, (press + "M" + press + "m").encode())

        def panes():
            return tm(
                "list-panes", "-F", "#{pane_id} #{pane_pid} #{pane_current_command}"
            )

        sock = None
        try:
            assert until(lambda: list(root.glob("yanzi-*/mux"))), buf[-320:]
            sock = next(root.glob("yanzi-*/mux"))
            assert until(lambda: "ReportLabel" in capture()), (
                buf[-240:],
                capture()[:240],
            )
            click("ReportLabel")
            assert until(lambda: "PROBE_OK" in capture("%1")), (
                panes(),
                repr(buf[-360:]),
                tm("show", "-gqv", "@side_uri"),
                capture("%1")[:200],
                tm("show-messages")[:480],
            )
            time.sleep(0.45)
            drain()
            click("中文标签")
            assert until(lambda: "SECOND_OK" in capture("%1"), 1.5), (
                panes(),
                capture("%1")[:150],
                repr(buf[-180:]),
            )
            click(str(root) + "/report.md")
            assert until(lambda: "PROBE_OK" in capture("%1"), 1), (
                "bare",
                capture("%1")[:95],
                panes(),
                tm("show-messages")[:180],
            )
            pids = [int(tm("display", "-p", "#{pid}"))] + [
                int(row.split()[1]) for row in panes().splitlines()
            ]
            pids.extend(
                map(int, tm("list-clients", "-F", "#{client_pid}").splitlines())
            )
            if mode in ("web", "browser", "ssh"):
                logfile = root / "home/urls"
                tm("select-pane", "-t", "%0")
                tm("set-buffer", "NO_PASTE")
                os.write(fd, b"MY_DRAFT")
                assert until(lambda: "MY_DRAFT" in capture())
                if mode == "ssh":
                    # Even DISPLAY and terminal_browser must not win over SSH.
                    assert b";https://example.org/\033\\WebLabel" in buf
                    buf = b""
                    for button in (0, 0, 0, 16, 1, 2):
                        click("WebLabel", button)
                    time.sleep(0.55)
                    drain()
                    assert b"Open in your local browser" not in buf
                    assert not logfile.exists()
                    assert "MY_DRAFT" in capture() and "NO_PASTE" not in capture()
                    assert tm("save-buffer", "-") == "NO_PASTE"
                else:
                    click("WebLabel")
                    if mode == "web":
                        click("WebLabel")  # same target, no delayed double dispatch
                    expected = (["--text"] if mode == "browser" else []) + [
                        "https://example.org/"
                    ]
                    assert until(logfile.exists), (
                        repr(buf[-330:]),
                        capture()[:180],
                        tm("show-messages")[:265],
                    )
                    time.sleep(0.25)
                    assert logfile.read_text().splitlines() == expected, (
                        logfile.read_text()
                    )
                assert "PROBE_OK" in capture("%1") and "ReportLabel" in capture()
                assert len(panes().splitlines()) == 2
                os.close(fd)
                fd = -1
            if mode == "media":
                click(str(root) + "/sample-dir/")

                assert until(lambda: "DIR_OK.txt" in capture("%1")), capture("%1")[:300]
                click("NoAngle")
                assert until(lambda: "PROBE_OK" in capture("%1"))
                for tag, filename in [
                    ("PDFLabel", "plot.pdf"),
                    ("PNGLabel", "plot.png"),
                    ("HTMLLabel", "page.html"),
                ]:
                    click(tag)
                    assert until(
                        lambda filename=filename: (
                            filename in capture("%1").splitlines()[1]
                        ),
                        3,
                    ), (
                        tag,
                        capture()[:576],
                        tm("capture-pane", "-t", "%0", "-pH")[:300],
                        capture("%1")[:200],
                    )
                    pane = capture("%1")
                    tabs = pane.splitlines()[0]
                    assert tabs.count("×") >= 2 and Path(filename).suffix in tabs, tabs
                    assert "失败" not in pane and "错误" not in pane
                    # In Insert, the inactive Side only shows its label. Check
                    # the hints both in the pane and with the preview focused.
                    inactive = tm("display", "-p", "#{E:status-format[0]}").partition("│")[2]
                    assert "Side" in inactive and "? 帮助" not in inactive
                    hints = tm("show", "-p", "-t", "%1", "-v", "@side_hints")
                    assert "? 帮助" in hints and "c 路径" in hints
                    assert "? 帮助" not in pane
                    if tag != "PNGLabel":
                        assert "p 正文" in hints
                    assert "ReportLabel" in capture() and pane.count("▀") > 20, (
                        tag,
                        pane[:230],
                    )
                tm("send-keys", "-t", "%1", "q")
                assert until(
                    lambda: tm("display", "-p", "#{window_zoomed_flag}") == "1"
                )
                click("ReportLabel")
                assert until(
                    lambda: (
                        "PROBE_OK" in capture("%1")
                        and tm("display", "-p", "#{window_zoomed_flag}") == "0"
                    )
                )

                def empty():
                    return (
                        tm("display", "-p", "#{window_zoomed_flag} #{pane_id}")
                        == "1 %0"
                    )

                for _ in range(8):
                    if empty():
                        break
                    tm("send-keys", "-t", "%1", "x")
                    time.sleep(0.09)
                assert until(empty)
                assert len(panes().splitlines()) == 2
                assert not list((sock.parent / "w0" / "cache").glob("side-*/*"))
                assert not list(sock.parent.rglob("pane.json"))
                time.sleep(0.45)
                drain()
                click("ReportLabel")
                assert until(lambda: "PROBE_OK" in capture("%1") and not empty())
                assert int(tm("display", "-p", "-t", "%1", "#{pane_pid}")) == pids[2]
                tm("send-keys", "-t", "%0", "C-d", "C-d")
            if mode == "hangup":
                os.close(fd)
                fd = -1
            elif mode == "exit":
                tm("send-keys", "-t", "%0", "C-d", "C-d")
            elif mode == "kill":
                os.kill(pids[1], signal.SIGKILL)
            elif mode == "term":
                os.kill(pid, signal.SIGTERM)
            elif mode == "detach":
                tm("detach-client")
            assert until(
                lambda: (
                    not sock.parent.exists()
                    and not any(Path("/proc", str(p)).exists() for p in pids)
                )
            ), (panes(), pids, [p for p in pids if Path("/proc", str(p)).exists()])
            assert not list(root.glob("side-*")) and not list(root.glob("codex-pane-*"))
            print("PASS", mode, flush=True)
        finally:
            if sock and sock.exists():
                tm("kill-server")
            if fd >= 0:
                os.close(fd)
            os.waitpid(pid, 0)
            time.sleep(0.2)


def appserver():
    """Compare structured history against the exact same offline tmux fixture."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture(root)
        env.update(TMPDIR=d)
        with sp.Popen(
            ["/usr/bin/codex", "app-server", "--listen", "stdio://"],
            cwd=d,
            env=env,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            stderr=sp.DEVNULL,
            bufsize=0,
        ) as proc:

            def rpc(seq, method, **params):
                msg = {"jsonrpc": "2.0", "method": method, "params": params}
                if seq is not None:
                    msg["id"] = seq
                proc.stdin.write((json.dumps(msg) + "\n").encode())
                if seq is None:
                    return
                deadline = time.monotonic() + 8
                while (
                    time.monotonic() < deadline
                    and select.select(
                        [proc.stdout], [], [], max(0, deadline - time.monotonic())
                    )[0]
                ):
                    line = proc.stdout.readline()
                    if not line:
                        break
                    res = json.loads(line)
                    if res.get("id") == seq:
                        assert "result" in res, res.get("error")
                        return res["result"]
                raise TimeoutError(method)

            try:
                rpc(
                    1,
                    "initialize",
                    clientInfo={"name": "yanzi_check", "version": "0.1"},
                )
                rpc(None, "initialized")
                threads = rpc(2, "thread/list", modelProviders=["local-test"])
                assert any(t["id"] == sid for t in threads["data"])
                assert rpc(3, "thread/read", threadId=sid)["thread"]["id"] == sid
                turns = rpc(4, "thread/turns/list", threadId=sid, itemsView="full")[
                    "data"
                ]
                messages = [
                    x["text"]
                    for turn in turns
                    for x in turn["items"]
                    if x["type"] == "agentMessage"
                ]
                assert any(
                    f"[FolderLabel](<{root}/sample-dir/>)" in m
                    and f"[中文标签](<{root}/中文 说明.md>)" in m
                    for m in messages
                ), messages
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=4)
                except sp.TimeoutExpired:
                    proc.kill()
                    raise
        print("PASS app-server")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable assertions")
    modes = (
        "app-server",
        "web",
        "browser",
        "ssh",
        "media",
        "exit",
        "kill",
        "hangup",
        "term",
        "detach",
    )
    for mode in sys.argv[1:] or modes:
        if mode not in modes:
            sys.exit("unknown case")
        if mode == "app-server":
            appserver()
        else:
            run(mode, mode in ("detach", "ssh"))
