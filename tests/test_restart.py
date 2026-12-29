"""Guard the workspace boundary without running an Agent or a tmux server."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.workspace import hub, restart


def test_source_copy_is_private_and_independent(tmp_path):
    source = tmp_path / "checkout/yanzi_cli"
    for directory in ("workspace", "preview", "agents"):
        (source / directory).mkdir(parents=True)
    lab = source / "workspace"
    (lab / "__pycache__").mkdir()
    (lab / "manager.py").write_text("v1")
    (lab / "keys.conf").touch()
    (lab / "draft.md").touch()
    (lab / "yanzi").touch()
    (source / "preview/viewer.py").touch()
    copy = restart.pin(tmp_path / "private", lab)
    (lab / "manager.py").write_text("v2")
    assert (copy / "manager.py").read_text() == "v1"
    assert {item.name for item in copy.iterdir()} == {
        "manager.py",
        "keys.conf",
        "yanzi",
    }
    assert (copy.parent / "preview/viewer.py").is_file()
    assert copy.stat().st_mode & 0o077 == 0
    (lab / "link.py").symlink_to(lab / "manager.py")
    with pytest.raises(ValueError):
        restart.pin(tmp_path / "other", lab)


def test_packaged_version_does_not_copy(tmp_path):
    lab = tmp_path / "site-packages/yanzi_cli/workspace"
    assert restart.pin(tmp_path, lab) == lab
    assert not (tmp_path / "code").exists()


def test_only_verified_codex_id_can_resume(tmp_path, monkeypatch):
    w = SimpleNamespace(
        main="%5",
        host="codex",
        local=True,
        dead=False,
        active=True,
        sid=str(uuid4()),
        live_thread=False,
    )
    monkeypatch.setattr(hub, "tm", lambda *args: str(tmp_path))
    assert restart.describe(tmp_path, w)["sid"] == ""
    w.live_thread = True
    assert restart.describe(tmp_path, w)["sid"] == w.sid
    w.local = False
    with pytest.raises(ValueError):
        restart.describe(tmp_path, w)


def test_reload_revalidates_window_identity_and_metadata(tmp_path, monkeypatch):
    rows = [{"main": "%8", "sid": str(uuid4())}]
    monkeypatch.setattr(hub, "windows", lambda *args: rows)
    monkeypatch.setattr(restart, "snapshot", lambda root, windows: windows)
    (tmp_path / "identity").write_text("workspace:42")
    plan = dict(identity="workspace:42", nonce="a" * 32, windows=rows, persistent=False)
    path = tmp_path / "reload.json"
    path.write_text(json.dumps(plan))
    assert restart.pending(tmp_path) == (tmp_path.name, plan["nonce"])
    for change in (
        dict(identity="other"),
        dict(nonce=None),
        dict(persistent="false"),
        dict(windows=[{"main": "%8", "sid": str(uuid4())}]),
    ):
        path.write_text(json.dumps(plan | change))
        with pytest.raises(ValueError):
            restart.pending(tmp_path)
