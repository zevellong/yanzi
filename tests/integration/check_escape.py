"""Real Codex under private tmux with a delayed, offline response."""

import os
import runpy
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
ESC = b"\x1b"
F6 = b"\x1b[17~"


def exercise():
    reply, received, allow, done = fixture["responder"]()
    with (
        tempfile.TemporaryDirectory() as d,
        HTTPServer(("127.0.0.1", 0), reply) as http,
    ):
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, SIDE_REMOTE="1")
        profile = root / "home/config.toml"
        profile.write_text(
            profile.read_text().replace(
                "127.0.0.1:1/", f"127.0.0.1:{http.server_port}/"
            )
        )
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

                def key(raw, delay=0.18):
                    os.write(t.fd, raw)
                    time.sleep(delay)
                    t.read()

                def fmt(expr):
                    return t.tm("display", "-p", expr).strip()

                def expect(value):
                    expr = "#{pane_id} #{client_key_table} #{window_zoomed_flag}"
                    try:
                        t.wait(lambda _: fmt(expr) == value, 2)
                    except TimeoutError:
                        raise AssertionError((value, fmt(expr))) from None

                def transcript():
                    expect("%0 preview 0")
                    t.wait(
                        lambda _: (
                            fmt("#{E:@transcript}#{E:@finding}#{E:@selecting}") == "100"
                        ),
                        2,
                    )

                def side():
                    return t.tm("capturep", "-p", "-t", "%1")

                t.wait(lambda s: "ReportLabel" in s)
                # Unlike a terminal emulator the PTY fixture doesn't answer
                # capability probes. tmux uses a long Esc timeout until they expire.
                time.sleep(5.1)
                key(b"saved draft")
                key(F6)
                transcript()
                row = next(
                    i
                    for i, line in enumerate(t.read().splitlines(), 1)
                    if "ReportLabel" in line
                )
                key(f"\x1b[<0;6;{row}M\x1b[<0;6;{row}m".encode())
                t.wait(lambda _: "PROBE_OK" in side())
                expect("%1 preview 0")
                key(b"F")
                expect("%1 preview 1")
                for prefix in (b"g", b"z", b"y", b"m"):
                    key(prefix + ESC)
                    expect("%1 preview 1")
                key(b"/PROBE\r")
                key(b"/new")
                key(ESC)
                expect("%1 preview 1")
                key(ESC)
                expect("%1 preview 1")
                key(b"v")
                key(ESC)
                expect("%1 preview 1")
                key(ESC)
                expect("%1 preview 0")
                key(b"t")
                t.wait(lambda _: "sample-dir" in side())
                key(ESC)
                t.wait(lambda _: "PROBE_OK" in side())
                expect("%1 preview 0")
                key(ESC)
                transcript()
                assert "PROBE_OK" in side()
                print("PASS Side prefix, search, selection, zoom, browser and focus")
                key(b"F")
                expect("%0 preview 1")
                key(b"v")
                t.wait(lambda _: fmt("#{E:@selecting}") == "1")
                key(ESC)
                t.wait(lambda _: fmt("#{E:@selecting}") == "0", 2)
                expect("%0 preview 1")
                key(ESC)
                transcript()
                key(ESC * 8)
                transcript()
                for prefix in (b"g", b"z", b"y"):
                    key(prefix + ESC)
                    transcript()
                key(b"i")
                t.wait(
                    lambda s: (
                        "saved draft" in s and fmt("#{client_key_table}") == "root"
                    )
                )
                print(
                    "PASS Output clears mark before unzoom, repeated Esc stops in Preview, draft intact"
                )
                key(b"\x15")
                key(b"PING_YANZI", 0.4)
                key(b"\r")
                t.wait(lambda _: received.is_set())
                key(F6)
                transcript()
                key(b"/")
                t.wait(lambda _: fmt("#{E:@finding}") == "1")
                key(ESC * 7)
                transcript()
                key(b"v")
                t.wait(lambda _: fmt("#{E:@selecting}") == "1")
                key(ESC * 9)
                transcript()
                for _ in range(8):
                    key(ESC, 0.025)
                transcript()
                key(b"2")
                expect("%1 preview 0")
                key(ESC * 7)
                transcript()
                # Simulate a stale Preview table over a real busy composer.
                # Its footer must never be mistaken for a transcript operation.
                t.tm("send-keys", "-t", "%0", "q")
                t.wait(lambda _: fmt("#{E:@transcript}#{cursor_flag}") == "01")
                key(ESC * 6)
                expect("%0 preview 0")
                assert "Conversation interrupted" not in t.read()
                key(F6)
                t.wait(lambda _: fmt("#{client_key_table}") == "root")
                allow.set()
                history = next(root.rglob("rollout*.jsonl"))
                t.wait(
                    lambda _: done.is_set() and "AFTER_CLOSE_OK" in history.read_text(),
                    5,
                )
                assert "Conversation interrupted" not in t.read()
                # A reader scrolled off the bottom can get a New activity banner.
                # Exercise the physical Insert key only AFTER the fixture completed.
                screen = t.wait(lambda s: "AFTER_CLOSE_OK" in s or "New activity" in s)
                if "AFTER_CLOSE_OK" not in screen:
                    key(ESC)
                    t.wait(lambda s: "AFTER_CLOSE_OK" in s, 3)
                    print(
                        "PASS Insert still handles native New activity after completion"
                    )
                print(
                    "PASS delayed turn completes after Esc bursts in Find, Visual, Output and Side"
                )
        finally:
            allow.set()
            http.shutdown()
            worker.join(3)


if __name__ == "__main__":
    exercise()
