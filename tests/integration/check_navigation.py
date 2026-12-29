"""V2 navigation and focus smoke test using a private tmux and offline Codex."""
import os
import runpy
import tempfile
import time
from pathlib import Path

import cairo


def exercise():
    fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d, SIDE_REMOTE="1")
        config = root / "home/.config/yanzi"
        config.mkdir(parents=True, exist_ok=True)
        (config / "keymap.toml").write_text(
            '[preview]\nH="jump.back"\nL="jump.forward"\n'
        )
        def pdf(count):
            surface = cairo.PDFSurface(str(root / "plot.pdf"), 200, 120)
            ctx = cairo.Context(surface)
            for n in range(count):
                ctx.move_to(60, 60)
                ctx.show_text(str(n))
                ctx.show_page()
            surface.finish()

        (root / "中文 说明.md").write_text("SECOND_OK [report](report.md)\n")
        pdf(3)
        report = root / "report.md"
        report.write_text("\n".join(f"line-{i:03}" for i in range(120)))
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            def key(raw):
                t.buf = b""
                os.write(t.fd, raw)

            def click(x, y):
                key(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m".encode())

            def at(text):
                return next(i for i, line in enumerate(t.read().splitlines(), 1) if text in line)

            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            def focused():
                return t.tm("display", "-p", "#{pane_id}:#{@preview}").strip()

            def popup(seq, text):
                key(seq)
                t.wait(lambda _: text in t.buf or (seq == b"T" and "标签与最近访问".encode() in t.buf), 4)

            def side(text):
                t.wait(lambda _: text in right() and focused() == "%1:1", 4)

            t.wait(lambda s: "WebLabel" in s)
            key(b"draft-test " + os.fsencode(report))
            t.wait(lambda s: "draft-test " + str(report) in s)
            click(16, at("draft-test"))
            time.sleep(0.35)
            assert focused() == "%0:" and t.tm("display", "-p", "#{window_panes}").strip() == "1"
            click(5, at("Link test"))
            t.wait(lambda s: "v mark" in s and focused() == "%0:1")
            popup(b"yf", b"yanzi yf")
            key(b"a")
            t.wait(lambda _: t.tm("show-buffer").strip() == str(report), 4)
            assert focused() == "%0:1"
            popup(b"yF", b"yanzi yf")
            key(b"e")
            t.wait(lambda _: t.tm("show-buffer").strip() == "https://example.org/", 4)
            print("PASS Output click and yF for a file and URL")
            popup(b"gF", b"yanzi gF")
            key(b"a\x1b")
            t.wait(lambda _: b"yanzi PREVIEW" in t.buf, 4)
            assert t.tm("display", "-p", "#{window_panes}").strip() == "1"
            popup(b"gF", b"yanzi gF")
            key(b"as\r")
            side("SECOND_OK")
            assert t.tm("display", "-p", "#{window_panes}").strip() == "2"
            popup(b"yF", b"yanzi yf")
            key(b"a")
            t.wait(lambda _: t.tm("show-buffer").strip() == str(report), 4)
            side("SECOND_OK")
            key(b"gT")
            side("line-000")
            key(b"gt")
            side("SECOND_OK")
            key(b"H")
            side("line-000")
            key(b"L")
            side("SECOND_OK")
            key(b"^")
            side("line-000")
            key(b"^")
            side("SECOND_OK")
            key(b"^")
            side("line-000")
            print("PASS gF and consecutive comparisons")
            # An idle preview follows changes, but never swaps a live selection.
            key(b"V")
            side("Visual")
            original = report.read_text()
            report.write_text(original.replace("line-000", "LIVE_NEW"))
            time.sleep(1.25)
            assert "line-000" in right() and "Visual" in right()
            key(b"\x1b")
            side("LIVE_NEW")
            key(b"^")
            side("SECOND_OK")
            updated = root / "replacement.md"
            updated.write_text(original)
            updated.replace(report)
            key(b"^")
            side("line-000")
            print("PASS Markdown idle refresh, selection protection and replacement on tab switch")
            # Explicitly point at the text under test instead of assuming row zero.
            key(b"/line-000\r")
            side("1/1  line-000")
            key(b"v3ly")
            t.wait(lambda _: t.tm("show-buffer").strip() == "line")
            key(b"gvly")
            t.wait(lambda _: t.tm("show-buffer").strip() == "line-")
            rendered = next(line.strip() for line in right().splitlines() if "line-000" in line)
            key(b"yy")
            t.wait(lambda _: t.tm("show-buffer").strip() == rendered)
            left = int(t.tm("display", "-pt", "%1", "#{pane_left}"))
            row = next(i for i, line in enumerate(right().splitlines(), 1) if "line-000" in line)
            click(left + 2, row)
            key(b"v3l\x1by$")
            t.wait(lambda _: t.tm("show-buffer").strip() == rendered[3:])
            key(b"Vy")
            t.wait(lambda _: "line-000" in t.tm("show-buffer"))
            tick = bytes([96])
            key(b"/line-095\r")
            side("line-095")
            key(tick*2)
            side("line-000")
            key(b"maG")
            side("line-119")
            key(tick + b"a")
            side("line-000")
            key(tick*2)
            side("line-119")
            key(b"x")
            side("SECOND_OK")
            key(b"X")
            side("line-119")
            report.write_text("CHANGED\n")
            key(b"r")
            side("CHANGED")
            print("PASS marks, previous position, X and reload after truncation")
            key(b"x")
            side("SECOND_OK")
            key(b"x")
            t.wait(lambda _: focused() == "%0:1")
            key(b"X")
            side("SECOND_OK")
            popup(b"T", b"Tabs & recent")
            key(b"rpt md\r")
            side("CHANGED")
            popup(b"T", b"Tabs & recent")
            key("中文\r".encode())
            side("SECOND_OK")
            print("PASS last tab restore and recent/open search")
            click(3, at("draft-test"))
            t.wait(lambda _: focused() == "%0:")
            left = int(t.tm("display", "-p", "-t", "%1", "#{pane_left}"))
            key(f"\x1b[<65;{left+4};7M".encode())
            time.sleep(0.25)
            assert focused() == "%0:"
            click(left + 4, 7)
            t.wait(lambda _: focused() == "%1:1")
            click(5, at("Link test"))
            t.wait(lambda _: focused() == "%0:1")
            click(3, at("draft-test"))
            t.wait(lambda s: focused() == "%0:" and "draft-test" in s)
            print("PASS mouse focus, wheel isolation and draft")
            click(6, at("PDFLabel"))
            t.wait(lambda _: "1/3" in right())
            click(left + 4, 7)
            side("1/3")
            for zoom in (False, True):
                if zoom:
                    key(b"F")
                    t.wait(lambda _: t.tm("display", "-p", "#{window_zoomed_flag}").strip() == "1")
                key(b" ")
                side("2/3")
                key(b"\x1b[32;2u")
                side("1/3")
            key(b"F")
            t.wait(lambda _: t.tm("display", "-p", "#{window_zoomed_flag}").strip() == "0")
            print("PASS Space / Shift+Space in split and fullscreen PDF")
            key(b"G")
            side("3/3")
            key(b"x")
            t.wait(lambda _: "3/3" not in right())
            key(b"X")
            side("3/3")
            pdf(2)
            key(b"r")
            side("2/2")
            print("PASS PDF restore and reload after page removal")
            key(b"t")
            side("sample-dir")
            side("[‹] 1/2")
            key(b" ")
            side("[‹] 2/2")
            key(b"\x1b[27;2;32~")
            side("[‹] 1/2")
            key(b"t")
            side("2/2")
            print("PASS browser paging leaves the original PDF on page 2")
            popup(b"T", b"Tabs & recent")
            key((root.name + "\r").encode())
            side("sample-dir")
            print("PASS recent directory search")


if __name__ == "__main__":
    exercise()
