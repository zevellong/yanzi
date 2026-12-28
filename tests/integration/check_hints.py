"""Drive real hint overlays with an offline Codex fixture and a browser recorder."""

import fcntl
import os
import re
import runpy
import struct
import subprocess
import tempfile
import termios
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
hints = runpy.run_path(str(LAB / "hints.py"))
F6 = b"\x1b[17~"


def parsing():
    url = "https://example.org/a?x=1&v=2"
    screen = (
        f"中文 \x1b]8;id=a;{url}\x1b\\W\x1b[4m\x1b]8;;{url}\x07eb\x1b]8;;\x07 {url}"
    )
    assert hints["styled"](screen) == f"中文 W\x1b[4meb {url}"
    colored = "\x1b[38;2;17;92;110m\x1b[48;5;22m\x1b[1;7m代码\x1b[0m"
    assert hints["styled"](colored + "\x1b[2J") == colored
    rows = list(hints["parse"](screen))
    links = list(hints["targets"](rows, 100, "", {}))
    assert links == [(0, 5, url, "Web"), (0, 9, url, url)]
    picker = hints["Hints"](links)
    assert "\x1b[1;5H" in "".join(picker.marks(100, [rows[0][0]]))
    assert (
        picker.key(b"\x1b[<0;5;1M")
        == picker.key(b"\x1b[<0;7;1M")
        == picker.key(b"a")
        == (True, url)
    )
    assert not hints["valid"]("https://bad.example/\x1b]52;test")
    assert not hints["valid"]("file://somewhere-else/etc/passwd")
    # Native line selection reverses separators as well as labels. The cursor
    # can remove the underline from a single glyph at either end of a title.
    transcript = runpy.run_path(str(LAB / "transcript.py"))
    titles = ("网页报告", "分析方法", "读数", "图表")
    for cursor in ("\x1b[0;1;7m", "\x1b[0;1m\x1b[38;2;0;0;46m\x1b[48;2;99;168;248m"):
        painted = "  " + "\x1b[0;7m · ".join("\x1b[4;7m" + title for title in titles)
        painted = painted[:-1] + cursor + "表\x1b[0m"
        rows = list(hints["parse"](painted))
        spans = transcript["fragments"](rows, [painted], hints["ESCAPE"])
        assert tuple(rows[y][0][a:b] for y, a, b in spans) == titles
    print("PASS OSC 8 fragments, reverse selection, cursor colours and badge clicks")


def assignment():
    def links(numbers):
        return [(i, 1, n, str(n)) for i, n in enumerate(numbers)]

    picker = hints["Hints"](links([1, 2]))
    picker.reset(links([3, 1]))
    assert picker.items["A"][0][2] == 1 and picker.items["D"][0][2] == 3
    picker.reset([])
    picker.reset(links([4, 2]))
    assert picker.items["G"][0][2] == 4 and picker.items["S"][0][2] == 2
    remapped = hints["Hints"](links(range(80)), triggers=["a", "S", "F8"])
    assert all(not set(k).intersection("AS") for k in remapped.items)
    assert any("F" in k for k in remapped.items)
    assert remapped.key(b"s") == (True, None)
    for n in (26, 27, 40, 52, 676, 677):
        many = hints["Hints"](links(range(n)))
        assert len(many.items) == n
        assert all("F" not in k for k in many.items)
        for key in many.items:
            assert all(key[:i] not in many.items for i in range(1, len(key)))
    many = hints["Hints"](links(range(27)))
    assert sum(len(k) == 1 for k in many.items) == 24
    assert many.key(b"a") == (False, None)
    assert many.click(2, 4) is None
    assert many.key(b"\x7f") == (False, None)
    assert many.click(2, 4) == 3
    assert many.key(b"a") == (False, None)
    assert many.key(b"s") == (True, 1)
    # A repeated destination across panes must not merge, whereas Side's
    # visible fragments of one wrapped link share a code and click target.
    side = [(2, 61, 1, "first"), (3, 61, 1, "second")]
    both = hints["Hints"](links(range(26)), side, side_first=True)
    assert len(both.items) == 27 and len(next(iter(both.items))) == 1
    assert next(iter(both.items.values())) == side
    assert both.click(63, 4) == 1
    before = dict(both.items)
    both.key(b"a")
    both.reset([])
    both.reset(links(range(26)), side, side_first=True)
    assert both.items == before and not both.prefix
    print("PASS stable cross-pane labels, mixed lengths, filtering and Backspace")


def exercise():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d, PATH=d + ":" + env["PATH"], DISPLAY=":987")
        fake = root / "xdg-open"
        fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$HOME/urls"\n')
        fake.chmod(0o700)
        log = root / "home/urls"
        (root / "中文 说明.md").write_text(
            "[回去](report.md) [网址](https://example.org/)"
        )
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

            def key(data):
                t.buf = b""
                os.write(t.fd, data)

            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            def focus():
                return t.tm("display", "-p", "#{pane_id}:#{@preview}").strip()

            def overlay():
                key(b"f")
                t.wait(lambda _: b"yanzi f" in t.buf and b"48;5;220" in t.buf, 3)

            t.wait(lambda s: "WebLabel" in s)
            key(b"draft-f https://example.net/draft")
            t.wait(lambda s: "draft-f" in s)
            key(F6)
            t.wait(lambda s: "v mark" in s and focus() == "%0:1")
            overlay()
            assert b"draft-f" in t.buf
            assert b"\x1b[4m" in t.buf.rpartition(b"ReportLabel")[0][-40:]
            key(b"\x1b")
            t.wait(lambda _: b"draft-f" in t.buf)
            assert focus() == "%0:1"
            key(b"i")
            t.wait(lambda s: "v mark" not in s and focus() == "%0:")
            key(F6)
            t.wait(lambda s: "v mark" in s and focus() == "%0:1")
            overlay()
            key(b"e")  # first HTTP(S) target, after the directory title
            t.wait(lambda _: log.exists(), 3)
            assert log.read_text().splitlines() == ["https://example.org/"]
            t.wait(lambda _: b"draft-f" in t.buf)
            assert focus() == "%0:1"
            overlay()
            key(b"s")  # Chinese file; Codex hid its OSC 8 in reading mode
            t.wait(lambda _: "回去" in right() and focus() == "%1:1")
            key(b"\t")
            t.wait(lambda _: focus() == "%0:1")
            overlay()
            key(b"t")  # First Side label, after all twelve visible Output links.
            t.wait(lambda _: "PROBE_OK" in right() and focus() == "%1:1")
            for target in ("badge", "link", "key"):
                key(b"2")
                t.wait(lambda _: "回去" in right() and focus() == "%1:1")
                row = next(i for i, line in enumerate(right().splitlines(), 1) if "回去" in line)
                left = int(t.tm("display", "-p", "-t", "%1", "#{pane_left}"))
                overlay()
                if target == "key":
                    key(b"a")  # Side gets the first code when focused.
                else:
                    col = left + (1 if target == "badge" else 3)
                    key(f"\x1b[<0;{col};{row}M\x1b[<0;{col};{row}m".encode())
                t.wait(lambda _: "PROBE_OK" in right())
                assert right().splitlines()[0].count("report.md") == 1
            key(b"F")
            t.wait(lambda _: t.tm("display", "-p", "#{window_zoomed_flag}").strip() == "1")
            key(b"f")
            t.wait(lambda _: "当前画面没有可选链接".encode() in t.buf)
            key(F6)
            t.wait(lambda s: "draft-f" in s and focus() == "%0:")
            assert t.tm("display", "-p", "#{window_zoomed_flag}").strip() == "0"
            assert log.read_text().splitlines() == ["https://example.org/"]
            print("PASS draft, Esc, i/F6, local browser, cross-pane code, badge/link clicks and fullscreen")


def recovered_clicks():
    """Scroll past the original screen, then reflow the native transcript."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d)
        history = next(root.rglob("*.jsonl"))
        (root / "auth.py").write_text("".join(
            "See auth.py:20\n" if i == 140 else f"source_line_{i:03}\n"
            for i in range(1, 201)
        ))
        long = "很长的标题" * 17 + "最后一段"
        earlier = (
            "[网页报告](page.html) · [分析方法](report.md) · [读数](<中文 说明.md>) · [图表](plot.pdf)\n\n"
            "[分析方法](plot.png) · [代码定位](auth.py#L142)\n\n"
            "[指标](report.md) · [图例](plot.png)\n\n"
            "[指标](plot.pdf) · [图例](plot.png)\n\n"
            f"- [蓝色字](report.md) [同名](plot.png) [同名](report.md)\n"
            f"- [{long}](<中文 说明.md>)\n- [旧目录](<{root}/sample-dir/>)\n"
            + "older row\n" * 70
        )
        history.write_text(history.read_text().replace(
            "- [ReportLabel]", earlier.replace("\n", r"\n") + "- [ReportLabel]"
        ))
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            def click(label):
                for y, line in enumerate(t.read().splitlines(), 1):
                    if label in line:
                        x = hints["cell_len"](line[:line.index(label)]) + 1
                        os.write(t.fd, f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m".encode())
                        return
                raise AssertionError(label)

            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            def focus():
                return t.tm("display", "-p", "#{pane_id}:#{@preview}").strip()

            t.wait(lambda s: "FolderLabel" in s and "蓝色字" not in s)
            os.write(t.fd, b"KEEP_DRAFT")
            t.wait(lambda s: "KEEP_DRAFT" in s)
            click("FolderLabel")
            t.wait(lambda _: "DIR_OK.txt" in right() and focus() == "%0:")
            os.write(t.fd, F6)
            t.wait(lambda s: "v mark" in s and focus() == "%0:1")
            os.write(t.fd, b"gg")
            t.wait(lambda s: "蓝色字" in s and "最后一段" in s)
            assert "file://" not in t.tm("capturep", "-pe", "-t", "%0")
            for ambiguous in ("同名", "指标"):
                click(ambiguous)
                time.sleep(0.35)
                assert "DIR_OK.txt" in right() and focus() == "%0:1"
            # The cursor replaces the clicked glyph. The method title is
            # repeated elsewhere, but the four labels form a unique row.
            for label, name in (("页报", "page.html"), ("析方", "report.md"),
                                ("读数", "中文 说明.md"), ("图表", "plot.pdf")):
                click(label)
                t.wait(lambda _: name in right().splitlines()[1] and focus() == "%1:1")
            print("PASS four adjacent CJK links and repeated title in scrolled transcript")
            click("蓝色字")
            t.wait(lambda _: "PROBE_OK" in right() and focus() == "%1:1")
            click("代码定位")
            t.wait(lambda _: "source_line_142" in right() and "行 142" in right())
            t.buf = b""
            os.write(t.fd, b"f")
            t.wait(lambda _: b"yanzi f" in t.buf and b"48;5;220" in t.buf)
            os.write(t.fd, b"a")
            t.wait(lambda _: "source_line_020" in right() and "行 20" in right())
            print("PASS transcript Markdown click and Side hint jump on the same tab")
            click("最后一段")
            t.wait(lambda _: "SECOND_OK" in right())
            click("旧目录")
            t.wait(lambda _: "DIR_OK.txt" in right())
            os.write(t.fd, F6)
            t.wait(lambda s: "KEEP_DRAFT" in s and focus() == "%0:")
            print("PASS missing OSC 8, scrolled and wrapped Chinese links, directories, ambiguous titles and draft")


def narrow_source_and_table():
    """Exercise focused hints, a source gutter and raw/table switching at 80x24."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        (root / "auth.py").write_text("".join(
            f"def code_{i}(): pass\n" for i in range(1, 201)
        ))
        (root / "metrics.csv").write_text(
            "region,first,second,rate,comment\nNorth China,4280.5,3120.2,4.2,Peak winter wind\n"
        )
        history = next(root.rglob("*.jsonl"))
        history.write_text(history.read_text().replace(
            "- [ReportLabel]", r"- `auth.py:142`\n- [Data](metrics.csv)\n- [ReportLabel]"
        ))
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            def bar():
                return t.tm("display", "-p", "#{E:status-format[0]}")

            def pick(key):
                t.buf = b""
                os.write(t.fd, b"f")
                t.wait(lambda _: b"yanzi f" in t.buf and b"48;5;220" in t.buf)
                os.write(t.fd, key)

            t.wait(lambda s: "ReportLabel" in s)
            fcntl.ioctl(t.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            t.wait(lambda _: t.tm("display", "-p", "#{window_width}").strip() == "80")
            os.write(t.fd, F6)
            t.wait(lambda s: "v mark" in s and "auth.py" in s)
            pick(b"a")
            t.wait(lambda _: "142 def code_142" in right() and "行 142 · " in right())
            assert "/200" in right().splitlines()[-1]
            t.wait(lambda _: all(item in bar() for item in ("f 链接", "? 帮助", "i 输入")))
            os.write(t.fd, b"\t")
            t.wait(lambda _: "PREVIEW · OUTPUT" in bar())
            assert all(item in bar() for item in ("a 历史", "A 窗口", "? 帮助"))
            pick(b"s")
            t.wait(lambda _: "4280.5 3120.2" in right() and "p 原文" in bar())
            assert "80 B" in right().splitlines()[1]
            os.write(t.fd, b"p")
            t.wait(lambda _: "region,first" in right() and "p 表格" in bar())
            empty = root / "empty.csv"
            empty.touch()
            t.tm("set", "-w", "@side_uri", str(empty))
            t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
            t.wait(lambda _: "(空文件)" in right())
            for name in ("plot.png", "plot.pdf"):
                t.tm("set", "-w", "@side_uri", str(root / name))
                t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
                t.wait(lambda _: name in right() and "字符" in right())
                os.write(t.fd, b"++")
                t.wait(lambda _: "2×" in right())
                os.write(t.fd, b"hljk-")
                t.wait(lambda _: "1.5×" in right())
                os.write(t.fd, b"0")
                t.wait(lambda _: "1.5×" not in right() and name in right())
            print("PASS 80x24 source number, viewport, core hints and CSV toggle")


def scrolling():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d)
        history = next(root.rglob("*.jsonl"))
        earlier = root / "earlier.txt"
        earlier.write_text(f"{root}/plot.png\n" + "gap\n" * 36 + f"{root}/report.md\n")
        rows = [f"row{i}" for i in range(120)]
        rows[50] = str(earlier)
        history.write_text(
            history.read_text().replace(
                "- [ReportLabel]", r"\n".join(rows) + r"\n\n- [ReportLabel]"
            )
        )
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

            def key(data):
                t.buf = b""
                os.write(t.fd, data)

            def right():
                return t.tm("capturep", "-p", "-t", "%1")

            t.wait(lambda s: "WebLabel" in s)
            key(F6)
            t.wait(lambda s: "v mark" in s)
            key(b"f")
            t.wait(lambda _: b"yanzi f" in t.buf)
            up = b"\x1b[<64;12;8M"
            key(up * 40)
            t.wait(
                lambda s: (
                    "ReportLabel" not in s and "当前画面没有可选链接".encode() in t.buf
                )
            )
            key(up * 22)
            screen = t.wait(lambda s: "earlier.txt" in s and b"48;5;220" in t.buf)
            row = next(
                i
                for i, line in enumerate(screen.splitlines(), 1)
                if "earlier.txt" in line
            )
            key(f"\x1b[<0;8;{row}M\x1b[<0;8;{row}m".encode())
            t.wait(lambda _: "earlier.txt" in right())
            key(b"F")
            t.wait(lambda _: t.tm("display", "-p", "#{window_zoomed_flag}").strip() == "1")
            key(b"f")
            t.wait(lambda _: b"yanzi f" in t.buf and "plot.png" in right())
            down = b"\x1b[<65;105;8M"
            key(down)
            t.wait(lambda _: "当前画面没有可选链接".encode() in t.buf)
            key(down)
            t.wait(lambda _: b"48;5;220" in t.buf and "report.md" in right())
            key(b"s")  # A was previously used by the now off-screen plot.png
            t.wait(lambda _: "PROBE_OK" in right())
            print("PASS wheel bursts, empty pages and updated labels in Codex and Side")


def rendered():
    """An outer tmux renders the actual client bytes, including popup defaults."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=d, TMUX_TMPDIR=d, SSH_TTY="/dev/pts/test")
        history = next(root.rglob("*.jsonl"))
        extra = "  ".join(f"[Item{i}](<{root}/report.md>)" for i in range(15))
        history.write_text(
            history.read_text().replace(
                "- [ReportLabel]", extra + r"\n\n- [ReportLabel]"
            )
        )

        def tm(*args):
            return subprocess.check_output(
                ["tmux", "-S", root / "outer", *args],
                text=True,
                cwd=d,
                env=env,
                timeout=5,
            )

        def wait(text):
            for _ in range(100):
                if text in tm("capturep", "-p"):
                    return
                time.sleep(0.05)
            raise AssertionError(text)

        def grid():
            cells, badges = {}, {}
            for pos, char, style in re.findall(
                r"C (\d+,\d+) data=\(\d+,\d+,(.*?)\) flags=.*? (attr=.*?) link=",
                tm("capturep", "-pR"),
            ):
                if (char.strip() or "bg=default[" not in style) and not pos.startswith("36,"):
                    # Erased spaces and painted spaces can carry different
                    # ink. For plain spaces only the background is visible.
                    if char == " " and style.startswith("attr=NONE["):
                        style = re.sub(r" fg=\S+", "", style)
                    cells[pos] = char, style
                    if "bg=colour220[" in style:
                        badges[pos] = char
            return cells, badges

        tm(
            "-f",
            "/dev/null",
            "new",
            "-d",
            "-x",
            "150",
            "-y",
            "37",
            "--",
            "/usr/bin/env",
            "-u",
            "TMUX",
            "-u",
            "TMUX_PANE",
            "COLORTERM=truecolor",
            "TERM=xterm-256color",
            LAB / "yanzi",
            "--no-daemon",
            "resume",
            sid,
        )
        try:
            wait("WebLabel")
            tm("send-keys", "-l", "draft https://example.net/not-a-link")
            wait("draft https://")
            tm("send-keys", "F6")
            wait("v mark")
            before, _ = grid()
            assert len(before) > 100
            for key, expected in (("f", 30), ("a", 6), ("BSpace", 30)):
                tm("send-keys", key)
                for _ in range(50):
                    time.sleep(0.04)
                    cells, badges = grid()
                    if len(badges) == expected:
                        break
                assert len(badges) == expected, badges
                if key == "f":
                    original = badges
                elif key == "a":
                    assert "".join(badges.values()) == "AAASAD"
                else:
                    assert badges == original
                changed = [
                    pos
                    for pos, cell in before.items()
                    if pos not in badges and cells.get(pos) != cell
                ]
                assert not changed, changed[:10]
            print(
                "PASS rendered foreground/background and attributes unchanged outside badges"
            )
        finally:
            tm("kill-server")


if __name__ == "__main__":
    parsing()
    assignment()
    exercise()
    recovered_clicks()
    narrow_source_and_table()
    scrolling()
    rendered()
