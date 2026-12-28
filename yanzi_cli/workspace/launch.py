"""Build the same Agent command at startup and in the window picker."""

import json
import os
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from yanzi_cli.agents import AGENTS
from yanzi_cli.workspace import settings as prefs
from yanzi_cli.workspace.i18n import translator


@dataclass
class Launch:
    host: str
    command: list[str]
    local: bool = False
    sidebar: bool = False
    picker: bool = False
    sid: str = ""
    caption: str = ""


def build(host, args, opts, cwd, caption=""):
    args = list(args)
    tr = translator(prefs.language(opts))
    agent = AGENTS[host]
    direct = [a for a in args if a not in ("--no-daemon", "--yolo")]
    sid = direct[1] if len(direct) == 2 and direct[0] == agent.resume else ""
    if host != "codex":
        program = shutil.which(host)
        if not program or not os.access(program, os.X_OK):
            raise ValueError("Missing " + host)
        return Launch(
            host,
            ["/usr/bin/env", os.path.abspath(program), *agent.normalize(args)],
            sid=sid,
            caption=caption,
        )
    codex = shutil.which("codex")
    if not codex:
        raise ValueError(
            tr(
                "找不到 codex，请运行 yanzi doctor",
                "Missing codex on PATH · run yanzi doctor",
            )
        )
    codex = os.path.abspath(codex)
    launch_args = [
        a
        for a in args
        if a
        not in ("--no-daemon", "--yolo", "--dangerously-bypass-approvals-and-sandbox")
    ]
    picker = launch_args in ([], ["resume"], ["resume", "--all"])
    if not launch_args:
        args += ["resume", "--all"]
    elif launch_args[0] == "new":
        args.remove("new")
    if (
        not opts["background"]
        and "--no-daemon" not in args
        and not any(a == "--remote" or a.startswith("--remote=") for a in args)
    ):
        args.insert(0, "--no-daemon")
    if "--no-daemon" not in args and not any(
        a == "--remote" or a.startswith("--remote=") for a in args
    ):
        # A standalone resume picker may silently fall back to embedded mode.
        # Start only when necessary, never stop or update a shared service.
        try:
            subprocess.run(
                [codex, "app-server", "daemon", "start"],
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                timeout=25,
                check=True,
            )
            args[0:0] = ["--remote", "unix://"]
        except (subprocess.SubprocessError, OSError):
            raise ValueError(
                tr(
                    "无法启动共享后台 · 可使用 yanzi --no-daemon 只在此终端运行",
                    "Cannot start the shared daemon · try yanzi --no-daemon",
                )
            )
    # tmux derives pane_current_command from argv[0], splitting at spaces.
    command = [codex]
    # A private pane title identifies the live thread, including after /resume.
    # Never look up an explicit remote server's IDs in the local history.
    local_answer = all(
        (arg != "--remote" or args[i + 1 : i + 2] == ["unix://"])
        and (not arg.startswith("--remote=") or arg == "--remote=unix://")
        for i, arg in enumerate(args)
    )
    if local_answer:
        command += ["-c", 'tui.terminal_title=["thread-id"]']
    # Session-local dispatch keys. Keep the user's bindings, never edit config.toml.
    config_home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    try:
        custom = (
            tomllib.loads((config_home / "config.toml").read_text())
            .get("tui", {})
            .get("keymap", {})
            .get("global", {})
        )
    except (OSError, ValueError):
        custom = {}
    native_sidebar = local_answer and not any(
        k in custom
        for k in (
            "leader",
            "focus_main_composer",
            "focus_sidebar_content",
            "hide_all_sidebars",
        )
    )
    for action, extra, default in (
        ("select_transcript", "f12", ["ctrl-space"]),
        ("open_agents", "f11", []),
    ):
        keys = custom.get(action, default)
        if not isinstance(keys, list):
            keys = [keys]
        value = json.dumps(list(dict.fromkeys([*keys, extra])))
        command.extend(["-c", f"tui.keymap.global.{action}={value}"])
    command.extend(prefs.speed_args(opts))
    command.extend(args)

    return Launch(host, command, local_answer, native_sidebar, picker, sid, caption)
