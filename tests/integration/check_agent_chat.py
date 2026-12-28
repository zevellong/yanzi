"""Local-only, real Codex TUI with loopback Responses and a synthetic child."""

import json
import os
import runpy
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path

lab = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
keys = runpy.run_path(str(Path(__file__).with_name("check_keys.py")))
parts = keys["parts"]


def test():
    reply, received, allow, done = parts["responder"]()
    allow.set()
    with (
        tempfile.TemporaryDirectory() as d,
        HTTPServer(("127.0.0.1", 0), reply) as http,
    ):
        root = Path(d)
        home = root / "home"
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        cfg = home / ".config/yanzi/keymap.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('[preview]\nA="host.subagents"\n')
        child = keys["child_fixture"](home, sid)
        config = home / "config.toml"
        config.write_text(
            config.read_text().replace("127.0.0.1:1/", f"127.0.0.1:{http.server_port}/")
        )
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            with parts["Terminal"](root, env, ["resume", sid]) as t:

                def panel(pane):
                    return t.tm("capture-pane", "-p", "-t", pane)

                def right():
                    return panel("%2")

                def active():
                    return t.tm("display", "-p", "#{pane_id}").strip()

                t.wait(lambda s: "ReportLabel" in s)
                os.write(t.fd, b"MAIN_DRAFT")
                t.wait(lambda s: "MAIN_DRAFT" in s)
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda _: t.tm("display","-p","#{@preview}").strip()=="1")
                os.write(t.fd,b"A")
                t.wait(lambda _: "已选 1 / 1" in panel("%1"))
                table = panel("%1")
                assert "❯ child" in table and "Enter" in table
                colored = t.tm("capture-pane", "-ep", "-t", "%1").splitlines()[5]
                assert "48;" in colored and "❯" in colored, repr(colored)
                os.write(t.fd, b"\r")
                t.wait(lambda _: "CHILD_TEST" in right() and active() == "%2")
                agent_pid = t.tm("display", "-p", "-t", "%2", "#{pane_pid}").strip()
                os.write(t.fd, b"CHILD_DRAFT;i")
                t.wait(lambda _: "CHILD_DRAFT;i" in right())
                t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" focus.output')
                t.wait(lambda s: active() == "%0" and "MAIN_DRAFT" in s)
                t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" focus.switch')
                t.wait(lambda _: active() == "%2")
                t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" host.subagents')
                t.wait(lambda _: active() == "%1")
                os.write(t.fd, b"\r")
                t.wait(lambda _: active() == "%2" and "CHILD_DRAFT;i" in right())
                assert len(t.tm("list-panes").splitlines()) == 2
                assert (
                    agent_pid
                    == t.tm("display", "-p", "-t", "%2", "#{pane_pid}").strip()
                )
                os.write(t.fd, b"\x15")
                t.wait(lambda _: "CHILD_DRAFT" not in right())
                os.write(t.fd, b"PING_YANZI")
                t.wait(lambda _: "PING_YANZI" in right())
                time.sleep(0.25)
                os.write(t.fd, b"\r")
                t.wait(
                    lambda _: (
                        received.is_set()
                        and done.is_set()
                        and "AFTER_CLOSE_OK" in right()
                    )
                )
                assert "MAIN_DRAFT" in panel("%0") and "AFTER_CLOSE_OK" not in panel(
                    "%0"
                )
                history = next(home.rglob(f"*{child}.jsonl"))
                t.wait(lambda _: "AFTER_CLOSE_OK" in history.read_text())
                assert (
                    "PING_YANZI" not in next(home.rglob(f"*{sid}.jsonl")).read_text()
                )
                print(
                    "PASS 1/1 colored picker, original child ID, both drafts, native send and reply isolated to child"
                )
                os.write(t.fd, b"/exit")
                t.wait(lambda _: "/exit" in right())
                os.write(t.fd, b"\r")
                t.wait(lambda _: active() == "%1" and "❯ child" in panel("%1"))
                assert not Path("/proc", agent_pid).exists()
                assert len(t.tm("list-panes", "-a").splitlines()) == 2
                print("PASS native client exit restores picker")
        finally:
            http.shutdown()
            worker.join()
            daemon = parts["daemon"]
            status = json.loads(daemon(env, "version"))
            if status.get("status") == "running" and Path(
                status["managedCodexPath"]
            ).is_relative_to(home):
                daemon(env, "stop")


if __name__ == "__main__":
    test()
