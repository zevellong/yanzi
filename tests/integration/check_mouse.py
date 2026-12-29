"""Exercise actual tmux mouse tables over an isolated Codex transcript."""

import base64
import os
import re
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"


def mouse(x, y, button=0, release=False):
    return f"\x1b[<{button};{x};{y}{'m' if release else 'M'}".encode()


def click(x, y):
    return mouse(x, y) + mouse(x, y, release=True)


def drag(x, y, u, v):
    return mouse(x, y) + mouse(u, v, 32) + mouse(u, v, release=True)


def exercise():
    fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d, SIDE_REMOTE="1")
        (root / "report.md").write_text(
            "abc中文xyz\n\nsecond row\n\n[link](plot.png)\n\n" + "more\n\n" * 65
        )
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

            def send(keys):
                os.write(t.fd, keys)
                time.sleep(0.16)
                t.read()

            def fmt(value):
                return t.tm("display", "-p", "-t", "%0", value).strip()

            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            def row(text, pane=t.read):
                return next(
                    n for n, line in enumerate(pane().splitlines(), 1) if text in line
                )

            def copied(want, key=b"y"):
                t.tm("set-buffer", "--", "untouched")
                send(key)
                got = t.tm("show-buffer").rstrip("\n")
                assert got == want, (repr(got[:100]), repr(want))
                assert fmt("#{pane_in_mode}#{E:@selecting}") == "00"

            t.wait(lambda s: "ReportLabel" in s)
            # Simulate updating the mouse bindings of a pre-variable window.
            t.tm("setenv", "-gu", "YANZI_PYTHON")
            tables = runpy.run_path(str(LAB / "bindings.py"))["mouse_tables"]()
            subprocess.run(
                ["tmux", "-S", str(t.sock), "source-file", "-"],
                env=env, input=tables, text=True, check=True,
            )
            assert fmt("#{YANZI_PYTHON}") == sys.executable
            send(b"my draft")
            msg = row("Link test")
            # Tabby stops reporting the held button if we enter copy-mode
            # on the first motion. Check several intermediate endpoints,
            # including an empty line, before sending any mouse-up.
            t.tm("set-buffer", "--", "untouched")
            # A full redraw resets Tabby's pressed-button state over SSH.
            t.buf = b""
            send(mouse(3, msg))
            assert b"\x1b[?1006l" not in t.buf
            for step in (
                msg + 1,
                row("ReportLabel"),
                row("BarePath"),
                row("HTMLLabel"),
            ):
                send(mouse(9, step, 32))
                assert fmt("#{pane_in_mode}#{mouse_all_flag}") == "01"
                assert t.tm("show-buffer").strip() == "untouched"
                if step > msg + 1:
                    line = t.tm("capturep", "-pe", "-t", "%0").splitlines()[step - 1]
                    assert re.search(r"\x1b\[[0-9;]*\b7m", line), repr(line)
            send(mouse(9, step, release=True))
            assert "BarePath" in t.tm("show-buffer")
            assert "my draft" in t.read() and fmt("#{window_panes}") == "1"
            print(
                "PASS Insert tracks multiple rows live and keeps draft and links intact"
            )
            send(drag(3, msg, 7, msg))
            t.wait(lambda _: t.tm("show-buffer").strip() == "Link")
            assert not fmt("#{@preview}")
            assert fmt("#{pane_in_mode}") == "0"
            send(click(5, msg))
            t.wait(lambda _: fmt("#{cursor_flag}#{@preview}") == "1", 2)
            send(mouse(8, msg) + mouse(12, msg, release=True))
            assert t.tm("show-buffer").strip() == "test"
            send(b"\x1b[17~")
            t.wait(lambda _: fmt("#{E:@transcript}#{E:@selecting}") == "11", 2)
            send(b"\x1b[17~")
            t.wait(lambda _: not fmt("#{@preview}"), 2)
            send(b"!")
            assert "my draft!" in t.read() and fmt("#{cursor_flag}") == "1"
            send(b"\x1b[17~")
            t.wait(lambda s: "v mark" in s)
            report, msg = row("ReportLabel"), row("Link test")
            # The pager moves its cursor on press and paints a range before
            # release. No tmux copy overlay, even on the second drag.
            t.tm("set-buffer", "--", "untouched")
            send(mouse(3, msg))
            assert ";7mL" in t.tm("capturep", "-pe", "-t", "%0")
            send(mouse(5, msg, 32))
            assert fmt("#{pane_in_mode}#{E:@selecting}") == "01"
            assert t.tm("show-buffer").strip() == "untouched"
            send(mouse(7, msg, release=True))
            assert t.tm("show-buffer").strip() == "Link"
            # Codex selects up to the boundary at the release column.
            for start, last, release, want in [
                (8, 10, 12, "test"),
                (12, 10, 8, "test"),
                (3, 6, 5, "Li"),
                (3, None, 7, "Link"),
            ]:
                send(
                    mouse(start, msg)
                    + (mouse(last, msg, 32) if last else b"")
                    + mouse(release, msg, release=True)
                )
                assert t.tm("show-buffer").strip() == want, (
                    start,
                    last,
                    release,
                    t.tm("show-buffer"),
                )
                assert fmt("#{pane_in_mode}") == "0"
            send(mouse(3, msg) + mouse(6, msg, 32) + mouse(3, msg, release=True))
            assert t.tm("show-buffer").strip() == "Link"
            send(mouse(8, msg, 64))
            assert fmt("#{pane_in_mode}") == "0"
            print("PASS native press, live drag, final release, fast drag and reversal")
            send(drag(5, report, 11, report))
            assert fmt("#{window_panes}:#{pane_in_mode}:#{E:@selecting}") == "1:0:1"
            assert "Report" in t.tm("show-buffer")
            send(click(4, msg))
            t.wait(lambda _: fmt("#{E:@selecting}") == "0", 2)
            send(drag(7, msg, 3, msg))
            assert t.tm("show-buffer").strip() == "Link"
            # e must request the live selection even when the clipboard head
            # already contains some other text.
            t.tm("set-buffer", "--", "STALE")
            send(b"e")
            t.wait(lambda _: "> Link" in t.tm("show-buffer"))
            assert "STALE" not in t.tm("show-buffer") and "my draft!" in t.read()
            assert fmt("#{E:@selecting}") == "0"
            time.sleep(0.45)
            send(click(3, msg))
            t.wait(lambda _: fmt("#{E:@selecting}") == "0", 2)
            send(b"v")
            send(click(7, report))
            assert fmt("#{window_panes}:#{E:@selecting}") == "1:1"
            send(b"e")
            t.wait(lambda _: "已有草稿" in t.tm("show-messages") and "请解释" in t.tm("show-buffer"))
            assert fmt("#{E:@selecting}") == "0"
            assert "my draft!" in t.read()
            send(click(3, msg))
            send(b"v")
            send(click(7, msg))
            copied("Link")
            send(click(3, msg))
            send(b"v")
            send(drag(5, msg, 10, msg))
            copied("Link te")
            send(click(3, msg))
            send(b"V")
            send(click(8, msg))
            copied("Link test")
            time.sleep(0.4)
            send(b"v")
            send(click(4, msg) * 2)
            t.wait(lambda _: fmt("#{E:@selecting}") == "1")
            copied("Link")
            time.sleep(0.4)
            send(b"v")
            send(click(4, msg) * 3)
            time.sleep(0.35)
            copied("Link test")
            print(
                "PASS Output drag across link, reverse, keyboard, Esc, v, double/triple"
            )
            send(click(6, report))
            t.wait(lambda _: "abc中文" in right())
            left = int(t.tm("display", "-p", "-t", "%1", "#{pane_left}"))
            a, b, c = (row(key, right) for key in ("abc", "second", "link"))
            send(click(left + 3, b) * 2)
            copied("second")
            send(click(left + 3, b) * 3)
            copied("second row")
            t.tm("set-buffer", "--", "untouched")
            send(click(left + 3, b) * 3)
            send(drag(left + 3, b, left + 3, b))
            assert (
                "Visual" not in right() and t.tm("show-buffer").strip() == "untouched"
            )
            send(drag(left + 2, a, left + 3, a))
            assert t.tm("show-buffer").strip() == "ab"
            send(drag(left + 15, a, left + 19, a))
            assert t.tm("show-buffer").strip() == "ab"
            t.buf = b""
            send(drag(left + 5, a, left + 8, a))
            assert "Visual" not in right() and t.tm("show-buffer").strip() == "中文"
            payload = base64.b64encode("中文".encode())
            assert re.search(rb"\x1b\]52;c?;" + re.escape(payload) + rb"\x07", t.buf)
            assert all(tip in right() for tip in ("Shift+", "e 提问", "y 复制", "Esc 清除"))
            print("PASS Side drag emits OSC 52 for the selected Chinese text")
            send(click(left + 3, b))
            assert "Visual" not in right() and t.tm("show-buffer").strip() == "中文"
            send(drag(left + 7, b, left + 9, a))
            copied("xyz\n\nsecond")
            send(drag(left + 2, c, left + 5, c))
            copied("link")
            assert "plot.png" not in right().splitlines()[0]
            # Set the anchor explicitly. A previous copy now remembers its endpoint.
            send(click(left + 2, a))
            send(b"v" + click(left + 4, a))
            copied("abc", b"\x03")
            send(click(left + 2, a))
            send(b"v" + drag(left + 3, a, left + 8, a))
            copied("abc中文")
            send(click(left + 2, a))
            send(b"V" + click(left + 6, b))
            copied("abc中文xyz\n\nsecond row")
            send(b"v" + click(left + 3, b) * 2)
            copied("second")
            send(b"v" + click(left + 3, b) * 3)
            copied("second row")
            send(b"v" + mouse(left + 3, b, 65))
            assert "Visual" in right()
            send(b"\x1b")
            t.wait(lambda _: "Visual" not in right(), 2)
            print(
                "PASS Side CJK, reverse multiline, link drag, v/V, multi-click and wheel"
            )
            # In a narrow split Codex shortens the Visual and Find footers.
            t.tm("resize-window", "-x", "113", "-y", "36")
            time.sleep(0.45)
            send(b"1")
            for mode in (b"v", b"V", b"/Link", b"/unmatchedtest", "/【】fF".encode(), b"/", b""):
                if mode:
                    send(mode)
                if mode in (b"v", b"V"):
                    t.wait(lambda _: fmt("#{E:@selecting}") == "1")
                elif mode.startswith(b"/"):
                    t.wait(lambda _: fmt("#{E:@finding}") == "1")
                    if mode.endswith(b"fF"):
                        t.wait(lambda s: "【】fF" in s)
                send(click(6, row("my draft")))
                t.wait(
                    lambda s: (
                        "my draft" in s and fmt("#{cursor_flag}#{@preview}") == "1"
                    ),
                    3,
                )
                send(b"\x1b[17~")
                t.wait(lambda _: fmt("#{E:@transcript}") == "1")
                send(b"1")
            print("PASS click composer from compact Visual, line, search and Preview")
            send(drag(5, row("ReportLabel"), 8, row("ReportLabel")))
            send(b"\x1b[17~")
            t.wait(
                lambda s: "my draft" in s and fmt("#{cursor_flag}#{@preview}") == "1"
            )
            print("PASS return from selection to intact draft")


if __name__ == "__main__":
    exercise()
