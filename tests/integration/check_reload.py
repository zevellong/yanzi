"""Real PTYs with a disposable checkout, history and instrumented foreground CLIs."""

import json
import os
import runpy
import shutil
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
Terminal = fixture["Terminal"]
F6 = b"\x1b[17~"


def setup(root):
    env, sid = fixture["fixture"](root)
    env.update(
        PATH=str(root) + ":/usr/bin:/bin",
        TMPDIR=str(root),
        TMUX_TMPDIR=str(root),
        LC_MESSAGES="C",
    )
    lab = root / "development" / "yanzi_cli" / "workspace"
    shutil.copytree(
        fixture["LAB"].parent, lab.parent, ignore=shutil.ignore_patterns("__pycache__")
    )
    prefs = root / "home/.config/yanzi/settings.toml"
    prefs.parent.mkdir(parents=True)
    prefs.write_text('background=false\nlanguage="en"\n')
    project = root / "Test project"
    project.mkdir()
    claude = root / "home/.claude/projects/demo"
    claude.mkdir(parents=True)
    ids = [str(uuid4()) for _ in range(2)]
    for i, name in enumerate(ids):
        p = claude / (name + ".jsonl")
        p.write_text(
            json.dumps(
                {
                    "type": "user",
                    "cwd": str(project),
                    "message": {"content": f"Session {i}"},
                }
            )
        )
        os.utime(p, (200 - i, 200 - i))
    with Terminal(root, env, ["--no-daemon", "resume", sid]) as first:
        first.wait(lambda s: "ReportLabel" in s)
    for host in ("agy", "claude"):
        tool = root / host
        tool.write_text("""#!/usr/bin/python3 -I
import os,sys
from pathlib import Path
args=sys.argv[1:]
if (Path.home()/"fail").exists():
    print("agent startup error",flush=True)
    sys.exit(2)
print("READY",Path(sys.argv[0]).name, " ".join(args)[-84:],flush=True)
input()
""")
        tool.chmod(0o700)
    return env, lab, ids, sid


def exercise(root):
    env, lab, ids, sid = setup(root)

    def launch(args):
        with patch.dict(Terminal.__init__.__globals__, LAB=lab):
            return Terminal(root, env, args)

    t = launch(["--claude", "--resume", ids[0]])

    def key(k, wait=b""):
        t.buf = b""
        os.write(t.fd, k)
        time.sleep(0.15)
        t.read()
        if wait:
            t.wait(lambda _: wait in t.buf, 4)

    def fmt(expr):
        return t.tm("display", "-p", expr).strip()

    def tabs():
        return t.tm("list-windows", "-F", "#{@host}:#{@resume}").splitlines()

    def menu():
        if not fmt("#{@preview}"):
            key(F6)
        key(b"A", b"s Switch session")

    def disconnect():
        os.close(t.fd)
        os.waitpid(t.pid, 0)

    def reload():
        before = t.sock.parent
        menu()
        key(b"R", b"R Reload")
        assert b"Draft unknown" in t.buf
        key(b"R")
        t.wait(lambda _: not before.exists(), 8)
        t.sock = None
        t.wait(lambda _: fmt("#{session_attached}") == "1", 5)
        assert t.sock.parent != before

    try:
        t.wait(lambda s: "READY" in s)
        original = t.sock.parent
        assert fmt("#{YANZI}") == str(original / "code/yanzi_cli/workspace")
        # Simulate editing files in place while the running instance is in use.
        src = lab / "manager.py"
        original_text = src.read_text()
        src.write_text("raise RuntimeError('an unfinished edit')\n")
        key(b"MY_DRAFT")
        menu()
        key(b"s", b"Session 0")
        key(b"\x1b", b"PREVIEW")
        t.wait(lambda s: "MY_DRAFT" in s)
        assert tabs() == ["claude:" + ids[0]]
        menu()
        key(b"s", b"Session 1")
        key(b"j\r", b"y Replace")
        key(b"\x1b", b"PREVIEW")
        assert "MY_DRAFT" in t.read()
        print(
            "PASS isolated checkout, picker cancel, replacement cancel and original draft"
        )
        # The newly staged manager fails to import. The original private
        # server, pane process, draft and disconnect policy must all survive.
        pid = fmt("#{pane_pid}")
        menu()
        key(b"R", b"R Reload")
        key(b"R", b"Original workspace kept")
        assert fmt("#{pane_pid}") == pid and "MY_DRAFT" in t.read()
        assert not (original / "persistent").exists()
        assert not (original / "reload.json").exists()
        assert len(list(root.glob("yanzi-*/mux"))) == 1
        print("PASS failed reload reattached the original process without a draft loss")
        fail = root / "home/fail"
        fail.touch()
        menu()
        key(b"s", b"Session 1")
        key(b"j\r", b"y Replace")
        key(b"y", b"Launch failed")
        assert tabs() == ["claude:" + ids[0]] and "MY_DRAFT" in t.read()
        fail.unlink()
        menu()
        key(b"s", b"Session 1")
        key(b"j\r", b"y Replace")
        key(b"y")
        t.wait(lambda _: tabs() == ["claude:" + ids[1]])
        assert (
            not (original / "persistent").exists()
            and t.tm("show", "-gv", "destroy-unattached").strip() == "on"
        )
        assert fmt("#{pane_current_path}") == str(root / "Test project")
        print(
            "PASS failed candidate kept original, replacement remained a single nonpersistent window"
        )
        src.write_text(original_text.replace('"Agent windows"', '"Agent windows NEW"'))
        menu()
        assert b"Agent windows NEW" not in t.buf
        key(b"R", b"R Reload")
        key(b"\x1b", b"s Switch session")
        key(b"\x1b", b"PREVIEW")
        assert t.sock.parent == original
        reload()
        assert (
            tabs() == ["claude:" + ids[1]]
            and not (t.sock.parent / "persistent").exists()
        )
        menu()
        assert b"Agent windows NEW" in t.buf
        print(
            "PASS explicit full reload picked up revised sources and retained session ID"
        )
        key(b"s", b"Session 1")
        key(b"h", b"Link test")
        key(b"\r", b"y Replace")
        key(b"n")
        t.wait(lambda _: len(tabs()) == 2 and fmt("#{@host}") == "codex")
        t.wait(lambda _: "ReportLabel" in t.tm("capturep", "-p"))
        menu()
        key(b"s", b"Link test")
        key(b"l", b"Session 1")
        key(b"j\r")
        t.wait(lambda _: fmt("#{@host}") == "claude")
        assert len(tabs()) == 2
        print(
            "PASS keep both, then switch to already-open session without closing either"
        )
        menu()
        key(b"d")
        disconnect()
        t = launch([])
        t.wait(lambda _: b"Reattach" in t.buf)
        key(b"\r")
        t.wait(lambda _: fmt("#{session_attached}") == "1")
        reload()
        assert tabs() == ["claude:" + ids[1], "codex:" + sid]
        assert fmt("#{@host}") == "claude" and (t.sock.parent / "persistent").exists()
        assert t.tm("display", "-pt", "%1", "#{@standalone}").strip() == "1"
        print(
            "PASS reattached reload kept mixed hosts, active window, order and persistence"
        )
        t.wait(lambda _: "ReportLabel" in t.tm("capturep", "-pt", "%1"))
        assert "Close it there" not in t.tm("capturep", "-pt", "%1")
        key(F6)
        key(b">")
        t.wait(lambda _: fmt("#{@host}") == "codex" and fmt("#{@preview}") == "1")
        key(b"i")
        t.wait(lambda _: not fmt("#{@preview}"))
        key(b"KEEP_THIS_DRAFT")
        t.wait(lambda _: "KEEP_THIS_DRAFT" in t.tm("capturep", "-p"))
        menu()
        key(b"R", b"R Reload")
        assert b"Draft present" in t.buf or b"Draft unknown" in t.buf
        key(b"\x1b", b"s Switch session")
        key(b"\x1b", b"PREVIEW")
        key(b"i")
        t.wait(lambda _: "KEEP_THIS_DRAFT" in t.tm("capturep", "-p"))
        print("PASS real Codex draft after cancelled reload")
        menu()
        key(b"s", b"Link test")
        key(b"h", b"Star/unstar")
        key(b"/Test project\r\r", b"Esc Projects")
        key(b"\r", b"y Replace")
        key(b"y")
        t.wait(lambda _: tabs() == ["claude:" + ids[1], "claude:" + ids[0]])
        assert fmt("#{@host}") == "claude" and (t.sock.parent / "persistent").exists()
        menu()
        key(b"s", b"Esc Projects")
        assert b"Session 0" in t.buf and b"Session 1" in t.buf
        key(b"q", b"PREVIEW")
        print("PASS mixed window replacement and restored project filter")
        menu()
        key(b"Q", b"Confirm")
        key(b"y")
        t.wait(lambda _: not t.sock.parent.exists())
        disconnect()
        t = launch([])
        t.wait(lambda _: b"Session 1" in t.buf)
        key(b"l", b"No matching sessions")
        key(b"nt")
        t.wait(lambda s: "READY agy" in s)
        scratch = Path(fmt("#{pane_current_path}"))
        assert scratch.parent.name == "scratch"
        reload()
        assert fmt("#{pane_current_path}") == str(scratch)
        assert tabs() == ["agy:"] and scratch.is_dir()
        assert not (t.sock.parent / "persistent").exists()
        key(F6)
        key(b"Q")
        t.wait(lambda _: not t.sock.parent.exists())
        assert not scratch.exists()
        print("PASS no-ID scratch reloaded in place, single Q cleaned up")
    finally:
        for sock in root.glob("yanzi-*/mux"):
            t.sock = sock
            print("cleanup", tabs(), t.buf[-560:])
            t.tm("kill-server")
        disconnect()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
