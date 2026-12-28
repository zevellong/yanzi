"""The project tab, directory picker and scratch sessions use isolated fixtures."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.agents.indexes import Session
from yanzi_cli.workspace import locations, projects


@pytest.fixture(autouse=True)
def dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.chdir(tmp_path)


def test_projects_exact_paths_and_agent():
    pins = [
        projects.Bookmark("/p/b", "Preferred", "claude"),
        projects.Bookmark("/empty"),
    ]
    groups = projects.aggregate(
        {
            "codex": [
                Session("a", "a", "/p/b", 100),
                Session("c", "c", "/q/b", 23),
                Session("x", "x", "", 1),
            ],
            "agy": [Session("b", "b", "/p/b/", 40), Session("d", "d", "/q/b/sub", 41)],
        },
        pins,
    )
    assert [p.path for p in groups] == ["/p/b", "/empty", "/q/b/sub", "/q/b"]
    assert [r.sid for _, r in groups[0].entries] == ["a", "b"]
    assert groups[0].name == "Preferred" and groups[0].agent("agy") == "claude"
    assert groups[1].agent("codex") == "codex"
    assert groups[2].agent("codex") == "agy"


def test_bookmark_roundtrip_and_bad_config(tmp_path):
    file = projects.config()
    assert not projects.load() and not file.exists()
    item = projects.Bookmark(str(tmp_path / 'quoted "目录"'), "One \\ two", "agy")
    other = projects.Bookmark("/second")
    assert projects.save(item) == [item]
    assert projects.save(other) == [item, other]
    assert projects.load() == [item, other]
    assert projects.save(item, remove=True) == [other]
    file.write_text('[[projects]]\npath="~/demo"\nagent="codex"')
    assert projects.load()[0].path == str(tmp_path / "demo")
    bad = '[[projects]]\npath="/p"\nagent="unknown"'
    file.write_text(bad)
    with pytest.raises(ValueError):
        projects.save(other)
    assert file.read_text() == bad


def test_fuzzy_paths_are_literal(tmp_path):
    for name in (
        "New Project",
        "New Project 2",
        "notes",
        "中文 目录",
        ".hidden",
        "$(echo bad)",
    ):
        (tmp_path / name).mkdir()
    (tmp_path / "New file").touch()
    assert locations.candidates("~") == ["~/"]
    assert locations.candidates("~/NPJ") == ["~/New Project/", "~/New Project 2/"]
    assert locations.candidates("中目") == ["中文 目录/"]
    assert locations.candidates("New") == ["New Project/", "New Project 2/"]
    assert ".hidden/" not in locations.candidates("")
    assert locations.candidates(".h") == [".hidden/"]
    assert locations.candidates("$") == ["$(echo bad)/"]


def test_scratch_hidden_private_and_non_destructive(tmp_path):
    mux = tmp_path / "mux"
    mux.mkdir()
    empty = projects.scratch()
    used = projects.scratch()
    other = projects.scratch()
    assert empty != used and Path(empty).stat().st_mode & 0o077 == 0
    assert projects.temporary(empty) and projects.temporary(used + "/nested")
    assert not projects.temporary(used.replace("scratch/", "scratch-other/"))
    assert projects.aggregate({"codex": [Session("a", "t", used, 10)]}, []) == []
    for path in (empty, used):
        projects.track(mux, path)
    file = Path(used) / "user.txt"
    file.write_text("keep")
    projects.cleanup(mux)
    assert not Path(empty).exists()
    assert file.read_text() == "keep" and Path(other).exists()
