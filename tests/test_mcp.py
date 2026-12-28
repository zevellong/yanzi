"""MCP wire behavior, path scope and ambiguity on a shared daemon."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yanzi_cli import mcp
from yanzi_cli.workspace import hub


def test_stdio(tmp_path):
    def rpc(mid, method, params):
        return json.dumps(dict(jsonrpc="2.0", id=mid, method=method, params=params))

    messages = [
        rpc(0, "initialize", {"protocolVersion": "2025-06-18"}),
        '{"jsonrpc":"2.0","method":"notifications/initialized"}',
        rpc(1, "tools/list", {}),
        rpc(2, "tools/call", {"name": "yanzi_context"}),
        rpc(3, "tools/call", {"name": "execute"}),
        "invalid",
        "0" * 70000,
        rpc(4, "ping", {}),
    ]
    result = subprocess.run(
        [sys.executable, "-I", ROOT / "yanzi_cli/workspace/yanzi", "mcp"],
        env={"HOME": str(tmp_path), "PATH": str(tmp_path)},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        input="\n".join(messages) + "\n",
        timeout=4,
        check=True,
    )
    responses = list(map(json.loads, result.stdout.splitlines()))
    assert not result.stderr
    assert [r["id"] for r in responses] == [0, 1, 2, 3, None, None, 4]
    assert responses[0]["result"]["protocolVersion"] == "2025-06-18"
    version = subprocess.check_output(
        [sys.executable, "-I", ROOT / "yanzi_cli/workspace/yanzi", "--version"],
        text=True,
    ).strip()
    assert version == "yanzi " + responses[0]["result"]["serverInfo"]["version"]
    assert {x["name"] for x in responses[1]["result"]["tools"]} == {
        mcp.PREVIEW,
        mcp.NOTE,
        mcp.CONTEXT,
        mcp.WINDOWS,
    }
    assert responses[2]["result"]["isError"]
    assert responses[3]["error"]["code"] == -32602
    assert responses[-1]["result"] == {}
    assert not list(tmp_path.iterdir())


def test_target(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    file = project / "file.py"
    file.write_text("pass")
    other = tmp_path / "secret"
    other.write_text("off limits")
    (project / "link").symlink_to(other)
    for path in [
        "link",
        "../secret",
        str(other),
        "file://untrusted/x",
        ".",
        "https://example.org",
        "file.py\x00",
    ]:
        with pytest.raises(ValueError):
            args = dict(path=path)
            mcp.validate(mcp.PREVIEW, args)
            mcp.target(project, args)
    args = {"path": file.as_uri() + "#L1"}
    assert mcp.target(project, args) == file and args["line"] == 1
    for arg in [
        {"line": True},
        {"page": 0},
        {"page": 1, "line": 2},
        {"view": "table", "line": 2},
        {"command": "x"},
    ]:
        with pytest.raises(ValueError):
            mcp.validate(mcp.PREVIEW, dict(path="file.py", **arg))


def test_ambiguous_project_is_never_a_route(tmp_path, monkeypatch):
    for key in ["YANZI_SOCKET", "TMUX_PANE", "YANZI_MAIN", "CODEX_THREAD_ID"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    rows = [
        hub.Window(
            "@0", "%0", "codex", True, False, True, False, "", "", "", live_thread=True
        )
    ]
    monkeypatch.setattr(
        hub,
        "discover",
        lambda **kwargs: [SimpleNamespace(root=tmp_path, attached=True)],
    )
    monkeypatch.setattr(hub, "windows", lambda *args: rows)
    monkeypatch.setattr(hub, "tm", lambda *args: str(tmp_path))
    with pytest.raises(ValueError):
        mcp.resolve(False)
    assert mcp.resolve(True)[1].main == "%0"
    with pytest.raises(ValueError):
        mcp.Client(True).call(mcp.CONTEXT, {})
    rows.append(hub.Window("@1", "%1", "codex", False, False, True, False, "", "", ""))
    with pytest.raises(ValueError):
        mcp.resolve(True)
    rows[1].host = "agy"
    with pytest.raises(ValueError):
        mcp.resolve(True)
    monkeypatch.setenv("YANZI_SOCKET", str(tmp_path / "mux"))
    monkeypatch.setenv("TMUX_PANE", "%0")
    monkeypatch.setattr(hub, "inspect", lambda root: True)
    client = mcp.Client()
    initial = client.call(mcp.WINDOWS, {})["windows"]
    assert [item["current"] for item in initial] == [True, False]
    rows[0].active, rows[1].active = False, True
    with pytest.raises(ValueError):
        client.call(mcp.WINDOWS, {})
    monkeypatch.setenv("TMUX_PANE", "%1")
    with pytest.raises(ValueError):
        client.call(mcp.WINDOWS, {})
    assert mcp.Client().call(mcp.WINDOWS, {})["windows"][1]["current"]


def test_selection_scope_and_expiry(monkeypatch):
    from yanzi_cli.workspace import passive, visual

    view = SimpleNamespace(rows=["一" * 2500, "b"])
    view.visual = visual.Selection(view.rows, 0, True)
    monkeypatch.setattr(passive.time, "monotonic", lambda: 100)
    view.recent_selection = passive.capture(view)
    assert "一" not in repr(view.recent_selection)
    view.visual = None
    assert len(passive.selected_text(view)) == 2049
    monkeypatch.setattr(passive.time, "monotonic", lambda: 191)
    assert passive.selected_text(view) is None
    assert view.recent_selection is None
    view.visual = visual.Selection(view.rows, 0, True)
    view.recent_selection = passive.capture(view)
    view.rows = ["updated"]
    view.visual = None
    assert passive.selected_text(view) is None


def test_fixed_identity_and_fallback(tmp_path, monkeypatch):
    for key in ["YANZI_SOCKET", "TMUX_PANE", "CODEX_THREAD_ID"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    sid = str(uuid4())
    w = hub.Window(
        "@0", "%0", "codex", True, False, True, False, "", sid, sid, live_thread=True
    )
    monkeypatch.setattr(hub, "windows", lambda *a: [w])
    monkeypatch.setattr(hub, "tm", lambda *a: str(tmp_path))
    monkeypatch.setattr(
        hub, "discover", lambda **kw: [SimpleNamespace(root=tmp_path, attached=True)]
    )
    monkeypatch.setattr(hub, "inspect", lambda *a: True)
    fallback = mcp.Client(True)
    with pytest.raises(mcp.ToolError, match="not_found"):
        fallback.call(mcp.PREVIEW, {"path": "missing"})
    w.sid = str(uuid4())
    with pytest.raises(mcp.ToolError, match="no_active_window"):
        fallback.call(mcp.PREVIEW, {"path": "missing"})
    monkeypatch.setenv("YANZI_SOCKET", str(tmp_path / "mux"))
    monkeypatch.setenv("TMUX_PANE", "%0")
    monkeypatch.setenv("CODEX_THREAD_ID", sid)
    w.sid = sid
    pinned = mcp.Client()
    assert pinned.call(mcp.CONTEXT, {})["tabs"] == []
    w.sid = str(uuid4())
    with pytest.raises(mcp.ToolError, match="no_active_window"):
        pinned.call(mcp.CONTEXT, {})
    assert mcp.unavailable(OSError("private path"))["reason"] == "unavailable"


def test_skill_stdout_only(tmp_path):
    cmd = [sys.executable, "-I", ROOT / "yanzi_cli/workspace/yanzi", "mcp", "--skill"]
    skill = subprocess.run(
        cmd, env={"HOME": str(tmp_path)}, cwd=tmp_path, capture_output=True, check=True
    )
    assert not skill.stderr and not list(tmp_path.iterdir())
    assert skill.stdout == (ROOT / "skills/yanzi-preview/SKILL.md").read_bytes()


def test_new_after_no_daemon_is_not_a_prompt(tmp_path, monkeypatch):
    from yanzi_cli.workspace import launch, settings

    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(launch.shutil, "which", lambda _: "/usr/bin/codex")
    spec = launch.build(
        "codex", ["--no-daemon", "new"], settings.DEFAULTS, str(tmp_path)
    )
    assert not spec.picker and "--no-daemon" in spec.command
    assert "new" not in spec.command and "resume" not in spec.command


@pytest.mark.parametrize(
    "fields",
    [
        {"title": ""},
        {"title": "a" * 41},
        {"title": " "},
        {"title": "bad\u202e"},
        {"content": " "},
        {"content": "bad\x1b[2J"},
        {"content": "a\x00b"},
        {"content": "文" * 21846},
        {"format": "html"},
        {"format": "svg"},
        {"format": "../txt"},
        {"path": "x"},
        {"format": None},
    ],
)
def test_note_limits(fields):
    with pytest.raises(mcp.ToolError, match="invalid_arguments"):
        mcp.validate(mcp.NOTE, {"title": "Review", "content": "ok", **fields})


def test_note_links_history_and_search(tmp_path):
    from yanzi_cli.preview.side_view import Tabs
    from yanzi_cli.workspace import control, reading

    folder = tmp_path / "private"
    folder.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    src = project / "src"
    src.mkdir()
    path = src / "auth.py"
    path.write_text("x = 1\n" * 200)
    (project / "plot.png").touch()
    tabs = Tabs(folder, {})
    tabs.channel = SimpleNamespace(reading=reading.Reading())
    body = "[Original](src/auth.py#L40)\n\n`src/auth.py:142`\n\n[Plot](plot.png)"
    tabs.note(project, "Design", body, "md")
    note = tabs.current
    note.width, note.height = 36, 28
    note.lines()
    links = [str(target) for _, _, target, _ in note.visible_links()]
    assert path.as_uri() + "#L40" in links
    assert path.as_uri() + "#L142" in links
    assert str(project / "plot.png") in links
    for q in ("临时", "note", "Design"):
        assert control.search_locations([(0, "2", str(note.src))], q)
    assert not note.subject and not list(folder.rglob("*.*"))
    history = tabs.channel.reading
    note.top = 1
    tabs.add(path)
    assert history.travel(tabs, False) and tabs.current is note
    assert history.travel(tabs, True) and tabs.current.src == path
    assert history.compare(tabs) and tabs.current is note
    tabs.note(project, "Design", "Name,X\nA,4", "csv")
    assert len(tabs.items) == 2 and tabs.current.table_mode
    assert tabs.current.note == "Design" and tabs.current is not note
    tabs.close(tabs.index)
    assert not history.reopen(tabs) and list(history.recent) == [path]
    assert not history.travel(tabs, False)
    assert history.locations(tabs) == [(0, path)]
    assert not any(p.is_file() for p in folder.rglob("*"))
