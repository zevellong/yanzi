"""Show the last recorded turn state on SSH, without reading the terminal."""

import runpy
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime
from pathlib import Path

answer = runpy.run_path(str(Path(__file__).with_name("answer.py")))


def latest(home, title, en):
    sid, _, mode, _ = answer["session"](home, title)
    if mode != "paginated":
        return ""
    with closing(answer["readonly"](home / "thread_history_1.sqlite")) as db:
        row = db.execute(
            """SELECT status, completed_at FROM thread_turns
               WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1""",
            (sid,),
        ).fetchone()
    if not row:
        return ""
    state, stamp = row
    label = {
        "inProgress": "Working" if en else "进行中",
        "completed": "Done" if en else "已完成",
        "failed": "Failed" if en else "失败",
        "interrupted": "Interrupted" if en else "已中断",
    }.get(state, "")
    if label and stamp and state != "inProgress":
        label += datetime.fromtimestamp(stamp).strftime(" %H:%M")
    return label


def wait_for_client(child, sock, home):
    """Reuse the waiting parent. Only refresh the status line on transitions."""

    def tm(*args):
        return subprocess.run(
            ["tmux", "-S", sock, *args],
            check=True,
            text=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1,
        ).stdout.strip()

    previous = ("", "")
    signature = None
    remaining = 0
    files = [home / ("thread_history_1.sqlite" + ext) for ext in ("", "-wal")]
    while True:
        try:
            return child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        try:
            # Recheck periodically even when /resume didn't write to history.
            current = tuple(p.stat().st_mtime_ns for p in files if p.exists())
            if current == signature and remaining:
                remaining -= 1
                continue
            signature, remaining = current, 5
            info = tm("display", "-p", "-t", "%0", "#{YANZI_LANG}|#{pane_title}")
            lang, _, title = info.partition("|")
            try:
                label = latest(home, title, lang == "en") if current else ""
            except (
                answer["Unavailable"],
                sqlite3.Error,
                ValueError,
                TypeError,
                OverflowError,
            ):
                label = ""
                remaining = 0
            result = (title, label) if label else ("", "")
            if result != previous:
                tm(
                    "setenv",
                    "-gh",
                    "YANZI_TURN_TITLE",
                    result[0],
                    ";",
                    "setenv",
                    "-gh",
                    "YANZI_TURN",
                    result[1],
                )
                previous = result
        except (OSError, ValueError, subprocess.SubprocessError):
            remaining = 0
