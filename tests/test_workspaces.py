"""Offline workspace discovery, cleanup and state boundaries."""

import socket
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.workspace import hub, keymap, turn_status


def test_window_shortcuts():
    keys = keymap.DEFAULTS
    keymap.validate(keys)
    assert keys["global"] == {"F6": "mode.toggle"}
    assert keys["preview"]["A"] == "workspace.manage"
    assert keys["preview"]["a"] == "history.open"
    assert keys["preview"]["<"] == "workspace.previous"
    assert keys["preview"][">"] == "workspace.next"
    assert keys["preview"]["d"] == "move.halfdown"
    assert keys["preview"]["x"] == "tab.close"


def test_private_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "runtime", lambda: tmp_path)
    root = tmp_path / "yanzi-12345678"
    root.mkdir(mode=0o700)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(root / "mux"))
    marker = root / "identity"
    marker.write_text(f"{root.name}:{(root / 'mux').stat().st_ino}")
    stale = []
    assert hub.discover(stale=stale) == []
    assert stale == [root.name] and root.exists()
    with hub.lock(root, "client"):
        hub.discover(clean=True)
        assert root.exists()
    root.chmod(0o755)
    hub.discover(clean=True)
    assert root.exists()
    root.chmod(0o700)
    marker.write_text("foreign")
    hub.discover(clean=True)
    assert root.exists()
    marker.write_text(f"{root.name}:{(root / 'mux').stat().st_ino}")
    hub.discover(clean=True)
    assert not root.exists()


def test_status_is_scoped_to_local_confirmed_ids(tmp_path, monkeypatch):
    sid = str(uuid4())
    with sqlite3.connect(tmp_path / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads(id,history_mode,title)")
        db.execute("INSERT INTO threads VALUES(?,'paginated','approval')", (sid,))
    with sqlite3.connect(tmp_path / "thread_history_1.sqlite") as db:
        db.execute(
            "CREATE TABLE thread_turns(thread_id,status,completed_at,rollout_ordinal)"
        )
        db.execute(
            "INSERT INTO thread_turns VALUES(?,'waitingOnApproval',NULL,4)", (sid,)
        )
    rows = [
        hub.Window(
            f"@{i}",
            f"%{i}",
            host,
            i == 0,
            False,
            local,
            False,
            "",
            "",
            sid[:29] + "...",
        )
        for i, (host, local) in enumerate(
            [("agy", False), ("codex", True), ("codex", False), ("claude", False)]
        )
    ]
    turn_status.populate(rows, tmp_path)
    assert [w.state for w in rows] == ["", "waitingOnApproval", "", ""]
    calls = []
    monkeypatch.setattr(hub, "tm", lambda _, *args: calls.append(args))
    hub.badges(tmp_path, rows)
    assert "[1/4 · ⚠1] " in calls[0] and "[2/4] " in calls[0]
    hub.badges(tmp_path, rows[:1])
    assert "[1/1] " not in calls[1]
    with sqlite3.connect(tmp_path / "state_5.sqlite") as db:
        db.execute(
            "INSERT INTO threads VALUES(?,'paginated','ambiguous')",
            (sid[:29] + str(uuid4())[-7:],),
        )
    turn_status.populate(rows, tmp_path)
    assert not rows[1].sid and not rows[1].state


def test_changed_confirmation_never_closes(tmp_path, monkeypatch):
    w = hub.Window("@2", "%4", "agy", True, True, False, False, "", "", "")
    monkeypatch.setattr(hub, "windows", lambda root: [w])
    monkeypatch.setattr(
        hub, "destroy", lambda root: pytest.fail("closed a changed workspace")
    )
    with pytest.raises(ValueError):
        hub.close(tmp_path, "%4", ["%1", "%4"])


def test_manager_caption(monkeypatch):
    from yanzi_cli.workspace.i18n import translator
    from yanzi_cli.workspace.manager import caption

    monkeypatch.setattr(socket, "gethostname", lambda: "station.local")
    w = hub.Window("@1", "%2", "agy", True, False, False, False, "", "", "station")
    assert caption(w, translator("en")) == "New session"
    w.title = "station.local"
    assert caption(w, translator("zh")) == "新会话"
    w.title = "Session title"
    assert caption(w, translator("en")) == "Session title"
    w.label = "Restored title"
    assert caption(w, translator("en")) == "Restored title"
