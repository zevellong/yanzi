"""Offline yanzi keyboard tests in a private HOME. No real account or clipboard."""

import json
import os
import re
import runpy
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from rich.cells import cell_len

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
Terminal = parts["Terminal"]


def test_picker():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        sub = root / "sample-dir"
        history = next(root.rglob("rollout-*.jsonl"))
        rows = [json.loads(line) for line in history.read_text().splitlines()]
        rows[0]["payload"]["cwd"] = str(sub)
        history.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with (root / "home/config.toml").open("a") as config:
            config.write(f'\n[projects."{sub}"]\ntrust_level="trusted"\n')

        def picker():
            t.wait(lambda s: "Resume a previous session" in s and "Link test" in s)
            assert "q 退出" in t.tm("display", "-p", "#{E:status-format[0]}")

        def directory():
            os.write(t.fd, b"\r")
            t.wait(lambda s: "Working directory" in s and "esc use session" in s)
            assert "Esc 返回会话列表" in t.tm("display", "-p", "#{E:status-format[0]}")

        def quit_picker():
            os.write(t.fd, b"q")
            t.wait(lambda _: not t.sock.parent.exists(), 5)

        with Terminal(root, env, ["--no-daemon"]) as t:
            picker()
            os.write(t.fd, b"Lq")
            t.wait(lambda s: "Search: Lq" in s)
            os.write(t.fd, b"\x1b")
            picker()
            quit_picker()

        with Terminal(root, env, ["--no-daemon", "--yolo"]) as t:
            for _ in range(2):
                picker()
                pid = t.tm("display", "-p", "#{pane_pid}").strip()
                directory()
                os.write(t.fd, b"\x1b")
                picker()
                assert not Path("/proc", pid).exists()
                assert t.tm("show", "-pv", "remain-on-exit").strip() == "on"
                assert not t.tm("display","-p","#{@picker_restart}").strip()
                assert "--yolo" in t.tm("display", "-p", "#{pane_start_command}")
            directory()
            quit_picker()

        with Terminal(root, env, ["--no-daemon", "resume", "--all"]) as t:
            picker()
            directory()
            os.write(t.fd, b"\r")
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"q")
            t.wait(lambda s: "› q" in s)
            assert "返回会话列表" not in t.tm("display", "-p", "#{E:status-format[0]}")

        with Terminal(root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "esc use session" in s)
            assert "返回会话列表" not in t.tm("display", "-p", "#{E:status-format[0]}")
            os.write(t.fd, b"\x1b")
            t.wait(lambda s: "ReportLabel" in s)
        # Only mutate the temporary fixture, after native resume tests.
        with Terminal(root, env, ["--no-daemon"]) as t:
            picker()
            with sqlite3.connect(root / "home/thread_history_1.sqlite") as db:
                db.execute(
                    "CREATE TABLE thread_turns(thread_id,status,rollout_ordinal)"
                )
                db.execute(
                    "INSERT INTO thread_turns VALUES(?, 'inProgress', 1)", (sid,)
                )
                db.commit()
                with sqlite3.connect(root / "home/state_5.sqlite") as meta:
                    meta.execute(
                        "UPDATE threads SET name='Alpha', history_mode='paginated' WHERE id=?",
                        (sid,),
                    )
                t.buf = b""
                t.wait(lambda _: "进行中  Alpha".encode() in t.buf, 4)
                db.execute("INSERT INTO thread_turns VALUES(?, 'completed', 2)", (sid,))
                db.commit()
                t.buf = b""
                t.wait(lambda _: "已完成  Alpha".encode() in t.buf, 4)
            quit_picker()
            print("PASS native picker status refresh and title")

        print(
            "PASS picker back twice, quit at both levels, search, normal and direct resume"
        )


def test_single_side():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        settings = root / "home/.config/yanzi/settings.toml"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text("remember_focus = false\n")
        path = root / "test.docx"
        path.write_bytes(b"PK\x00")
        with Terminal(root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            env["YANZI_SOCKET"] = str(t.sock)

            def panes():
                return t.tm("list-panes", "-F", "#{pane_id} #{pane_pid}").splitlines()

            def selected(pane):
                t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == pane)

            def doc_open():
                return "test.docx" in "".join(
                    t.tm("capture-pane", "-p", "-t", "%1").splitlines()[1:2]
                )

            assert len(panes()) == 1 and not (t.sock.parent / "w0" / "side").exists()
            t.tm("set", "-w", "@side_uri", str(path))
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda _: t.tm("display", "-p", "#{@preview}").strip() == "1")
            request = [
                "-c",
                "import sys; sys.path.insert(0,sys.argv[1]); "
                "from yanzi_cli.workspace.open import show; show(sys.argv[2])",
                LAB.parents[1], path,
            ]
            jobs = [[LAB / "open.py"], *([request] * 7)]
            procs = [
                subprocess.Popen([sys.executable, "-I", *args], env=env)
                for args in jobs
            ]
            try:
                assert all(p.wait(timeout=7) == 0 for p in procs)
            finally:
                for proc in procs:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=3)
            t.wait(lambda _: doc_open())
            original = panes()
            assert len(original) == 2, original
            selected("%1")
            for key in (b"i", b"q", b"i"):
                os.write(t.fd, key)
                selected("%0")
                # Focus moves first. Input becomes live after the native pager closes.
                if key == b"i":
                    t.wait(lambda _: not t.tm("display", "-p", "#{@preview}").strip())
                    os.write(t.fd, b"\x1b[17~")
                    t.wait(lambda _: t.tm("display", "-p", "#{@preview}").strip() == "1")
                os.write(t.fd, b"\t")
                selected("%1")
                assert panes() == original and doc_open()
            # Several real clients open different files while a viewer is alive.
            jobs = []
            for i in range(5):
                item = root / f"burst-{i}.txt"
                item.write_text(f"DOCUMENT_{i}")
                jobs.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-I",
                            "-c",
                            "import runpy,sys; runpy.run_path(sys.argv[1])['show'](sys.argv[2])",
                            LAB / "open.py",
                            item,
                        ],
                        env=env,
                    )
                )
            assert all(job.wait(timeout=5) == 0 for job in jobs)

            def document():
                return t.tm("capture-pane", "-p", "-t", "%1").splitlines()[3].strip()

            t.wait(lambda _: document().startswith("DOCUMENT_"))
            time.sleep(0.4)
            found = {document()}
            for _ in range(4):
                prev = document()
                os.write(t.fd, b"H")
                t.wait(lambda _, prev=prev: document() != prev)
                found.add(document())
            assert found == {f"DOCUMENT_{i}" for i in range(5)}, found
            viewer = int(t.tm("display", "-p", "-t", "%1", "#{pane_pid}"))
            assert panes() == original
            os.write(t.fd, b"q")
            selected("%0")

            def switches():
                return int(
                    re.search(
                        r"^voluntary_ctxt_switches:\s*(\d+)",
                        Path(f"/proc/{viewer}/status").read_text(),
                        re.MULTILINE,
                    )[1]
                )

            time.sleep(0.25)
            count = switches()
            time.sleep(0.7)
            assert switches() - count < 3
            os.kill(viewer, signal.SIGKILL)
            t.wait(lambda _: len(panes()) == 1)
            os.write(t.fd, b"t")
            selected("%2")
            t.wait(lambda _: "目录" in t.tm("capture-pane", "-p", "-t", "%2"))
            assert len(panes()) == 2
            os.write(t.fd, b"q")
            selected("%0")
            os.write(t.fd, b"t")
            selected("%2")
            t.wait(lambda _: "目录" in t.tm("capture-pane", "-p", "-t", "%2"))
            print(
                "PASS lazy Side, concurrent files, idle hide, crash recovery and empty reuse"
            )


def test_sidebar():
    """Exercise both chat commands in Codex itself, without a real account."""
    import threading
    from http.server import HTTPServer

    for width, command, existing in (
        (150, "/side", True),
        (230, "/btw PING_YANZI", True),
        (82, "/side PING_YANZI", False),
    ):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env, sid = parts["fixture"](root)
            env.update(TMUX_TMPDIR=d, TMPDIR=d)
            reply, _, allow, _ = parts["responder"](
                f"[侧聊图片](<{root}/plot.png>)\n\n{root}/report.md"
            )
            allow.set()
            with HTTPServer(("127.0.0.1", 0), reply) as http:
                config = root / "home/config.toml"
                config.write_text(
                    config.read_text().replace(
                        "127.0.0.1:1/", f"127.0.0.1:{http.server_port}/"
                    )
                )
                worker = threading.Thread(target=http.serve_forever, daemon=True)
                worker.start()
                try:
                    with Terminal(root, env, ["--no-daemon", "resume", sid]) as t:
                        check_chat(t, width, command, existing)
                finally:
                    http.shutdown()
                    worker.join(3)
            print("PASS single sidebar, image, drafts, return and tabs", width, command)


def check_chat(t, width, command, existing):
    import fcntl
    import struct
    import termios

    def layout():
        return t.tm(
            "display",
            "-p",
            "-t",
            "%0",
            "#{window_panes}:#{window_zoomed_flag}:#{E:@native_side}",
        ).strip()

    def side():
        return t.tm("capturep", "-p", "-t", "%1")

    def key(data):
        os.write(t.fd, data)
        time.sleep(0.18)  # Separate typed input from Codex paste detection.
        t.read()

    def click(label):
        for y, line in enumerate(t.read().splitlines(), 1):
            if label in line:
                x = cell_len(line.partition(label)[0]) + 2
                key(f"\033[<0;{x};{y}M\033[<0;{x};{y}m".encode())
                return
        raise AssertionError(label)

    t.wait(lambda s: "ReportLabel" in s)
    fcntl.ioctl(t.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 37, width, 0, 0))
    t.wait(lambda _: t.tm("display", "-p", "#{pane_width}").strip() == str(width))
    if existing:
        click("ReportLabel")
        t.wait(lambda _: "PROBE_OK" in side() and layout() == "2:0:0")
    key(command.encode())
    t.wait(lambda s: "› " + command in s)
    key(b"\r")
    t.wait(lambda _: layout() == ("2:1:1" if existing else "1:0:1"))
    if command == "/side":
        key(b"PING_YANZI")
        t.wait(lambda s: "› PING_YANZI" in s)
        key(b"\r")
    t.wait(lambda s: "侧聊图片" in s)
    key(b"SIDE_DRAFT")
    t.wait(lambda s: "› SIDE_DRAFT" in s)
    if width >= 150:
        key(b"\x18c")
        t.wait(lambda _: int(t.tm("display", "-p", "#{cursor_x}")) < 5)
        key(b"MAIN_DRAFT")
        t.wait(lambda s: "› MAIN_DRAFT" in s and "› SIDE_DRAFT" in s)
    click("侧聊图片")
    t.wait(lambda _: layout() == "2:0:0" and "plot.png" in side())
    if existing:
        assert "report.md" in side()
    key(b"\x18s")
    t.wait(lambda s: layout() == "2:1:1" and "› SIDE_DRAFT" in s)
    if width >= 150:
        assert "› MAIN_DRAFT" in t.read()
    key(b"\x1b[17~")
    t.wait(lambda _: t.tm("display", "-p", "#{E:@transcript}").strip() == "1")
    key(b"\t")
    t.wait(lambda _: layout() == "2:0:0" and "plot.png" in side())


def child_fixture(home, sid, name="child", nickname="Tester"):
    src = next(home.rglob(f"*{sid}.jsonl"))
    child = str(getattr(uuid, "uuid7", uuid.uuid4)())
    lines = src.read_text().splitlines()
    meta = json.loads(lines[0])
    sp = {
        "parent_thread_id": sid,
        "depth": 1,
        "agent_path": f"/root/{name}",
        "agent_nickname": nickname,
        "agent_role": None,
    }
    meta["payload"].update(
        id=child,
        source={"subagent": {"thread_spawn": sp}},
        agent_path=f"/root/{name}",
        agent_nickname=nickname,
        thread_source="subagent",
    )
    src.with_name(src.name.replace(sid, child)).write_text(
        json.dumps(meta)
        + "\n"
        + "\n".join(lines[1:]).replace("ReportLabel", "CHILD_TEST")
        + "\n"
    )
    return child


def test_subagents():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        home = root / "home"
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        # Exercise the V2 action via a fixture-only Preview binding.
        cfg = home / ".config/yanzi/keymap.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('[preview]\nA="host.subagents"\n')
        child = child_fixture(home, sid)
        child_fixture(home, sid, "second", "Other")
        with Terminal(root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)

            def right():
                return t.tm("capture-pane", "-p", "-t", "%1")

            def active():
                return (
                    t.tm("display", "-p", "-t", "%0", "#{pane_title}")
                    .strip()
                    .removesuffix("...")
                )

            if t.tm("display", "-p", "#{@preview}").strip() != "1":
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda _: t.tm("display", "-p", "#{@preview}").strip() == "1")
            os.write(t.fd, b"A")
            t.wait(lambda _: "child" in right() and "Other" in right())
            os.write(t.fd, b"gg")
            t.wait(lambda _: right().splitlines()[5].strip().startswith("❯"))
            os.write(t.fd, b"\x1b[B")
            t.wait(lambda _: right().splitlines()[6].strip().startswith("❯"))
            os.write(t.fd, b"k")
            t.wait(lambda _: right().splitlines()[5].strip().startswith("❯"))
            if "❯ child" not in right():
                os.write(t.fd, b"j")
                t.wait(lambda _: "❯ child" in right())
            os.write(t.fd, b" ")
            t.wait(lambda _: "子代理预览" in right() and "Tester" in right())
            assert sid.startswith(active())
            os.write(t.fd, b"\x1b")
            t.wait(lambda _: "❯ child" in right())
            os.write(t.fd, b"A")
            time.sleep(0.25)
            assert right().splitlines()[0].count("子代理") == 1
            left = int(t.tm("display", "-p", "-t", "%1", "#{pane_left}"))
            y = next(
                i for i, line in enumerate(right().splitlines(), 1) if "❯ child" in line
            )
            os.write(t.fd, f"\x1b[<0;{left + 5};{y}M\x1b[<0;{left + 5};{y}m".encode())
            t.wait(lambda _: "CHILD_TEST" in t.tm("capture-pane", "-p", "-t", "%2"))
            assert sid.startswith(active())
            # The child owns native Insert keys. Invoke the same action
            # directly so a fixture shortcut can't type into its draft.
            t.tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/control.py" host.subagents')
            t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == "%1")
            os.write(t.fd, b" ")
            t.wait(lambda _: "子代理预览" in right())
            assert right().splitlines()[0].count("child") == 1
            assert sid.startswith(active())
            # Only the child's own public message may appear, even if the
            # rollout includes inherited turns and arbitrary tool output.
            with sqlite3.connect(home / "thread_history_1.sqlite") as db:
                db.executescript("""
                CREATE TABLE thread_turns(thread_id,turn_id,status,duration_ms,final_agent_item_id,rollout_ordinal);
                CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,item_json,rollout_ordinal);
                """)
                db.executemany(
                    "INSERT INTO thread_turns VALUES(?,?,?,?,?,?)",
                    [
                        (sid, "old", "completed", 0, "x", 3),
                        (child, "old", "completed", 0, "x", 3),
                        (child, "test", "inProgress", None, None, 1),
                    ],
                )
                db.executemany(
                    "INSERT INTO thread_items VALUES(?,?,?,?,?,?)",
                    [
                        (
                            child,
                            turn,
                            item,
                            kind,
                            json.dumps({"text": text, "phase": "commentary"}),
                            idx,
                        )
                        for idx, (turn, item, kind, text) in enumerate(
                            [
                                ("old", "x", "agentMessage", "INHERITED"),
                                ("test", "a", "agentMessage", "LIVE_OK"),
                                ("test", "b", "commandExecution", "PRIVATE_TOOL"),
                            ]
                        )
                    ],
                )
                db.commit()
                os.write(t.fd, b"i")
                t.wait(lambda _: "LIVE_OK" in right())
                assert "INHERITED" not in right() and "PRIVATE_TOOL" not in right()
                db.execute(
                    "UPDATE thread_turns SET status='completed',final_agent_item_id='z' WHERE turn_id='test'"
                )
                db.execute(
                    "INSERT INTO thread_items VALUES(?,?,?,?,?,?)",
                    (
                        child,
                        "test",
                        "z",
                        "agentMessage",
                        json.dumps({"text": "FINAL_OK"}),
                        4,
                    ),
                )
                db.commit()
                t.wait(lambda _: "FINAL_OK" in right() and "已完成" in right())
                assert t.tm("display", "-p", "#{pane_id}").strip() == "%0"
            clients = t.tm("list-panes", "-a", "-F", "#{pane_pid}").splitlines()
            assert len(clients) == 3
        for _ in range(40):
            if not any(Path("/proc", pid).exists() for pid in clients):
                break
            time.sleep(0.05)
        assert not any(Path("/proc", pid).exists() for pid in clients)
        print(
            "PASS subagent picker, click, scoped messages, hidden client cleanup and unchanged Main"
        )


def test():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, SSH_TTY="/dev/pts/demo")
        with (root / "home/config.toml").open("a") as config:
            config.write("""
[tui.keymap.global]
select_transcript = ["alt-r"]
toggle_raw_output = ["alt-shift-r"]
[tui.keymap.pager]
half_page_up = ["ctrl-u", "u"]
half_page_down = ["ctrl-d", "d"]
""")
        with Terminal(root, env, ["--no-daemon"]) as t:

            def key(s):
                os.write(t.fd, s.encode())
                time.sleep(0.095)
                t.read()

            def fmt(s):
                return t.tm("display", "-p", s).strip()

            def selected(i):
                t.wait(lambda _: fmt("#{pane_id}") == "%" + str(i), 2)

            def right():
                return t.tm("capture-pane", "-p", "-t", "%1")

            def bar():
                if status() != "on":
                    return ""
                return re.sub(r"#\[[^]]*\]", "", fmt("#{E:status-format[0]}"))

            def check_split():
                host, separator, side = bar().partition("│")
                assert separator and "yanzi" in host and "PREVIEW" in side
                assert cell_len(host) + 1 == int(
                    t.tm("display", "-p", "-t", "%1", "#{pane_left}")
                )
                assert "? 帮助" not in right()
                assert cell_len(host + separator + side) <= int(fmt("#{window_width}"))

            def click_side(tag):
                left = int(t.tm("display", "-p", "-t", "%1", "#{pane_left}"))
                for y, line in enumerate(right().splitlines(), 1):
                    if tag in line:
                        x = left + cell_len(line[: line.index(tag)]) + 1
                        key(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")
                        return
                raise AssertionError((tag, right()))

            def check_buffer(text):
                t.wait(lambda _: t.tm("save-buffer", "-").strip() == text, 2)

            def help_and_back(shortcut, pane):
                t.buf = b""
                key(shortcut)
                t.wait(lambda _: "1 常用".encode() in t.buf, 3)
                key("\t")
                t.wait(lambda _: "移动与翻页".encode() in t.buf, 3)
                key("G")
                t.wait(lambda _: "窗口与会话".encode() in t.buf, 3)
                key("\x1b")
                time.sleep(0.55)
                selected(pane)
                assert "Hello" in right()

            def status():
                return t.tm("show", "-gv", "status").strip()

            def click(tag):
                for y, line in enumerate(t.read().splitlines(), 1):
                    if tag in line:
                        x = line.index(tag) + 1
                        key(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")
                        return
                raise AssertionError(tag)

            t.wait(lambda s: "Link test" in s)
            key("\r")
            assert "Command Center" not in t.wait(lambda s: "ReportLabel" in s)
            assert status() == "on"
            assert "*:ech@:el1@" not in t.tm("show", "-sv", "terminal-overrides")
            key("i;1;test")
            t.wait(lambda s: "i;1;test" in s)
            key("\x1b[17~")
            t.wait(lambda _: fmt("#{E:@transcript}") == "1")
            key("v")
            t.wait(lambda _: fmt("#{E:@selecting}") == "1")
            key("\x1b")
            t.wait(lambda _: fmt("#{E:@selecting}") == "0")
            key("i")
            t.wait(lambda s: "i;1;test" in s and not fmt("#{@preview}"))
            key("\x1b[17~")
            t.wait(lambda _: fmt("#{E:@transcript}") == "1")
            print("PASS input punctuation, F6, visual and intact draft")
            target = root / ("a" * 60 + "end.txt")
            target.write_text("WRAPPED_OK")
            (root / "report.md").write_text(
                "Hello 你好 ABC\n\nNext item\n\n"
                f"- [{'标题' * 16}点这里](<中文 说明.md>)\n\n{target}\n"
            )
            click("ReportLabel")
            t.wait(lambda _: "Hello" in right())
            selected(1)
            t.wait(lambda _: "PREVIEW" in bar())
            check_split()
            help_and_back("?", 1)
            # A Markdown tab offers Copy path in the first row on the right.
            t.buf = b""
            key("?")
            t.wait(lambda _: "h/l 换栏".encode() in t.buf, 3)
            key("l\r")
            check_buffer(str(root / "report.md"))
            selected(1)
            t.buf = b""
            key("?")
            t.wait(lambda _: "1 常用".encode() in t.buf, 3)
            key("/search.open\r")
            t.wait(lambda _: "Enter 查找" in bar(), 3)
            key("\x1b")
            selected(1)
            key("F")
            t.wait(lambda _: fmt("#{window_zoomed_flag}") == "1")
            help_and_back("?", 1)
            key("F")
            t.wait(lambda _: fmt("#{window_zoomed_flag}") == "0")
            key("\t")
            selected(0)
            help_and_back("?", 0)
            t.buf = b""
            key("?")
            t.wait(lambda _: "h/l 换栏".encode() in t.buf, 3)
            key("\x1b[C\r")  # Switch pane in the Output right column.
            selected(1)
            print("PASS help in split and fullscreen")
            for tag, result in [("点这里", "SECOND_OK"), ("end.txt", "WRAPPED_OK")]:
                click_side(tag)
                t.wait(lambda _, result=result: result in right(), 3)
                key("x")
                t.wait(lambda _: "Hello" in right())
            print(
                "PASS click wrapped Chinese title / path",
                flush=True,
            )
            click_side("Hello")
            key("vllll")
            t.wait(lambda _: "Visual" in right() or "Esc 取消" in bar())
            key("y")
            check_buffer("Hello")
            key("Vjy")
            check_buffer("Hello 你好 ABC")
            key("c")
            check_buffer(str(root / "report.md"))
            key("v")
            key("\x1b")
            t.wait(lambda _: "Visual" not in right())
            key("/")
            key("i;")
            t.wait(lambda _: "/ i;" in right() and "Enter 查找" in bar())
            key("\x1b")
            time.sleep(0.3)
            key("q")
            t.wait(lambda _: fmt("#{window_zoomed_flag}") == "1")
            key("\t")
            selected(1)
            assert "Hello" in right()
            key("i")
            selected(0)
            t.wait(lambda s: "i;1;test" in s)
            print("PASS Side Markdown, copy text and path, search, restore")
        env["KONSOLE_VERSION"] = "261200"
        with Terminal(root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            assert status() == "on"
            assert "*:ech@:el1@" in t.tm("show", "-sv", "terminal-overrides")
            click("ReportLabel")
            t.wait(lambda _: "Hello" in right())
            assert "? 帮助" not in right()
            print("PASS Konsole overrides", flush=True)


if __name__ == "__main__":
    test_picker()
    test_single_side()
    test_subagents()
    test_sidebar()
    test()
