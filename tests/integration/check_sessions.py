"""Exercise the launcher in a real PTY with private metadata and recording hosts."""

import fcntl
import json
import os
import runpy
import sqlite3
import struct
import subprocess
import tempfile
import termios
import time
import uuid
from pathlib import Path
from unittest.mock import patch

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
api = runpy.run_path(str(LAB / "sessions.py"))


def exercise(root):
    env, codex_id = parts["fixture"](root)
    home = root / "home"
    project = root / "项目 A"
    project.mkdir()
    state = home / ".local/state/yanzi/last-agent"
    tools = root / "bin"
    tools.mkdir()
    env.update(PATH=f"{tools}:/usr/bin:/bin", TMPDIR=str(root), TMUX_TMPDIR=str(root))
    for name in ("claude", "agy"):
        tool = tools / name
        tool.write_text("""#!/usr/bin/python3 -I
import os,json,sys
from pathlib import Path
(Path.home()/"invoked").write_text(json.dumps([Path(sys.argv[0]).name,os.getcwd(),sys.argv[1:]]))
print("HOST_OK",flush=True)
input()
""")
        tool.chmod(0o700)
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute(
            "CREATE TABLE threads(id, title, name, updated_at, cwd, archived, source, thread_source)"
        )
        for archived, source, title in [
            (0, "user", "CodexRow"),
            (1, "user", "Hidden1"),
            (0, "subagent", "Hidden2"),
            (0, "tui_side_chat", "Hidden3"),
        ]:
            db.execute(
                "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)",
                (codex_id, "first", title, 10, str(root), archived, "cli", source),
            )
    folder = home / ".claude/projects/fixture"
    folder.mkdir(parents=True)
    first, second, agy_id = (str(uuid.uuid4()) for _ in range(3))
    for i, sid in enumerate((first, second)):
        file = folder / (sid + ".jsonl")
        file.write_text(
            json.dumps(
                {
                    "type": "user",
                    "cwd": str(project),
                    "message": {"content": "unrenamed"},
                }
            )
            + "\n"
            + json.dumps({"customTitle": "ClaudeRow" + str(i) + "\x1b[31m"})
            + "\n{"
        )
        os.utime(file, (100 - i, 100 - i))
    agy = home / ".gemini/antigravity-cli"
    (agy / "conversations").mkdir(parents=True)
    (agy / "conversations" / (agy_id + ".db")).touch()
    with sqlite3.connect(agy / "conversation_summaries.db") as db:
        db.execute(
            "CREATE TABLE conversation_summaries(conversation_id,title,preview,workspace_uris,last_modified_time,parent_conversation_id)"
        )
        for sid in (agy_id, str(uuid.uuid4())):
            db.execute(
                "INSERT INTO conversation_summaries VALUES(?,?,?,?,?,?)",
                (
                    sid,
                    "AgyRow",
                    "",
                    json.dumps([project.as_uri()]),
                    "2026-12-01 00:00:00+00:00",
                    "",
                ),
            )
    with patch.dict(os.environ, env, clear=True):
        assert [s.title for s in api["sessions"]("codex")] == ["CodexRow"]
        assert [s.sid for s in api["sessions"]("claude")] == [first, second]
        assert api["sessions"]("agy") == [
            api["Session"](agy_id, "AgyRow", str(project), 1796083200)
        ]
        assert api["arguments"]("codex", api["sessions"]("codex")[0]) == [
            "resume",
            codex_id,
        ]
        assert api["clean"]("\x1bX\nY") == "X Y"
    print(
        "PASS session indexes, stale rows, subagents, renamed titles and Unicode paths"
    )

    def drive(args, sequence, expected=None):
        marker = home / "invoked"
        marker.unlink(missing_ok=True)
        with parts["Terminal"](root, env, args) as terminal:
            for keys, text in sequence:
                terminal.buf = b""
                if keys:
                    os.write(terminal.fd, keys)
                if text:
                    terminal.wait(
                        lambda _, match=text: match.encode() in terminal.buf, 3
                    )
            if expected:
                terminal.wait(lambda screen: "HOST_OK" in screen)
                invoked = json.loads(marker.read_text())
                if expected == "scratch":
                    scratch = Path(invoked[1])
                    assert scratch.parent == home / ".local/state/yanzi/scratch"
                    assert scratch.is_dir() and not list(scratch.iterdir())
                    assert invoked[0] == "claude" and invoked[2] == []
                else:
                    assert invoked == expected, invoked
                assert state.read_text().strip() == invoked[0]
                assert not (
                    home / "app-server-control/app-server-control.sock"
                ).exists()
            else:
                time.sleep(0.12)
                assert not marker.exists() and not list(root.glob("yanzi-*/mux"))

    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("ALTER TABLE threads ADD COLUMN history_mode TEXT")
        db.execute("UPDATE threads SET history_mode='paginated'")
    with sqlite3.connect(home / "thread_history_1.sqlite") as db:
        db.execute("CREATE TABLE thread_turns(thread_id, rollout_ordinal, status)")
        db.execute(
            "INSERT INTO thread_turns VALUES(?,1,'waitingOnApproval')", (codex_id,)
        )
    with parts["Terminal"](root, env, []) as terminal:
        terminal.wait(lambda _: "等待审批".encode() in terminal.buf)
        with sqlite3.connect(home / "thread_history_1.sqlite") as db:
            db.execute("INSERT INTO thread_turns VALUES(?,2,'completed')", (codex_id,))
        terminal.wait(lambda _: "已完成".encode() in terminal.buf, 5)
        os.write(terminal.fd, b"q")
    print("PASS visible turn refresh without keyboard input")
    with parts["Terminal"](root, env, []) as terminal:
        terminal.wait(lambda _: "CodexRow".encode() in terminal.buf)
        fcntl.ioctl(terminal.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        os.write(terminal.fd, b"s")
        terminal.wait(
            lambda _: b"yanzi Settings" in terminal.buf and b"(1/11)" in terminal.buf
        )
        os.write(terminal.fd, b"\tj")
        terminal.wait(lambda _: b"(2/11)" in terminal.buf)
        terminal.buf = b""
        os.write(terminal.fd, b"/language\r\rs")
        terminal.wait(lambda _: b"Last turn" in terminal.buf)
        os.write(terminal.fd, b"q")
    print("PASS open settings and return to live English picker")
    drive(
        [],
        [(b"", "CodexRow"), (b"\x1b[C", "ClaudeRow"), (b"\x1b[B\r", None)],
        ["claude", str(project), ["--resume", second]],
    )
    drive(["agents"], [(b"", "ClaudeRow"), (b"l", "AgyRow"), (b"q", None)])
    assert state.read_text().strip() == "claude"
    drive(
        [],
        [(b"", "ClaudeRow"), (b"l", "AgyRow"), (b"\r", None)],
        ["agy", str(project), ["--conversation", agy_id]],
    )
    drive(["new"], [], ["agy", str(root), []])
    drive(
        [],
        [(b"", "AgyRow"), (b"\x1b[D", "ClaudeRow"), (b"/Row1\r\r", None)],
        ["claude", str(project), ["--resume", second]],
    )
    drive(
        [],
        [(b"", "ClaudeRow"), (b"n", "Current directory"), (b"\r", None)],
        ["claude", str(root), []],
    )
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"n", "Temporary session"),
            (b"\x1b", "ClaudeRow"),
            (b"q", None),
        ],
    )
    drive(
        [],
        [(b"", "ClaudeRow"), (b"np", "Tab Complete"), ("项\t\r".encode(), None)],
        ["claude", str(project), []],
    )
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"np", "Tab Complete"),
            (b"new project/sub\r", "Create this directory?"),
            (b"y", None),
        ],
        ["claude", str(root / "new project/sub"), []],
    )
    print("PASS current, cancel, Unicode Tab completion and explicit project creation")
    drive([], [(b"", "ClaudeRow"), (b"hh", "Star/unstar"), (b"b", "★"), (b"q", None)])
    bookmarks = home / ".config/yanzi/projects.toml"
    assert str(project) in bookmarks.read_text()
    drive(
        [],
        [(b"", "ClaudeRow"), (b"n", "★"), (b"1", None)],
        ["claude", str(project), []],
    )
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"hh", "Star/unstar"),
            (b"\r", "AgyRow"),
            (b"/Row1\r\r", None),
        ],
        ["claude", str(project), ["--resume", second]],
    )
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"hh", "Star/unstar"),
            (b"a", "Add project folder"),
            (b"new project/sub\r", "sub"),
            (b"q", None),
        ],
    )
    drive(
        [],
        [(b"", "ClaudeRow"), (b"n2", None)],
        ["claude", str(root / "new project/sub"), []],
    )
    drive(
        [],
        [(b"", "ClaudeRow"), (b"hh", "Star/unstar"), (b"n", None)],
        ["agy", str(project), []],
    )
    drive(
        [],
        [
            (b"", "AgyRow"),
            (b"h", "ClaudeRow"),
            (b"n", "Current directory"),
            (b"t", "HOST_OK"),
        ],
        "scratch",
    )
    assert not list((home / ".local/state/yanzi/scratch").iterdir())
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"hh", "Star/unstar"),
            ("/项目".encode(), None),
            (b"\r\r", "AgyRow"),
            (b"\x1b", "Star/unstar"),
            (b"b", None),
            (b"q", None),
        ],
    )
    assert str(project) not in bookmarks.read_text()
    drive(
        [],
        [
            (b"", "ClaudeRow"),
            (b"np", "Tab Complete"),
            (b"do-not-create\r", "Create this directory?"),
            (b"\x1b", "Tab Complete"),
            (b"\x1b", "Current directory"),
            (b"q", None),
        ],
    )
    assert not (root / "do-not-create").exists()
    print(
        "PASS shared bookmarks, numbered new, mixed filtered resume, project agent and scratch"
    )

    print("PASS switch, resume, search, new, last used, exit without selection")
    config = home / ".config/yanzi/settings.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('default_agent="agy"\nlanguage="en"\n')
    drive(
        [],
        [
            (b"", "AgyRow"),
            (b"\x1b[<0;26;2M\x1b[<0;26;2m", "ClaudeRow"),
            (b"\x1b[<0;7;5M\x1b[<0;7;5m", None),
        ],
        ["claude", str(project), ["--resume", first]],
    )
    drive([], [(b"", "AgyRow"), (b"q", None)])
    subprocess.run(
        [LAB / "yanzi", "settings"],
        env=env,
        input=b"/default_agent\r\rs",
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=5,
    )
    assert 'default_agent = "last"' in config.read_text()
    print("PASS native mouse handling, fixed default and settings save")


def codex_resume(root):
    env, sid = parts["fixture"](root)
    env.update(TMPDIR=str(root), TMUX_TMPDIR=str(root))
    config = root / "home/.config/yanzi/settings.toml"
    config.parent.mkdir(parents=True)
    config.write_text("background=false")
    with parts["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
        t.wait(lambda screen: "report.md" in screen)
        time.sleep(0.4)
    with parts["Terminal"](root, env, []) as t:
        t.wait(lambda _: sid[:8].encode() in t.buf)
        os.write(t.fd, b"\r")
        t.wait(lambda screen: "report.md" in screen)
    print("PASS unified picker to native offline Codex resume")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(directory))
    with tempfile.TemporaryDirectory() as directory:
        codex_resume(Path(directory))
