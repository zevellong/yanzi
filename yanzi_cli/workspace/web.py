"""Dispatch web links. Never interpolate a URL in shell commands or tmux formats."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from urllib.parse import urlsplit


def valid_url(url):
    try:
        parsed = urlsplit(url)
        _ = parsed.port
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and "\\" not in url
            and len(url) <= 16384
            and not any(ord(c) <= 32 or 127 <= ord(c) <= 159 for c in url)
        )
    except ValueError:
        return False


def client_web():
    return os.getenv("YANZI_CLIENT_WEB") == "1" or any(
        os.getenv(k) for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "SIDE_REMOTE")
    )


def open_web(url):
    # Even a forwarded DISPLAY or an explicitly configured server-side browser
    # must not turn a client click into a second, remote open.
    if client_web():
        return ""
    try:
        if not valid_url(url):
            raise ValueError("invalid URL")
        from yanzi_cli.workspace.settings import read
        _, browser = read()
        if browser and not shutil.which(browser[0]):
            raise ValueError("Missing browser")
        if not browser and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
            # Run outside the pane's tty, without a long-lived bridge process.
            command = (
                ["xdg-open", url] if shutil.which("xdg-open") else ["gio", "open", url]
            )
        else:
            # A non-SSH headless terminal can still request a copyable address.
            payload = base64.urlsafe_b64encode(
                json.dumps([browser, url]).encode()
            ).decode()
            command = [
                "tmux",
                "-S",
                os.environ["YANZI_SOCKET"],
                "display-popup",
                "-E",
                "-w",
                "55%" if browser else "80%",
                "-h",
                "100%" if browser else "60%",
                "-x",
                "R",
                "-y",
                "0",
                "--",
                sys.executable,
                "-I",
                str(Path(__file__).resolve()),
                payload,
            ]
        # Clicks on different links can belong to the same tmux double/triple
        # sequence. Coalesce only repeats of this exact URL in this window.
        sock = os.getenv("YANZI_SOCKET")
        from yanzi_cli.workspace.scope import state
        last = state() / "last-web" if sock else None
        key = hashlib.sha256(url.encode()).digest()
        if (
            last
            and last.exists()
            and 0 <= time.time() - last.stat().st_mtime < 0.45
            and last.read_bytes() == key
        ):
            return ""
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if last:
            last.write_bytes(key)
    except (TypeError, OSError, ValueError, KeyError):
        return "无法打开网址 · 请检查链接或 yanzi settings"
    return ""


if __name__ == "__main__":
    browser, url = json.loads(base64.urlsafe_b64decode(sys.argv[1]))
    if browser:
        os.execvp(browser[0], [*browser, url])
    print("Open in your local browser · 请用本机终端打开或复制链接\n")
    print(f"\033]8;;{url}\033\\{url}\033]8;;\033\\\n")
    input("Enter · 返回 ")
