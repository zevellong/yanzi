"""Local launch contracts, without depending on an installed Agent CLI."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yanzi_cli import doctor
from yanzi_cli.agents import AGENTS, indexes
from yanzi_cli.workspace import i18n, sessions, settings

CLI = ROOT / "yanzi_cli/workspace/yanzi"


def launch(home, *args, lang="C.UTF-8"):
    return subprocess.run(
        [sys.executable, "-IB", CLI, *args],
        env={"PATH": str(home), "HOME": str(home), "LANG": lang, "TMUX": "outer"},
        cwd=home,
        text=True,
        capture_output=True,
        timeout=15,
    )


def test_auto_language_and_override(monkeypatch):
    assert settings.DEFAULTS["language"] == "auto"
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("LC_MESSAGES", "zh_CN.UTF-8")
    assert i18n.language(settings.DEFAULTS) == "zh"
    monkeypatch.setenv("LC_ALL", "C")
    assert i18n.language(settings.DEFAULTS) == "en"
    assert i18n.language({"language": "zh"}) == "zh"


def test_web_help_follows_preferences(tmp_path):
    assert "Loopback only" in launch(tmp_path, "--web", "--help").stdout
    config = tmp_path / ".config/yanzi/settings.toml"
    config.parent.mkdir(parents=True)
    config.write_text('language = "zh"')
    assert "仅监听" in launch(tmp_path, "--web", "--help").stdout


def test_doctor_isolated_offline(tmp_path):
    home = tmp_path
    secret = "do-not-print-this-title"
    db = home / ".codex/state_5.sqlite"
    db.parent.mkdir()
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE threads(id,title,cwd,updated_at,archived)")
        conn.execute("INSERT INTO threads(title) VALUES(?)", (secret,))
    conn.close()
    before = db.read_bytes()
    result = launch(home, "doctor", "--json")
    assert result.returncode == 1 and not result.stderr
    assert secret not in result.stdout and str(home) not in result.stdout
    report = {r["name"]: r for r in json.loads(result.stdout)}
    assert report["tmux"]["status"] == report["Agent"]["status"] == "error"
    assert report["chafa"]["status"] == "optional"
    assert "ready" in report["codex"]["detail"]
    assert db.read_bytes() == before
    assert not (home / ".config").exists()


def test_mcp_help_is_pipeable(tmp_path):
    short = launch(tmp_path, "mcp", "-h")
    long = launch(tmp_path, "mcp", "--help")
    assert short.returncode == long.returncode == 0
    assert short.stdout == long.stdout and "yanzi mcp --skill" in short.stdout
    assert not short.stderr and not long.stderr
    bad = launch(tmp_path, "mcp", "--unknown")
    assert bad.returncode == 2 and bad.stderr and not bad.stdout


def test_doctor_preserves_agent_command(tmp_path):
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/sh\necho "$@"\n')
    fake.chmod(0o700)
    assert launch(tmp_path, "--claude", "doctor").stdout.strip() == "doctor"
    assert AGENTS["claude"].direct(["doctor"])
    assert launch(tmp_path, "--claude", "new").stdout == "\n"
    assert AGENTS["claude"].normalize(["new", "--model", "demo"]) == ["--model", "demo"]
    assert AGENTS["claude"].normalize(["-p", "new"]) == ["-p", "new"]
    assert AGENTS["claude"].normalize(["--resume", "new"]) == ["--resume", "new"]
    assert AGENTS["agy"].normalize(["new"]) == []
    assert AGENTS["agy"].normalize([]) == ["agentview"]
    assert not AGENTS["claude"].states and not AGENTS["agy"].states


def test_unknown_index_is_not_created(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    assert doctor.index_status("codex") == "absent"
    rows = [indexes.Session("first", "same", "/project", 0, True)]
    assert indexes.turn_states(rows) == {}
    assert not list(tmp_path.iterdir())
    (tmp_path / "state_5.sqlite").touch()
    assert doctor.index_status("codex") == "unknown schema"


@pytest.mark.parametrize(
    "state",
    [
        "waitingOnApproval",
        "waitingOnUserInput",
        "inProgress",
        "completed",
        "interrupted",
        "failed",
        "other",
    ],
)
def test_visible_turns(tmp_path, monkeypatch, state):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    rows = [
        indexes.Session(s, "same", "/project", 0, s != "legacy")
        for s in ("first", "second", "legacy")
    ]
    with sqlite3.connect(tmp_path / "thread_history_1.sqlite") as conn:
        conn.execute("CREATE TABLE thread_turns(thread_id,rollout_ordinal,status)")
        conn.executemany(
            "INSERT INTO thread_turns VALUES(?,?,?)",
            [
                ("first", 9, state),
                ("first", 1, "wrong"),
                ("second", 2, "failed"),
                ("legacy", 3, "completed"),
            ],
        )
    conn.close()
    turns = sessions.VisibleTurns()
    assert turns.read("codex", rows[:1]) == {"first": state}
    states = turns.read("codex", rows)
    assert states == {"first": state, "second": "failed"}
    assert sessions.turn_label(
        states, "first", i18n.translator("zh")
    ) == i18n.STATUS.get(state, "未知")
    assert sessions.turn_label(states, "legacy", i18n.translator("en")) == "Unknown"
    assert turns.read("agy", rows) == {}


def test_waiting_states_are_explicit():
    from yanzi_cli.workspace.turn_status import status_label

    assert status_label("waitingOnApproval", 10, False) == "等待审批"
    assert status_label("waitingOnUserInput", 10, True) == "Input"
    assert status_label("unknown", 10, True) == ""


def test_launcher_rejects_typos_before_daemon(tmp_path):
    marker = tmp_path / "started"
    fake = tmp_path / "codex"
    fake.write_text('#!/bin/sh\necho "$@" > "$HOME/started"\n')
    fake.chmod(0o700)
    for arg, hint in [
        ("setting", "settings"),
        ("key", "keys"),
        ("docter", "doctor"),
        ("--unknown-flag", "--codex"),
    ]:
        result = launch(tmp_path, arg)
        assert result.returncode == 2 and hint in result.stderr
        assert not marker.exists()
    assert launch(tmp_path, "-v").stdout == launch(tmp_path, "--version").stdout
    assert launch(tmp_path, "--codex", "--version").returncode == 0
    assert marker.read_text().strip() == "--version"


def test_bilingual_help_fits_80_cells(tmp_path):
    from rich.cells import cell_len

    for lang, word in [("zh_CN.UTF-8", "设置"), ("C.UTF-8", "Preferences")]:
        result = launch(tmp_path, "--help", lang=lang)
        assert result.returncode == 0 and word in result.stdout
        assert max(map(cell_len, result.stdout.splitlines())) < 80
        assert launch(tmp_path, "help", lang=lang).stdout == result.stdout
    report = json.loads(launch(tmp_path, "doctor", "--json").stdout)
    assert {"Clipboard", "Desktop"} <= {row["name"] for row in report}
