"""Regression checks for visible selection origins and guarded pager transitions."""

import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.preview.side_view import Viewer, plain
from yanzi_cli.workspace import (
    control,
    history,
    keymap,
    question,
    screen,
    turn_status,
    visual,
)


@pytest.fixture
def view(tmp_path):
    path = tmp_path / "demo.py"
    path.write_text("".join(f"row = '第{i}行'\n" for i in range(1, 181)))
    v = Viewer(path, tmp_path)
    v.width, v.height = 52, 30
    v.goto_line(142)
    v.lines()
    v._apply_pending_line()
    v.tabs = SimpleNamespace(channel=SimpleNamespace(keys=keymap.DEFAULTS))
    return v


def test_jump_search_click_and_fallback(view):
    v = view
    assert v.top == 131
    visual.start_selection(v, True)
    assert v.visual.text() == "row = '第142行'"
    v.visual.move(b"j", v.height)
    assert "demo.py:142–143" in question.prompt(v, True)
    v.visual = None
    v.search = "第145"
    v.find(1, reset=True)
    visual.start_selection(v, False)
    assert v.visual.row == 144 and v.visual.text() == "第"
    v.visual = None
    v.mouse = lambda *_: None
    for up in (False, True):
        visual.text_mouse(v.tabs.channel, v, 0, 2 + v.gutter + 3, 8, up)
    visual.start_selection(v, False)
    assert v.visual.anchor == (v.top + 4, 3)
    v.top = 0
    visual.start_selection(v, True)
    assert v.visual.row == 10


def test_active_end_changes_without_changing_text():
    mark = visual.Selection(["中e\u0301", "x"], 0, True)
    mark.move(b"l", 3)
    assert "221me\u0301" in mark.paint(0)
    mark.move(b"j", 3)
    assert "221m" not in mark.paint(0) and "221mx" in mark.paint(1)
    mark.move(b"o", 3)
    assert "221m中" in mark.paint(0) and "221m" not in mark.paint(1)
    assert mark.text() == "中e\u0301\nx" and plain(mark.paint(0)) == "中e\u0301"


@pytest.mark.parametrize("host", ["agy", "claude"])
def test_other_host_copy_restore_and_failure(host, view, monkeypatch):
    monkeypatch.setenv("YANZI_LANG", "en")
    monkeypatch.setattr(
        control, "fmt", lambda expr: "1" if expr == "#{@preview}" else "11" + host
    )
    monkeypatch.setattr(control, "focus", lambda _: pytest.fail("stole focus"))
    notices = []
    monkeypatch.setattr(control, "toast", notices.append)
    monkeypatch.setattr(visual, "copy", lambda _: "复制失败")
    visual.start_selection(view, True)
    view.visual.dragged = True
    question.ask(view)
    assert view.visual and "failed" in notices[-1]
    monkeypatch.setattr(visual, "copy", lambda _: "已复制到剪贴板")
    question.ask(view)
    assert not view.visual and "i → paste" in notices[-1]
    visual.text_command(view, "selection.restore")
    assert view.visual.text() == "row = '第142行'" and not view.visual.dragged


def test_approval_cannot_receive_question(monkeypatch):
    monkeypatch.setattr(control, "fmt", lambda _: "1|codex|1|0|1|0|1|1|title")
    monkeypatch.setattr(control, "focus", lambda _: pytest.fail("changed mode"))
    monkeypatch.setattr(
        control, "tm", lambda *args: "Approve this change?\n› Yes\n  No"
    )
    assert history.edit_prompt("test", "title") == "unavailable"


def test_late_first_turn_and_hidden_window(tmp_path):
    sid = str(uuid4())
    title = sid[:29] + "..."
    w = SimpleNamespace(
        active=False,
        preview=True,
        live_thread=True,
        sid=sid,
        follow=turn_status.baseline(tmp_path, title),
        state="completed",
        turn=("completed", 1, sid + ":0"),
    )
    assert not turn_status.changed_turn(w)
    w.active = True
    assert turn_status.changed_turn(w) == sid + ":0:completed"
    w.follow = sid + ":0:completed"
    assert not turn_status.changed_turn(w)
    w.follow = str(uuid4()) + ":0:inProgress"
    assert not turn_status.changed_turn(w)
    w.follow = ""
    assert not turn_status.changed_turn(w)


@pytest.mark.parametrize("reopen", [True, False])
def test_slow_exit_and_stale_banner(monkeypatch, reopen):
    clock = [0.0]
    monkeypatch.setattr(
        screen,
        "time",
        SimpleNamespace(
            monotonic=lambda: clock[0],
            sleep=lambda t: clock.__setitem__(0, clock[0] + t),
        ),
    )
    keys = []

    def tm(*args):
        if args[0] == "display":
            return "10:0" if clock[0] < 0.45 else "11:2"
        if args[0] == "capturep":
            if clock[0] < 0.48:
                return "repainting"
            banner = "New activity · ↓ Back to bottom · esc" if len(keys) < 2 else ""
            return banner + "\n────────\n› KEEP_DRAFT\n────────"
        assert args[0] == "if-shell" and clock[0] >= 0.45
        keys.append(args[-1].split()[3])
        return "ok"

    assert screen.resume_bottom(tm, "%2", "guard", reopen=reopen)
    assert keys == ["C-End", "C-End"] + (["F12"] if reopen else [])


def test_approval_and_cancelled_refresh_never_get_keys():
    def tm(*args):
        if args[0] == "display":
            return "11:1"
        assert args[0] == "capturep"
        return "Approve?\n› Yes\n  No"

    assert not screen.resume_bottom(tm, "%1", "guard", reopen=True)
    assert not screen.resume_bottom(lambda *args: "00:0", "%1", "guard", reopen=True)


def test_side_anchor_cancel_and_restore(view):
    view.tabs.current = view
    view.tabs.browser = SimpleNamespace(active=False)
    ch = view.tabs.channel
    ch.activate = lambda: None
    ch.prefix = ""
    ch.prefs = {}
    for key in (b"V", b"v"):
        view.reading_point = (141, 0)
        for press in (key, b"j", b"j", b" ", b"j"):
            visual.handle(view.tabs, press)
        assert view.visual.anchor == (143, 0) and view.visual.row == 144
        visual.handle(view.tabs, key)
        assert view.visual is None
        visual.text_command(view, "selection.restore")
        assert view.visual.anchor == (143, 0) and view.visual.row == 144
        visual.handle(view.tabs, b"\x1b")


def test_table_starts_at_record_not_rule(tmp_path):
    path = tmp_path / "table.csv"
    path.write_text("site,price\nSouth,3.5\nNorth,4.2\n")
    v = Viewer(path, tmp_path)
    v.width, v.height = 52, 30
    v.lines()
    visual.start_selection(v, True)
    assert "South" in v.visual.text()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("\x1b[2mAsk about\n  the project\x1b[0m", "empty"),
        ("\x1b[2mAsk about\n  \x1b[22mmy draft", "draft"),
        ("\x1b[38;2;2;17;20mMy draft", "draft"),
        ("  \n    \n  ", "empty"),
        ("  \n  content", "draft"),
    ],
)
def test_wrapped_composer(text, expected, monkeypatch):
    def fmt(expr):
        return "2:1" if "cursor_x" in expr else "1|codex|1|0|1|0|1||same"

    monkeypatch.setattr(control, "fmt", fmt)
    monkeypatch.setattr(control, "tm", lambda *_: f"──────────\n› {text}\n──────────")
    assert history.composer_state("same", preview=False) == expected


def test_output_rejects_unverified_buffer(monkeypatch):
    from yanzi_cli.workspace import navigation

    monkeypatch.setattr(navigation, "remember_selection", lambda: "expected excerpt")
    buffers = iter([{"buffer2"}, {"buffer2", "buffer3"}])
    monkeypatch.setattr(question, "buffer_names", lambda: next(buffers))
    monkeypatch.setattr(
        control,
        "fmt",
        lambda expr: (
            "0"
            if expr == "#{pane_in_mode}"
            else "111|title"
            if "pane_title" in expr
            else "111011codex"
        ),
    )
    monkeypatch.setattr(
        control, "tm", lambda cmd, *_: "ok" if cmd == "if-shell" else "unrelated"
    )
    assert not question.output_selection("title")


def test_picker_hangup_is_not_an_idle_timeout(monkeypatch):
    import curses
    import os
    import pty
    import select

    from yanzi_cli.workspace import sessions

    def timeout():
        raise curses.error()

    screen = SimpleNamespace(get_wch=timeout)
    master, slave = pty.openpty()
    poll = select.poll()
    poll.register(slave, 0)
    monkeypatch.setattr(
        sessions,
        "select",
        SimpleNamespace(
            poll=lambda: SimpleNamespace(register=lambda *_: None, poll=poll.poll)
        ),
    )
    try:
        assert sessions.read_key(screen) is None
        os.close(master)
        master = None
        assert sessions.read_key(screen) == "\x04"
    finally:
        os.close(slave)
        if master is not None:
            os.close(master)
