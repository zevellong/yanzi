"""Offline test for native reading, with a recording desktop opener."""

import json
import os
import runpy
import sqlite3
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
u = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
answer = runpy.run_path(str(LAB / "answer.py"))


def desktop(root, env):
    fake = root / "xdg-open"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$HOME/opened"\n')
    fake.chmod(0o700)
    apps = root / "home/.local/share/applications"
    apps.mkdir(parents=True)
    (apps / "yanzi-test.desktop").write_text(
        f"[Desktop Entry]\nName=Fixture\nType=Application\nExec={fake} %f\nMimeType=text/markdown;\n"
    )
    (root / "home/.config").mkdir(exist_ok=True)
    (root / "home/.config/mimeapps.list").write_text(
        "[Default Applications]\ntext/markdown=yanzi-test.desktop;\n"
    )
    env["XDG_DATA_DIRS"] = str(root / "home/.local/share")

    env.update(
        PATH=str(root) + ":" + env["PATH"],
        DISPLAY=":987",
        TMUX_TMPDIR=str(root),
        TMPDIR=str(root),
    )
    return root / "home/opened"


def check_open(t, log, sid, number=1):
    before = t.read()
    os.write(t.fd, b"o")
    try:
        t.wait(
            lambda _: log.is_file() and len(log.read_text().splitlines()) >= number, 3
        )
    except TimeoutError:
        print(t.tm("show-messages")[:850], t.tm("show-environment", "-g", "PATH"))
        raise
    path = Path(log.read_text().splitlines()[-1])
    assert (
        path.parent == Path("/tmp") / f"yanzi-{os.getuid()}" / sid
        and path.suffix == ".md"
    )
    assert path.stat().st_mode & 0o777 == 0o600
    assert t.read() == before
    assert t.tm("display", "-p", "#{pane_id}").strip() == "%0"
    return path


def test():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = u["fixture"](root)
        log = desktop(root, env)
        home = root / "home"
        with u["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"foo")
            t.wait(lambda s: "foo" in s)
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda s: "v mark" in s)
            os.write(t.fd, b"v")
            t.wait(lambda s: "o swap" in s)
            os.write(t.fd, b"jo")
            time.sleep(0.25)
            assert "o swap" in t.read() and not log.exists()
            os.write(t.fd, b"\x1b")
            t.wait(lambda s: "v mark" in s)
            os.write(t.fd, b"/oO")
            t.wait(lambda s: "Find: oO" in s)
            os.write(t.fd, b"\x1b")
            t.wait(lambda s: "v mark" in s)
            path = check_open(t, log, sid)
            text = path.read_text()
            assert (
                "ReportLabel" in text
                and "中文标签" in text
                and "![PNGLabel]" in text
                and "![PDFLabel]" not in text
            )
            assert "foo" not in text and "Link test" not in text
            assert check_open(t, log, sid, 2) == path
            path.write_text("local changes")
            another = check_open(t, log, sid, 3)
            assert another != path and another.read_text() == text
            os.write(t.fd, b"i")
            t.wait(lambda s: "foo" in s and "v mark" not in s)
            print(
                "PASS input, selection, find, latest answer, repeat, edits, unchanged terminal"
            )
        assert another.exists()
        assert path.read_text() == "local changes"
        assert not (home / ".cache/yanzi").exists()
        for f in (path, another):
            f.unlink()
        path.parent.rmdir()
        env["SSH_TTY"] = "/dev/pts/example"
        with u["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda s: "v mark" in s)
            os.write(t.fd, b"O")
            t.wait(lambda _: "SSH 无法调用客户端" in t.tm("show-messages"), 3)
            assert len(log.read_text().splitlines()) == 3
        assert not path.parent.exists()
        del env["SSH_TTY"]
        (root / "xdg-open").unlink()
        (root / "codex").symlink_to("/usr/bin/codex")
        (root / "tmux").symlink_to("/usr/bin/tmux")
        env["PATH"] = str(root)
        with u["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda s: "v mark" in s)
            os.write(t.fd, b"o")
            t.wait(lambda _: "无法调用默认程序" in t.tm("show-messages"), 3)
            assert not path.parent.exists()
            assert len(log.read_text().splitlines()) == 3
        print("PASS /tmp only, SSH and missing viewer refuse before export")
        data = "`[no](plot.pdf)`\n```md\n![no](plot.png)\n```\n"
        src = (
            data
            + "[a](plot.png)\n![b](plot.pdf)\n[doc](<中文 说明.md>)\n[web](https://example.org/)"
        )
        out = answer["markdown"](src, root)
        assert (
            out.startswith(data)
            and "![a](" in out
            and "![b]" not in out
            and (root / "中文 说明.md").as_uri() in out
            and out.endswith("[web](https://example.org/)")
        )
        print("PASS relative Markdown, examples, images, PDF and HTML links")
        with sqlite3.connect(home / "thread_history_1.sqlite") as db:
            db.executescript("""
        CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,final_agent_item_id);
        CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,item_json);
        """)
            for idx, (thread, status, phase, body) in enumerate(
                [
                    (sid, "completed", "final_answer", "older"),
                    (sid, "completed", "final_answer", "right answer"),
                    (sid, "interrupted", "final_answer", "aborted"),
                    (sid, "inProgress", "final_answer", "partial"),
                    (sid, "completed", "commentary", "progress"),
                    ("other", "completed", "final_answer", "wrong thread"),
                ]
            ):
                db.execute(
                    "insert into thread_turns values(?,?,?,?,?)",
                    (thread, idx, idx, status, idx),
                )
                db.execute(
                    "insert into thread_items values(?,?,?,?,?)",
                    (
                        thread,
                        idx,
                        idx,
                        "agentMessage",
                        json.dumps({"phase": phase, "text": body}),
                    ),
                )
        assert answer["recent_answer"](home, sid, "paginated", None) == "right answer"
        print("PASS paginated history, concurrent sessions and incomplete turns")


if __name__ == "__main__":
    test()
