"""Offline environment checks. Never start an agent or print user data."""

import importlib.util
import json
import os
import pty
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, suppress
from pathlib import Path

from .workspace.i18n import translator


def probe_tmux(binary):
    """Send a real mouse event to a disposable terminal, never to the user."""
    with tempfile.TemporaryDirectory(prefix="yanzi-test-") as folder:
        root = Path(folder)
        sock = root / "mux"
        cfg = root / "probe.conf"
        cfg.write_text(
            "set -sg exit-unattached on\nset -g mouse on\nset -g status off\n"
            "set -as terminal-features ',*:hyperlinks'\n"
            "bind -n MouseDown1Pane set -gF @clicked '#{mouse_hyperlink}'\n"
        )
        env = dict(HOME=folder, PATH=os.defpath, LANG="C.UTF-8", TERM="xterm-256color")
        cmd = [binary, "-S", str(sock), "-f", str(cfg)]

        def query(*args):
            return subprocess.run(
                [*cmd, *args],
                env=env,
                capture_output=True,
                timeout=2,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="replace",
            ).stdout.strip()

        version = re.fullmatch(r"tmux ([0-9A-Za-z.+_-]+)", query("-V"))
        popup = any(
            line.startswith("display-popup ")
            for line in query("list-commands").splitlines()
        )
        marker = "file:///yanzi-probe"
        script = r"printf '\033]8;;file:///yanzi-probe\033\\LINK\033]8;;\033\\'; exec sleep 4"
        master, slave = pty.openpty()
        try:
            with subprocess.Popen(
                [*cmd, "new-session", "--", "/bin/sh", "-c", script],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                env=env,
            ) as client:
                try:
                    deadline = time.monotonic() + 2
                    frame = b""
                    while time.monotonic() < deadline and client.poll() is None:
                        if select.select([master], [], [], 0.1)[0]:
                            frame += os.read(master, 8192)
                        if b"LINK" in frame:
                            break
                    sixel = query("display-message", "-p", "#{sixel_support}") == "1"
                    link = False
                    if b"LINK" in frame:
                        os.write(master, b"\033[<0;2;1M\033[<0;2;1m")
                        for _ in range(10):
                            if query("show-options", "-gqv", "@clicked") == marker:
                                link = True
                                break
                            time.sleep(0.025)
                    return version[1] if version else "?", popup, link, sixel
                finally:
                    with suppress(OSError, subprocess.SubprocessError):
                        query("kill-server")
                    if client.poll() is None:
                        client.terminate()
        finally:
            os.close(slave)
            os.close(master)


def index_status(host):
    # Schema only. Never read prompt text or list workspace paths.
    if host == "claude":
        home = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        folder = home / "projects"
        if not folder.is_dir():
            return "absent"
        return "ready" if os.access(folder, os.R_OK | os.X_OK) else "unavailable"
    if host == "codex":
        home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
        db, table = home / "state_5.sqlite", "threads"
        required = {"id", "title", "cwd", "updated_at", "archived"}
    else:
        home = Path.home() / ".gemini/antigravity-cli"
        db, table = home / "conversation_summaries.db", "conversation_summaries"
        required = {
            "conversation_id",
            "title",
            "preview",
            "workspace_uris",
            "parent_conversation_id",
            "last_modified_time",
        }
    if not db.is_file():
        return "absent"
    try:
        with closing(
            sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.2)
        ) as conn:
            fields = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            return "ready" if required <= fields else "unknown schema"
    except (sqlite3.Error, OSError):
        return "unavailable"


def has_qt():
    from .preview.render import qt_environment

    # Import only. Do not create a window or load a document.
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "from PySide6.QtPdf import QPdfDocument; from PySide6.QtWebEngineCore import QWebEnginePage",
            ],
            env=qt_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def packages(missing):
    import platform

    try:
        info = platform.freedesktop_os_release()
    except OSError:
        return ""
    ids = set((info.get("ID", "") + " " + info.get("ID_LIKE", "")).split())
    if "arch" in ids:
        command, pdf = "sudo pacman -S", "poppler"
    elif ids & {"ubuntu", "debian"}:
        command, pdf = "sudo apt install", "poppler-utils"
    elif ids & {"fedora", "rhel"}:
        command, pdf = "sudo dnf install", "poppler-utils"
    else:
        return ""
    names = [
        pdf if tool == "pdf" else tool
        for tool in ("tmux", "chafa", "pdf")
        if tool in missing
    ]
    return " ".join([command, *names]) if names else ""


def diagnose(args, lang):
    tr = translator(lang)
    if args not in ([], ["--json"], ["--clean"]):
        print("yanzi doctor [--json | --clean]")
        return 0 if args in (["--help"], ["-h"]) else 2
    report = []

    def add(name, state, detail):
        report.append({"name": name, "status": state, "detail": detail})

    add("Python", "ok", sys.version.split()[0])
    deps = {"rich": "rich", "markdown_it": "markdown-it-py", "PIL": "Pillow"}
    absent = [
        name for module, name in deps.items() if not importlib.util.find_spec(module)
    ]
    add(
        "Python packages",
        "error" if absent else "ok",
        tr("缺少 ", "Missing ") + ", ".join(absent)
        if absent
        else ", ".join(deps.values()),
    )
    if os.getenv("TMUX"):
        add("TMUX", "warning", tr("请在 tmux 外启动 Yanzi", "Start Yanzi outside tmux"))
    missing = []
    binary = shutil.which("tmux")
    sixel = None
    if not binary:
        missing.append("tmux")
        add("tmux", "error", tr("找不到 tmux", "Not installed"))
    else:
        try:
            version, popup, link, sixel = probe_tmux(binary)
            add("tmux", "ok", version)
            for name, available in (
                ("display-popup", popup),
                ("mouse_hyperlink", link),
            ):
                add(
                    name,
                    "ok" if available else "error",
                    tr("通过", "Passed")
                    if available
                    else tr(
                        "检测未通过，请检查 tmux 版本",
                        "Probe failed, check your tmux version",
                    ),
                )
        except (OSError, subprocess.SubprocessError):
            add(
                "tmux",
                "error",
                tr("无法运行临时终端测试", "Could not run the private terminal test"),
            )

    if binary:
        from .workspace.hub import discover
        stale = []
        live = discover(stale=stale, clean=args==["--clean"])
        add("Workspaces","info",tr("活跃 ", "Live ")+str(len(live))+
            tr(" · 失联候选 ", " · Stale candidates ")+str(len(stale)))
        for item in live:
            status=tr("已连接","Attached") if item.attached else tr("可接回","Detached")
            add(item.root.name,"info",f"{status} · {item.count} "+tr("个窗口","windows")+
                f" · {item.waiting} "+tr("待处理","waiting"))
        if stale:
            if args==["--clean"]:
                from .workspace.hub import runtime
                removed=sum(not (runtime()/name).exists() for name in stale)
                add("Cleanup","info",tr("已清理 ","Removed ")+str(removed))
            else:
                add("Cleanup","info","yanzi doctor --clean")

    mode = os.getenv("YANZI_IMAGE", "auto").lower()
    from yanzi_cli.preview.kitty import enabled as kitty_enabled
    if mode not in ("sixel", "symbols", "kitty"):
        mode = "auto"
    if kitty_enabled():
        graphics = tr("优先 Kitty，预览时检查窗格像素与透传", "Prefer Kitty, check pane pixels and passthrough at preview time")
    elif sixel is True:
        graphics = tr(
            "tmux 支持 Sixel，实际终端能力在预览时确认",
            "tmux supports Sixel, terminal negotiated at preview time",
        )
    elif sixel is False:
        graphics = tr(
            "tmux 未报告 Sixel 支持，自动模式回退到字符",
            "No tmux Sixel support reported, auto falls back to symbols",
        )
    else:
        graphics = tr("终端能力未知", "Terminal support unknown")
    add("Graphics", "info", mode + " · " + graphics)
    found = False
    for name in ("codex", "claude", "agy"):
        installed = bool(shutil.which(name))
        found |= installed
        state = index_status(name)
        zh = {
            "absent": "未创建",
            "ready": "可用",
            "unknown schema": "结构未知",
            "unavailable": "无法读取",
        }
        add(
            name,
            "ok" if installed else "optional",
            (tr("已安装", "Installed") if installed else tr("未安装", "Not installed"))
            + tr(" · 会话索引 ", " · session index ")
            + tr(zh[state], state),
        )
    if not found:
        add(
            "Agent",
            "error",
            tr("请安装至少一个 Agent CLI", "Install at least one agent CLI"),
        )
    for name, tools in (
        ("chafa", ("chafa",)),
        ("pdf", ("pdfinfo", "pdftoppm", "pdftotext")),
        ("ttyd", ("ttyd",)),
    ):
        absent = [tool for tool in tools if not shutil.which(tool)]
        if absent:
            missing.append(name)
        add(
            name,
            "optional" if absent else "ok",
            tr("缺少 ", "Missing ") + ", ".join(absent)
            if absent
            else (", ".join(tools) if len(tools) > 1 else tr("已安装", "Installed")),
        )
    remote = any(
        os.getenv(k) for k in ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "SIDE_REMOTE")
    )
    desktop = bool(os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY"))
    for name, tools in (
        ("Clipboard", ("wl-copy", "xclip", "xsel")),
        ("Desktop", ("xdg-open", "gio")),
    ):
        found_tools = [tool for tool in tools if shutil.which(tool)]
        detail = (
            ", ".join(found_tools)
            if found_tools
            else tr("未找到 ", "Missing ") + " / ".join(tools)
        )
        if name == "Clipboard":
            detail += tr(
                " · 终端复制还取决于 OSC 52", " · terminal copy also depends on OSC 52"
            )
        if remote:
            detail = (
                tr("SSH · 不调用服务器桌面", "SSH · server desktop disabled")
                + " · "
                + detail
            )
        elif not desktop:
            detail = (
                tr("未检测到图形桌面", "No graphical session detected") + " · " + detail
            )
        add(
            name,
            "info" if remote or not desktop else "ok" if found_tools else "optional",
            detail,
        )
    qt = has_qt()
    add(
        "HTML",
        "ok" if qt else "optional",
        "PySide6 · QtPdf + QtWebEngine"
        if qt
        else tr(
            "仅正文，安装时增加 --with PySide6",
            "Text only, add --with PySide6 when installing",
        ),
    )
    if hint := packages(missing):
        add("Install", "info", hint)
    if args==["--json"]:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(tr("Yanzi · 环境自检", "Yanzi · Environment check"))
        for item in report:
            print(f"[{item['status']:8}] {item['name']:16} {item['detail']}")
    return int(any(item["status"] == "error" for item in report))
