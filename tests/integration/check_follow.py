"""Exercise a delayed answer in an offline Codex TUI and a private tmux."""

import os
import runpy
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
F6 = b"\x1b[17~"
response = "\n\n".join(f"Paragraph {n}" for n in range(64)) + "\n\nLATEST_OK"


def exercise(case):
    paginated = case in ("output", "side", "older", "visual", "return", "search")
    reply, received, allow, done = fixture["responder"](response)
    with (
        tempfile.TemporaryDirectory() as d,
        HTTPServer(("127.0.0.1", 0), reply) as http,
    ):
        root = Path(d)
        home = root / "home"
        env, sid = fixture["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        if case == "side":
            env["SIDE_REMOTE"] = "1"
        profile = home / "config.toml"
        profile.write_text(
            profile.read_text().replace(
                "127.0.0.1:1/", f"127.0.0.1:{http.server_port}/"
            )
        )
        if paginated:
            # Start a real thread and seed enough scrollback for gg and Search.
            seed = "Earlier\n\n" * 72 + f"[ReportLabel]({root / 'report.md'})"
            first, _, ready, _ = fixture["responder"](seed)
            ready.set()
            http.RequestHandlerClass = first
            args = ["new", "--no-daemon"]
        else:
            # Older sessions have no turn status. Recovery must still work.
            args = ["--no-daemon", "resume", sid]
            history = next(home.rglob("rollout*.jsonl"))
            history.write_text(
                history.read_text().replace(
                    "- [ReportLabel]", r"Earlier\n" * 72 + "- [ReportLabel]"
                )
            )
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            with fixture["Terminal"](root, env, args) as t:

                def key(data):
                    os.write(t.fd, data)
                    time.sleep(0.22)
                    t.read()

                def click(label):
                    for y, line in enumerate(t.read().splitlines(), 1):
                        if label in line:
                            x = line.index(label) + 2
                            key(f"\033[<0;{x};{y}M\033[<0;{x};{y}m".encode())
                            return
                    raise AssertionError(label)

                def fmt(expr):
                    return t.tm("display", "-p", "-t", "%0", expr).strip()

                if paginated:
                    t.wait(lambda s: "›" in s)
                    key(b"PING_YANZI seed")
                    key(b"\r")
                t.wait(lambda s: "ReportLabel" in s)
                http.RequestHandlerClass = reply
                key(b"PING_YANZI")
                key(b"\r")
                t.wait(lambda _: received.is_set())
                key(b"KEEP_DRAFT")
                if case == "banner":
                    key(b"\033[<64;3;5M" * 2)
                else:
                    if case == "output":
                        click("PING_YANZI")
                    else:
                        key(F6)
                    t.wait(lambda _: fmt("#{E:@transcript}") == "1")
                    if paginated:
                        assert fmt("#{@FOLLOW}")
                        t.wait(lambda _: "进行中" in fmt("#{YANZI_TURN}"))
                    if case == "side":
                        click("ReportLabel")
                        t.wait(
                            lambda _: "PROBE_OK" in t.tm("capturep", "-p", "-t", "%1")
                        )
                    elif case in ("older", "return"):
                        key(b"gg")
                        t.wait(lambda _: not fmt("#{@FOLLOW}"))
                        if case == "return":
                            key(b"G")
                            t.wait(lambda _: bool(fmt("#{@FOLLOW}")))
                    elif case == "search":
                        key(b"/")
                        t.wait(lambda _: fmt("#{E:@finding}") == "1")
                    elif case == "visual":
                        key(b"v")
                    elif case == "early":
                        key(b"i")
                allow.set()
                t.wait(lambda _: done.is_set())
                if paginated:
                    t.wait(
                        lambda _: (
                            "已完成" in fmt("#{YANZI_TURN}")
                            and (
                                not fmt("#{@FOLLOW}")
                                if case in ("older", "visual", "search")
                                else fmt("#{@FOLLOW}").endswith(":completed")
                            )
                        )
                    )
                else:
                    t.wait(lambda _: "LATEST_OK" in history.read_text())
                if case in ("older", "visual", "search"):
                    assert "LATEST_OK" not in t.read()
                    if case == "search":
                        assert fmt("#{E:@finding}") == "1"
                        key(b"\033")
                        t.wait(lambda _: fmt("#{E:@transcript}") == "1")
                    elif case == "visual":
                        assert fmt("#{E:@selecting}") == "1"
                        key(b"\033")
                        t.wait(lambda _: fmt("#{E:@selecting}") == "0", 2)
                    else:
                        assert "Earlier" in t.read()
                    key(b"G")
                if case == "banner":
                    t.wait(lambda s: "New activity" in s)
                    click("New activity")
                if case == "tap":
                    click("KEEP_DRAFT")
                t.wait(lambda s: "LATEST_OK" in s and "KEEP_DRAFT" in s)
                if case == "side":
                    assert fmt("#{pane_active}") == "0"
                if case in ("early", "tap", "banner"):
                    assert fmt("#{cursor_flag}:#{@preview}") == "1:"
                else:
                    assert fmt("#{E:@transcript}") == "1"
                print("PASS delayed answer", case)
        finally:
            allow.set()
            http.shutdown()
            thread.join(3)


if __name__ == "__main__":
    for test in (
        "output",
        "side",
        "older",
        "visual",
        "return",
        "search",
        "early",
        "tap",
        "banner",
    ):
        exercise(test)
