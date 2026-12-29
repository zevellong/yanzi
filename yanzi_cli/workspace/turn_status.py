"""Renew a followed Codex transcript on verified local turn changes."""

import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.workspace import answer, screen

STATES = {
    "inProgress",
    "completed",
    "failed",
    "interrupted",
    "waitingOnApproval",
    "waitingOnUserInput",
}
TITLE = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{5,12}(?:\.\.\.|…)?")
TOKEN = re.compile(r"([a-f0-9-]{29,36}):(-?\d+):([a-zA-Z]+)")


def baseline(home, title):
    """Remember the bottom even when the next turn hasn't been written yet."""
    if not title or not TITLE.fullmatch(title):
        return ""
    try:
        sid, _, mode, _ = answer.session(home, title)
        if mode != "paginated":
            return ""
        with closing(answer.readonly(home / "thread_history_1.sqlite")) as db:
            row = db.execute(
                "SELECT status, rollout_ordinal FROM thread_turns "
                "WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1",
                (sid,),
            ).fetchone()
        if row:
            state, number = row
            return f"{sid}:{int(number)}:{state}" if state in STATES else ""
        return f"{sid}:-1:none"
    except (OSError, answer.Unavailable, sqlite3.Error, TypeError, ValueError):
        # On a first turn the thread itself can still be pending. Only the
        # poller's unique database match can promote this prefix to a full ID.
        return title.rstrip(".…") + ":-1:none"


def changed_turn(w):
    """Return a new checkpoint only for a verified, still-followed window."""
    if not (w.active and w.preview and w.live_thread and w.turn and w.state in STATES):
        return ""
    old = TOKEN.fullmatch(w.follow)
    if not old or not w.sid.startswith(old[1]):
        return ""
    sid, _, number = w.turn[2].partition(":")
    if sid != w.sid or not number.isdecimal() or int(number) < int(old[2]):
        return ""
    if int(number) == int(old[2]) and w.state == old[3]:
        return ""
    return f"{sid}:{number}:{w.state}"


def refresh(tm, title, token, main, next_token):
    """Acknowledge a change only after the renewed transcript is visible."""
    if not TITLE.fullmatch(title) or not re.fullmatch(r"%\d+", main):
        return False
    if token != "manual" and not TOKEN.fullmatch(token):
        return False
    if next_token and not TOKEN.fullmatch(next_token):
        return False
    guard = (
        "#{==:#{window_active}#{@preview}#{@reading}#{pane_in_mode}#{E:@selecting}"
        "#{E:@finding}#{E:@native_side}#{YANZI_NATIVE_PRESS}|#{@FOLLOW}|#{pane_title},1110000|"
        + token
        + "|"
        + title
        + "}"
    )
    pager = "#{&&:" + guard + ",#{E:@transcript}}"
    # If q completed after a previous timeout, resume at the composer.
    tm("if-shell", "-t", main, "-F", pager, f"send-keys -t {main} q")
    if not screen.resume_bottom(tm, main, guard, reopen=True):
        return False
    deadline = time.monotonic() + 0.8
    while True:
        if (
            tm(
                "if-shell",
                "-t",
                main,
                "-F",
                pager,
                f"set -w -t {main} @FOLLOW '{next_token}' ; display -p ok",
            )
            == "ok"
        ):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.025)


def status_label(state, stamp, en):
    label = {
        "inProgress": "Working" if en else "进行中",
        "completed": "Done" if en else "已完成",
        "waitingOnApproval": "Approval" if en else "等待审批",
        "waitingOnUserInput": "Input" if en else "等待输入",
        "failed": "Failed" if en else "失败",
        "interrupted": "Interrupted" if en else "已中断",
    }.get(state, "")
    if label and stamp and state in {"completed", "interrupted", "failed"}:
        label += datetime.fromtimestamp(stamp).strftime(" %H:%M")
    return label


def populate(rows, home):
    """Resolve terminal IDs in one snapshot. Never infer a thread from its cwd."""
    from yanzi_cli.agents import indexes

    local = [w for w in rows if w.local and w.host == "codex"]
    if not local:
        return
    for w in local:
        w.state, w.turn, w.label = "", (), ""
        w.live_thread = False
    paginated = []
    with suppress_errors():
        with closing(indexes.readonly(home / "state_5.sqlite")) as db:
            db.execute("BEGIN")
            for w in local:
                if not TITLE.fullmatch(w.title):
                    continue
                prefix = w.title.rstrip(".…")
                w.sid = ""
                found = db.execute(
                    "SELECT id,history_mode FROM threads WHERE id GLOB ? LIMIT 2",
                    (prefix + "*",),
                ).fetchall()
                if len(found) != 1 or not indexes.ID.fullmatch(found[0][0]):
                    continue
                w.sid, mode = found[0]
                w.live_thread = True
                if mode == "paginated":
                    paginated.append(w)
                with suppress_errors():
                    w.label = indexes.clean(
                        db.execute(
                            "SELECT substr(title,1,240) FROM threads WHERE id=?",
                            (w.sid,),
                        ).fetchone()[0]
                    )
        with closing(indexes.readonly(home / "thread_history_1.sqlite")) as db:
            db.execute("BEGIN")
            for w in paginated:
                result = db.execute(
                    "SELECT status,completed_at,rollout_ordinal FROM thread_turns "
                    "WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1",
                    (w.sid,),
                ).fetchone()
                if result:
                    w.turn = (result[0], result[1], f"{w.sid}:{int(result[2])}")
                    w.state = result[0]


def suppress_errors():
    from contextlib import suppress

    return suppress(
        OSError,
        ValueError,
        sqlite3.Error,
        TypeError,
        OverflowError,
        subprocess.SubprocessError,
    )


def wait_for_client(child, root, home):
    """One attached parent polls all windows. Detached workspaces need no poller."""
    from yanzi_cli.workspace import hub

    def tm(*args):
        return hub.tm(root, *args)

    previous = None
    badges = None
    identities = {}
    while True:
        try:
            return child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        with suppress_errors():
            rows = hub.windows(root)
            populate(rows, home)
            for item in rows:
                if item.local and item.sid and identities.get(item.main) != item.sid:
                    hub.send(root, item.main, b"thread")
                    identities[item.main] = item.sid
            counters = [(w.wid, w.state in hub.WAITING) for w in rows]
            if badges != counters and (len(rows) > 1 or badges):
                hub.badges(root, rows)
            badges = counters
            w = next((w for w in rows if w.active), None)
            if not w:
                continue
            if target := changed_turn(w):
                refresh(tm, w.title, w.follow, w.main, target)
            lang, _, visible = (
                tm("display", "-p", "#{YANZI_LANG}|#{YANZI_TURN}").partition("|")
                if w.turn
                else ("", "", "")
            )
            label = status_label(*w.turn[:2], lang == "en") if w.turn else ""
            current = (w.main, w.title if label else "", label)
            if current != previous or visible != label:
                tm(
                    "if-shell",
                    "-t",
                    w.main,
                    "-F",
                    "#{window_active}",
                    f"setenv -gh YANZI_TURN_TITLE '{current[1]}' ; setenv -gh YANZI_TURN '{label}'",
                )
                previous = current
