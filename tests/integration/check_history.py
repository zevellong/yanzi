"""Offline checks for live Output navigation and read-only turn history."""

import json
import os
import re
import runpy
import sqlite3
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
history = runpy.run_path(str(LAB / "history.py"))


def records():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        with sqlite3.connect(root / "thread_history_1.sqlite") as db:
            db.executescript("""
            CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,final_agent_item_id);
            CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,item_json,rollout_ordinal);
            INSERT INTO thread_turns VALUES('A',1,1,'completed',3),('A',2,2,'inProgress',3),('B',1,1,'completed',3);
            """)
            for thread, turn in [("A", 1), ("A", 2), ("B", 1)]:
                for i, content in enumerate(
                    [
                        {"content": [{"type": "text", "text": thread + str(turn)}]},
                        {"text": "ignore"},
                        {"text": "result", "phase": "final_answer"},
                    ],
                    1,
                ):
                    db.execute(
                        "insert into thread_items values(?,?,?,?,?,?)",
                        (
                            thread,
                            turn,
                            i,
                            "userMessage" if i == 1 else "agentMessage",
                            json.dumps(content),
                            i,
                        ),
                    )
        assert list(history["paginated"](root, "A")) == [("A1", "result"), ("A2", "")]
    events = [
        {"type": "task_started"},
        {"type": "user_message", "message": "hello"},
        {"type": "agent_message", "phase": "commentary", "message": "ignore"},
        {"type": "task_complete", "last_agent_message": "done"},
    ]
    assert list(history["legacy"](events)) == [("hello", "done")]
    assert list(history["sections"]("# First\n~~~sh\n# ignore\n~~~\n  ## 下一章")) == [
        (0, "# First"),
        (4, "## 下一章"),
    ]
    assert "\x1b" not in history["clean"]("a\x1b[2J")
    sample = "# 标题\n\n> Note\n\n~~~py\n\tprint(1)\n~~~\n\n|x|y|\n|-|-|\n|1|2|"
    marks = list(history["blocks"](sample))
    assert [m.text for m in marks] == [
        sample,
        "> Note",
        "\tprint(1)",
        "|x|y|\n|-|-|\n|1|2|",
    ]
    source = "# Title\n\n**bold** and [label](https://example.org/)\n\n~~~py\nprint(42)\n~~~\n\n## Later"
    rendered, positions = history["layout"](source, 42, 153)
    screen = "\n".join(row.plain.rstrip() for row in rendered)
    assert "bold and label" in screen and "print(42)" in screen
    assert not any(s in screen for s in ("# Title", "**", "~~~", "https://"))
    assert "Later" in rendered[positions[8]].plain
    assert all(len(row.plain) <= 42 and "\x1b]" not in row.styled for row in rendered)
    linked, _ = history["layout"](
        "[V2EX 示例链接](https://v2ex.com/t/1208528) [file](file:///tmp/test) [bad](https://user:pwd@example.com)",
        10,
        153,
        client_links=True,
    )
    output = "".join(r.styled for r in linked)
    assert "\033]8;;https://v2ex.com/t/1208528\033\\" in output
    assert "\033]8;;file:" not in output and "user:pwd" not in output
    assert "https://" not in "".join(r.plain for r in linked)
    nav = runpy.run_path(str(LAB / "navigation.py"))
    painted = [
        "› 第一问",
        "• 第一答",
        "",
        "  末尾",
        "",
        "› 第二问",
        "• 第二答",
        "",
        "  \x1b[1m\x1b[38;2;3;4;5m\x1b[48;2;99;101;102m文\x1b[0m本",
        "",
        "   按键   功能",
        "  ━━━  ━━━",
        "   x   y",
        "",
        "  末尾",
        "",
    ]
    plain = [re.sub(r"\x1b\[[\d;]*m", "", line) for line in painted]
    assert nav["transcript_stops"](plain, painted) == (8, [1, 3, 5, 6, 10, 14])
    assert nav["transcript_stops"](["  字"], ["  \x1b[7m字\x1b[0m"])[0] == 0
    print("PASS paginated and legacy history, isolation, incomplete turn, fenced code")


def live(counts=False):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, SIDE_REMOTE="1")
        f = next(root.rglob("rollout*.jsonl"))
        rows = f.read_text().splitlines()
        with f.open("a") as stream:
            for i in range(6):
                reply = (
                    f"# Title {i}\n\nIntro\n\n## Middle {i}\n\n**bold**\n\n### End {i}\n\n"
                    + "\n".join(
                        f"Answer {i} row {n}" for n in range(80 if i == 1 else 6)
                    )
                )
                if i == 5:
                    reply += "\n\n~~~python\nprint('中文')\n~~~"
                for line in rows[1:]:
                    rec = json.loads(line)
                    p = rec["payload"]
                    val = (
                        f"Question {i}"
                        if p.get("role") == "user" or p.get("type") == "user_message"
                        else reply
                    )
                    if counts and i == 0 and val == "Question 0":
                        val += "".join(f"\nLog {line_no}" for line_no in range(12))
                    if "content" in p:
                        p["content"][0]["text"] = val
                    else:
                        p["message"] = val
                    print(json.dumps(rec), file=stream)
        if counts:
            folder = root / "home/.config/yanzi"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "settings.toml").write_text("count_prefix = true")
        with parts["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

            def send(raw):
                t.buf = b""
                os.write(t.fd, raw)
                time.sleep(0.22)
                t.read()

            def cursor():
                return next(
                    (
                        re.sub(r"\x1b\[[\d;]*m", "", line)
                        for line in t.tm("capturep", "-pe", "-t", "%0").splitlines()
                        if re.search(r"\x1b\[(?:0;)?(?:[1-6];)*7m", line)
                    ),
                    "",
                )

            def expect(key, text):
                send(key)
                t.wait(lambda _: text.encode() in t.buf, 3)

            t.wait(lambda s: "Answer 5" in s)
            if counts:
                send(b"\x1b[17~")
                t.wait(lambda s: "v mark" in s)
                send(b"a")
                expect(b"i", "放入 Codex")
                expect("中x文".encode(), "中x文")
                expect(b"\x1b[D\x7f\x1b[F", "中文")
                expect(b"\x1b[200~q/a\rnext\x1b[201~", "q/a↵next")
                expect(b"\x1b", "继续草稿")
                send(b"h")
                expect(b"i", "中文q/a↵next")
                send(b"\x03")
                expect(b"e", "放入 Codex")
                expect(b"!", "Question 4!")
                send(b"\r")
                t.wait(lambda s: "› Question 4" in s and t.tm("display", "-p", "#{cursor_flag}#{@preview}").strip() == "1")
                assert "Question 4!" in t.read().splitlines()[-4]
                send(b"\x1b[17~")
                send(b"#")
                send(b"/Middle 1")
                send(b"\r")
                send(b"J")
                t.wait(lambda _: "Middle 1" in cursor(), 4)
                # J highlights the row just before the history popup closes.
                t.wait(lambda _: b"yanzi PREVIEW" in t.buf)

                def jump(key, n, center=False):
                    send(key)
                    def at_target(screen):
                        lines = screen.splitlines()
                        title = f"Title {n}"
                        if title not in cursor():
                            return False
                        if center:
                            return any(title in line for line in lines[13:17])
                        if n == 0:
                            # A long pasted log must not push the answer down.
                            return title in lines[2]
                        return lines[0] == f"› Question {n}" and title in lines[3]
                    t.wait(at_target, 4)

                # The same long answer starts offscreen on every pass.
                # Check actual viewport placement as well as cursor text.
                for seq in (b"[", b"[[", b"2["):
                    send(b"42j")
                    t.wait(lambda s: "Title 1" not in s and "Answer 1 row" in cursor())
                    if seq == b"[":
                        jump(seq, 1)
                        jump(b"[", 0)
                    else:
                        jump(seq, 0)
                    jump(b"]", 1)
                jump(b"z[", 0, center=True)
                jump(b"z]", 1, center=True)
                print("PASS clipped answer, short and long prompts, [[, 2[, ] and centered z[ / z]")
                send(b"}")
                t.wait(lambda _: "Middle 1" in cursor())
                send(b"12j")
                t.wait(lambda _: "Answer 1 row" in cursor(), 3)
                expected = cursor()
                send(b"3j")
                send(b"3k")
                assert cursor() == expected
                for seq in (b"zz", b"zb", b"zt"):
                    send(seq)
                    t.wait(lambda _: cursor() == expected)
                send(b"0")
                send(b"v2l")
                send(b"y")
                assert t.tm("show-buffer").strip() == "Ans"
                send(b"gv")
                send(b"ly")
                assert t.tm("show-buffer").strip() == "Answ"
                send(b"y$")
                assert t.tm("show-buffer").strip().startswith("wer 1 row")
                send(b"yy")
                assert t.tm("show-buffer").strip() == expected.strip()
                send(b"*")
                t.wait(lambda _: "Answer" in cursor())
                assert t.tm("display", "-p", "#{E:@finding}").strip() == "0"
                send(b"i")
                t.wait(lambda s: "› Question 4" in s and "Question 4" in s.splitlines()[-4])
                print("PASS e editable draft, counts, align, gv, y$, yy, *")
                return
            send("MY-DRAFT[]#【】".encode())
            send(b"\x1b[17~")
            t.wait(lambda s: "v mark" in s)
            for k, want in [
                (b"{", "End 5"),
                (b"{", "bold"),
                (b"{", "Middle 5"),
                (b"{", "Title 5"),
                (b"{", "Question 5"),
                (b"}", "Title 5"),
                (b"}", "Middle 5"),
                (b"[", "Title 4"),
                (b"]", "Title 5"),
                ("【".encode(), "Title 4"),
                ("】".encode(), "Title 5"),
                ("［".encode(), "Title 4"),
                ("］".encode(), "Title 5"),
                ("｛".encode(), "Question 5"),
                ("｝".encode(), "Title 5"),
                (b"z[", "Title 4"),
                ("z】".encode(), "Title 5"),
                (b"z{", "Question 5"),
                (b"z}", "Title 5"),
            ]:
                send(k)
                t.wait(lambda _, target=want: target in cursor(), 2)
            send(b"\x1b[<64;12;13M" * 18)
            send(b"{")
            t.wait(lambda _: cursor().strip())
            initial = t.read()
            send(b"#")
            expect("/【】".encode(), "【】")
            send(b"\x1b")
            expect(b"/Middle 1", "Middle 1")
            expect(b"\r", "Middle 1")
            expect(b"G", "Answer 1 row 79")
            expect(b"p", "Question 1")
            expect(b"g", "Title 1")
            send(b"q")
            assert t.read() == initial
            send(b"a")
            send(b"\r")
            assert t.tm("show-buffer").rstrip("\n") == reply
            # One header row, two gutter cells and one-based coordinates.
            rows, _ = history["layout"](reply, 147, 153)
            row = next(i for i, r in enumerate(rows, 2) if "print(" in r.plain)

            def mouse(x, y, b=0, up=False):
                return f"\x1b[<{b};{x};{y}{'m' if up else 'M'}".encode()

            def selected(want):
                got = t.tm("show-buffer").rstrip("\n")
                assert got == want, (got[:80], want[:80])

            x = rows[row - 2].plain.index("print(") + 3
            send(mouse(x, row) + mouse(x, row, up=True))
            selected(reply)
            send(b"y")
            selected(reply)
            # Hold and move before release. The popup must paint intermediate
            # selection feedback without writing to the clipboard.
            send(mouse(x, row))
            send(mouse(x + 2, row, 32))
            assert b"pri" in t.buf, t.buf[-200:]
            selected(reply)
            send(mouse(x + 4, row, up=True))
            selected("print")
            send(b"y")
            selected("print")
            send(mouse(x + 10, row) + mouse(x + 7, row, up=True))
            selected("中文")
            send(mouse(x, row) + mouse(x + 2, row, 32) + mouse(x, row, up=True))
            selected("中文")
            # Dragging over the header must not switch turns.
            send(mouse(3, 1) + mouse(8, 1, 32) + mouse(8, 1, up=True))
            intro = next(i for i, r in enumerate(rows, 2) if "Intro" in r.plain)
            bold = next(i for i, r in enumerate(rows, 2) if "bold" in r.plain)
            send(mouse(6, bold) + mouse(3, intro, 32) + mouse(3, intro, up=True))
            selected(
                "\n".join(r.plain.rstrip() for r in rows[intro - 2 : bold - 2])
                + "\nbold"
            )
            send(b"\x1b")
            send(b"y")
            selected(reply)
            print(
                "PASS history live highlight, release, reverse CJK, multiline and cancelled header drag"
            )
            send(b"ggk\r")
            assert t.tm("show-buffer").rstrip("\n") == "print('中文')"
            send(b"j\r")
            assert t.tm("show-buffer").rstrip("\n") == reply
            expect(b"h", "Answer 4 row 0")
            expect(b"l", "Answer 5 row 0")
            send(b"k")
            send(b"y")
            assert t.tm("show-buffer").rstrip("\n") == "print('中文')"
            send(b"gg")
            send(b"y")
            assert t.tm("show-buffer").rstrip("\n") == reply
            expect(b"[", "Answer 4 row 0")
            expect(b"]", "Answer 5 row 0")
            expect("【".encode(), "Answer 4 row 0")
            expect("】".encode(), "Answer 5 row 0")
            expect(b"\x1b[D", "Answer 4 row 0")
            expect(b"\x1b[C", "Answer 5 row 0")
            expect(b"p", "Question 5")
            send(b"\r")
            assert t.tm("show-buffer").rstrip("\n") == "Question 5"
            send(b"\x1b")
            assert t.read() == initial
            send(b"a")
            send(b"h")
            send(b"J")
            t.wait(lambda _: "Title 4" in cursor(), 3)
            send(b"a")
            send(b"k")
            send(b"J")
            t.wait(lambda _: "print(" in cursor(), 3)
            send(b"#")
            send(b"/Middle 1")
            send(b"\r")
            send(b"J")
            t.wait(lambda _: "Middle 1" in cursor(), 4)
            send(b"]")
            t.wait(lambda _: "Title 2" in cursor(), 3)
            send(b"[")
            t.wait(lambda _: "Title 1" in cursor(), 3)
            print("PASS locate a distant heading, jump over long reply and back")
            send(b"a")
            send(b"/Question 1")
            expect(b"\r", "Answer 1 row 0")
            send(b"\r")
            assert "Answer 1 row 79" in t.tm("show-buffer")
            print(
                "PASS selected code, prompt, full Markdown, arrows and search across turns"
            )
            send(b"\x1b[17~")
            t.wait(
                lambda s: (
                    "MY-DRAFT[]#【】" in s
                    and t.tm("display", "-p", "#{cursor_flag}#{@preview}").strip()
                    == "1"
                )
            )
            send(b"\x1b[17~")
            send(b"a")
            expect(b"e", "放入 Codex")
            expect(b"\r", "保留草稿")
            send(b"\x19")
            assert t.tm("show-buffer").strip() == "Question 5"
            send(b"\x03")
            send(b"\x1b[17~")
            t.wait(
                lambda s: (
                    "MY-DRAFT[]#【】" in s
                    and t.tm("display", "-p", "#{cursor_flag}#{@preview}").strip()
                    == "1"
                )
            )
            print(
                "PASS Output headings after wheel, outline search, prompt, answer ends, turns and draft"
            )


if __name__ == "__main__":
    records()
    live(counts=True)
    live()
