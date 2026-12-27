"""Exercise the remote status line with an offline, temporary Codex home."""

import os
import runpy
import sqlite3
import tempfile
import time
from pathlib import Path


def test():
    harness = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = harness["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, SIDE_REMOTE="1")
        home = root / "home"
        with harness["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"keep draft")
            t.wait(lambda s: "keep draft" in s)
            with sqlite3.connect(home / "state_5.sqlite") as db:
                db.execute(
                    "UPDATE threads SET history_mode='paginated' WHERE id=?", (sid,)
                )
            with sqlite3.connect(home / "thread_history_1.sqlite") as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS thread_turns(thread_id, rollout_ordinal, status, completed_at)"
                )
                db.execute(
                    "INSERT INTO thread_turns (thread_id, rollout_ordinal,status) VALUES (?,1,'inProgress')",
                    (sid,),
                )
            t.wait(lambda _: "进行中".encode() in t.buf)
            # Let the terminal finish its startup capabilities probe.
            time.sleep(2)
            t.read()
            t.buf = b""
            with sqlite3.connect(home / "thread_history_1.sqlite") as db:
                db.execute(
                    "UPDATE thread_turns SET status='completed',completed_at=? WHERE thread_id=?",
                    (int(time.time()), sid),
                )
            t.wait(lambda _: "已完成".encode() in t.buf)
            assert b"\x1b[?1006l" not in t.buf
            assert "keep draft" in t.read()
            t.tm("setenv", "-gh", "YANZI_TURN_TITLE", "unrelated")
            assert "已完成" not in t.tm("display", "-p", "#{E:@host_row}")
            print(
                "PASS remote status transitions, title guard, no mouse reset and draft retained"
            )


if __name__ == "__main__":
    test()
