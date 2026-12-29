"""Real Codex thread and offline reply. The review must not issue a second request."""

import os
import runpy
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    env, _ = fixture["fixture"](root)
    env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp)
    reply, received, ready, done = fixture["responder"]("[ReportLabel](report.md)")
    ready.set()
    with HTTPServer(("127.0.0.1", 0), reply) as http:
        profile = root / "home/config.toml"
        profile.write_text(
            profile.read_text().replace(
                "127.0.0.1:1/", f"127.0.0.1:{http.server_port}/"
            )
        )
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            with fixture["Terminal"](root, env, ["new", "--no-daemon"]) as t:
                t.wait(lambda s: "›" in s)
                os.write(t.fd, b"PING_YANZI")
                time.sleep(0.2)
                os.write(t.fd, b"\r")
                t.wait(lambda s: done.is_set() and "ReportLabel" in s)
                http.shutdown()
                time.sleep(0.35)
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda _: t.tm("display", "-p", "#{@preview}").strip() == "1")
                os.write(t.fd, b"B")
                t.wait(lambda _: "report.md" in t.tm("capturep", "-pt", "%1"))
                print("PASS on-demand review of last completed local reply")
        finally:
            http.shutdown()
