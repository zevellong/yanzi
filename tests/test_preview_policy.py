"""Settings, transport budgets, selection mapping and local turn evidence."""

import io
import json
import sqlite3
import tomllib
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PIL import Image

from yanzi_cli.preview import graphics, kitty, quality, side_view
from yanzi_cli.workspace import editor, keymap, question, review, settings, visual


def test_preview_preferences_round_trip():
    prefs = deepcopy(settings.DEFAULTS)
    prefs["preview"] = {"ssh_quality": "fast", "diagnostics": True}
    settings.validate(prefs)
    panel = editor.Editor(prefs, deepcopy(keymap.DEFAULTS), keymap, False)
    panel.edit("preview.progressive", b"l")
    panel.edit("preview.quality", b"l")
    panel.edit("preview.idle_upgrade_ms", b"l")
    text, _ = settings.config_text(panel.p, panel.keys)
    preview = tomllib.loads(text)["preview"]
    assert preview == dict(
        quality.DEFAULTS,
        ssh_quality="fast",
        diagnostics=True,
        progressive=False,
        quality="fast",
        idle_upgrade_ms=750,
    )
    assert prefs["preview"]["progressive"]
    for invalid in (
        {"quality": "ultra"},
        {"local_quality": "auto"},
        {"idle_upgrade_ms": 0},
        {"diagnostics": 1},
    ):
        with pytest.raises(ValueError):
            quality.preferences(invalid)


def test_auto_and_motion(monkeypatch):
    view = SimpleNamespace(dirty=False, quality=quality.Quality())
    q = view.quality
    assert q.profile(False).label == "HD" and q.profile(True).label == "Balanced"
    now = 0
    monkeypatch.setattr(quality.time, "monotonic", lambda: now)
    m = quality.Motion()
    for i in range(5):
        now = i * 0.01
        m.change(q.prefs)
        assert m.wait(view, True) > 0
    now = 0.11
    assert 0 < m.wait(view, True) < 0.5
    assert m.pending is None and m.upgrade is not None
    now = 0.55
    assert m.wait(view, True) is None and view.dirty
    assert m.upgrade is None
    q.configure({"progressive": False})
    assert q.profile(True, True).label == "Balanced"
    q.cycle()
    assert q.mode == "fast" and quality.Quality().mode == "auto"


def test_transport_extent_and_region(tmp_path):
    src = tmp_path / "plot.png"
    Image.new("RGB", (1400, 700), "white").save(src)
    viewport = graphics.Viewport()
    dest = io.BytesIO()
    fast = quality.PROFILES["fast"]
    viewport.prepare(src, dest, (1600, 1000), profile=fast)
    assert Image.open(dest).size == (720, 360)
    assert viewport.display_size == (1600, 800)
    assert b"c=160,r=40," in kitty.frame(dest.getvalue(), 1, 4, 2, (160, 40))
    viewport.change("view.zoom_in")
    dest = io.BytesIO()
    viewport.prepare(src, dest, (1600, 1000), sixel=True, profile=fast)
    assert Image.open(dest).size == (1600, 1000)
    view = SimpleNamespace(
        surface=(160, 50, viewport.bounds),
        marking=True,
        motion=quality.Motion(),
        quality=quality.Quality(),
    )
    question.drag(view, 0, 119, 39, False)
    question.drag(view, 32, 60, 15, False)
    assert view.region and view.marking and view.motion.pending is not None
    preview = io.BytesIO()
    viewport.prepare(src, preview, (1600, 1000), profile=fast, region=view.region)
    assert (255, 183, 28) in {rgb for _, rgb in Image.open(preview).getcolors()}
    assert Image.open(src).getextrema() == ((255, 255),) * 3
    question.drag(view, 0, 40, 10, True)
    assert view.region == pytest.approx((1 / 3, 0.25, 2 / 3, 0.75))
    assert view.dirty and not view.marking


def test_stale_frame_not_sent(monkeypatch, tmp_path):
    src = tmp_path / "x.png"
    src.touch()
    v = side_view.Viewer(src, tmp_path)
    channel = SimpleNamespace(frame_obsolete=lambda: True)
    monkeypatch.setattr(side_view, "CHANNEL", channel)
    v.compose = lambda: side_view.emit(b"obsolete")
    unexpected = []
    monkeypatch.setattr(
        side_view.sys,
        "stdout",
        SimpleNamespace(buffer=SimpleNamespace(write=unexpected.append)),
    )
    v.draw()
    assert v.dirty and not unexpected


def test_quoted_selection_and_pdf(tmp_path):
    src = tmp_path / "test.py"
    src.write_text("x = 1\nprint(x)\n")
    v = side_view.Viewer(src, tmp_path)
    v.width = 48
    v.lines()
    v.visual = visual.Selection(v.rows, 1, True)
    v.visual.anchor = (0, 0)
    text = question.prompt(v, True)
    assert "test.py:1–2" in text and "> x = 1\n> print(x)" in text
    src = tmp_path / "book.pdf"
    src.touch()
    v = side_view.Viewer(src, tmp_path)
    v.page = 6
    assert "page 7" in question.prompt(v, True)
    tabs = SimpleNamespace(
        current=v,
        channel=SimpleNamespace(keys=keymap.DEFAULTS),
        browser=SimpleNamespace(active=False),
    )
    visual.dispatch(tabs, "selection.start")
    assert "e " in v.notice and "p " in v.notice and not v.visual


def test_review_scope_and_status(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.py").touch()
    (root / "result.csv").touch()
    (root / "unrelated.txt").touch()
    (tmp_path / "outside").touch()
    (root / "escape").symlink_to(tmp_path / "outside")
    with sqlite3.connect(tmp_path / "thread_history_1.sqlite") as db:
        db.execute(
            "CREATE TABLE thread_turns(thread_id,turn_id,status,rollout_ordinal,final_agent_item_id)"
        )
        db.execute(
            "CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,rollout_ordinal,item_json)"
        )
        db.executemany(
            "INSERT INTO thread_turns VALUES('sid',?,?,?,9)",
            [(1, "completed", 1), (2, "inProgress", 2)],
        )
        for n, (sid, turn, status, name) in enumerate(
            [
                ("sid", 1, "completed", "file.py"),
                ("sid", 1, "failed", "failed"),
                ("other", 1, "completed", "another"),
                ("sid", 2, "completed", "newer"),
            ]
        ):
            item = dict(
                type="fileChange",
                status=status,
                changes=[dict(path=name, kind=dict(type="add"))],
            )
            db.execute(
                "INSERT INTO thread_items VALUES(?,?,?,'fileChange',?,?)",
                (sid, turn, n, n, json.dumps(item)),
            )
        final = dict(type="agentMessage", text="[table](result.csv) [bad](escape)")
        db.execute(
            "INSERT INTO thread_items VALUES('sid',1,9,'agentMessage',9,?)",
            (json.dumps(final),),
        )
    db.close()
    text = review.summary(root, review.items(tmp_path, "sid"), lambda z, e: e)
    assert (
        "Added [file.py]" in text
        and "[result.csv]" in text
        and "Added [result.csv]" not in text
    )
    assert not any(
        s in text
        for s in ("escape", "failed", "unrelated", "another", "newer", "outside")
    )
