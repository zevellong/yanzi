"""Use the real native composer in an isolated home. Never send a question."""

import os
import runpy
import tempfile
from pathlib import Path

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
for case in ("empty", "composer", "draft"):
    draft = case == "draft"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp)
        path = root / "sample.py"
        path.write_text("counter = 10\nprint(counter)\n")
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            if draft:
                os.write(t.fd, b"KEEP_DRAFT")
                t.wait(lambda s: "KEEP_DRAFT" in s)
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda _: t.tm("display", "-p", "#{@preview}").strip() == "1")
            t.tm("set", "-w", "@side_uri", str(path))
            t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
            t.wait(lambda _: "counter" in t.tm("capture-pane", "-pt", "%1"))

            def side():
                return t.tm("capture-pane", "-pt", "%1")

            if case == "composer":
                # The pane already left the transcript but Side still has focus.
                t.tm("send-keys", "-t", "%0", "q")
                t.wait(
                    lambda _: (
                        t.tm(
                            "display", "-pt", "%0", "#{E:@transcript}#{cursor_flag}"
                        ).strip()
                        == "01"
                    )
                )
            os.write(t.fd, b"Vj")
            t.wait(lambda _: "Visual" in side())
            os.write(t.fd, b"e")
            if draft:
                t.wait(lambda _: "print(counter)" in t.tm("show-buffer"))
                t.wait(
                    lambda _: (
                        "已有草稿" in t.tm("show-messages") and "Visual" not in side()
                    )
                )
                os.write(t.fd, b"gv")
                t.wait(lambda _: "Visual" in side())
                os.write(t.fd, b"y")
                t.wait(
                    lambda _: (
                        t.tm("show-buffer").strip() == "counter = 10\nprint(counter)"
                    )
                )
                left = int(t.tm("display", "-pt", "%1", "#{pane_left}"))
                row = next(
                    y
                    for y, line in enumerate(side().splitlines(), 1)
                    if "print(counter)" in line
                )
                os.write(
                    t.fd,
                    f"\033[<0;{left + 2};{row}M\033[<32;{left + 30};{row}M\033[<0;{left + 30};{row}m".encode(),
                )
                t.wait(lambda _: "e 提问" in side())
                os.write(t.fd, b"e")
                t.wait(
                    lambda _: (
                        "sample.py:2" in t.tm("show-buffer") and "已有草稿" in side()
                    )
                )
                assert "KEEP_DRAFT" in t.read()
                t.tm("set", "-w", "@side_uri", str(root / "plot.png"))
                t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')

                t.wait(lambda _: "PNG ·" in side())
                os.write(t.fd, b"v")
                t.wait(lambda _: "拖动框选" in side())
                left = int(t.tm("display", "-pt", "%1", "#{pane_left}"))
                for button, x, y, kind in [
                    (0, 5, 7, "M"),
                    (32, 12, 10, "M"),
                    (0, 15, 12, "m"),
                ]:
                    os.write(t.fd, f"\033[<{button};{left + x};{y}{kind}".encode())
                t.wait(lambda _: "已框选 · e 提问" in side())
                os.write(t.fd, b"e")
                t.wait(
                    lambda _: (
                        "plot.png" in t.tm("show-buffer") and "%" in t.tm("show-buffer")
                    )
                )
                os.write(t.fd, b"i")
                t.wait(lambda s: "KEEP_DRAFT" in s and "print(counter)" not in s)
            else:
                t.wait(lambda s: "print(counter)" in s and "sample.py:1" in s)
                t.wait(
                    lambda _: (
                        "已填入提问" in t.tm("show-messages") and "Visual" not in side()
                    )
                )
            t.wait(
                lambda _: (
                    t.tm("display", "-p", "#{pane_id}:#{@preview}").strip() == "%0:"
                )
            )
            print("PASS unsent Side question", case)


for case in ("output", "rapid"):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp)
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

            def fmt(expr):
                return t.tm("display", "-p", expr).strip()

            def side():
                return t.tm("capture-pane", "-pt", "%1")

            def click(text, column):
                row = next(
                    i for i, line in enumerate(t.read().splitlines(), 1) if text in line
                )
                return f"\033[<0;{column};{row}M\033[<0;{column};{row}m".encode()

            t.wait(lambda s: "ReportLabel" in s)
            if case == "rapid":
                os.write(t.fd, b"KEEP_DRAFT")
                t.wait(lambda s: "KEEP_DRAFT" in s)
                os.write(t.fd, click("ReportLabel", 6))
                t.wait(lambda _: "PROBE_OK" in side())
                assert fmt("#{pane_id}:#{@preview}") == "%0:"
                assert "点击聚焦" in fmt("#{E:status-format[0]}")
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda _: fmt("#{pane_id}:#{@preview}:#{E:@transcript}") == "%0:1:1")
            t.tm("set-buffer", "--", "STALE")
            os.write(t.fd, b"e")
            t.wait(lambda _: "请先选中" in t.tm("show-messages"))
            assert t.tm("show-buffer").strip() == "STALE"
            if case == "rapid":
                # Encode Escape explicitly. A headless PTY cannot answer
                # tmux's terminal queries, which extend the raw ESC timeout.
                os.write(t.fd, b"\x1b[27u" + click("ReportLabel", 6) + b"Vj")
                t.wait(
                    lambda _: (
                        fmt("#{pane_id}:#{@preview}") == "%1:1" and "Visual" in side()
                    )
                )
                os.write(t.fd, b"e")
                t.wait(
                    lambda _: (
                        "PROBE_OK" in t.tm("show-buffer") and "Visual" not in side()
                    )
                )
                assert "KEEP_DRAFT" in t.read()
                os.write(t.fd, b"t")
                t.wait(
                    lambda _: "plot.png" in side() and "e 提问" in fmt("#{@side_hints}")
                )
                os.write(t.fd, b"e")
                t.wait(lambda _: t.tm("show-buffer").strip().endswith("report.md"))
                assert "KEEP_DRAFT" in t.read()
            else:
                os.write(t.fd, click("Link test", 3))
                t.wait(lambda _: fmt("#{E:@selecting}") == "0")
                os.write(t.fd, b"V")
                t.wait(lambda _: fmt("#{E:@selecting}") == "1")
                os.write(t.fd, b"e")
                t.wait(lambda s: "请解释 这段输出" in s and "> Link test" in s)
                assert fmt("#{pane_id}:#{@preview}:#{window_panes}") == "%0::1"
                assert "STALE" not in t.read()
            print("PASS", case, "question and focus")
