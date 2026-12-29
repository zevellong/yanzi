"""Drive a real tmux and local Codex with SSH flags, without an API request."""

import json
import os
import runpy
import tempfile
import time
from pathlib import Path

import cairo

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    env, sid = fixture["fixture"](root)
    env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp, SSH_CLIENT="fixture", YANZI_IMAGE="symbols")
    config = Path(env["HOME"]) / ".config/yanzi/settings.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[preview]\ndiagnostics=true\nidle_upgrade_ms=750\n")
    path = root / "book.pdf"
    surface = cairo.PDFSurface(str(path), 600, 800)
    ctx = cairo.Context(surface)
    for i in range(8):
        ctx.rectangle(40, 80, 100 + i * 40, 430)
        ctx.fill()
        ctx.show_page()
    surface.finish()
    with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
        t.wait(lambda s: "ReportLabel" in s)
        os.write(t.fd, b"DRAFT_BEFORE")
        t.wait(lambda s: "DRAFT_BEFORE" in s)
        t.tm("set", "-w", "@side_uri", str(path))
        t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
        log = t.sock.parent / "w0/frames.jsonl"

        def side():
            return t.tm("capture-pane", "-pt", "%1")

        def frames():
            if not log.exists():
                return []
            return [json.loads(line) for line in log.read_text().splitlines()]

        t.wait(lambda _: frames() and "1/8" in side())
        assert frames()[-1]["quality"] == "Balanced", side()
        os.write(t.fd, b"\x1b[17~")
        t.wait(
            lambda _: t.tm("display", "-p", "#{pane_id}:#{@preview}").strip() == "%0:1"
        )
        os.write(t.fd, b"\t")
        t.wait(
            lambda _: t.tm("display", "-p", "#{pane_id}:#{@preview}").strip() == "%1:1"
        )
        time.sleep(0.12)
        start = len(frames())
        for _ in range(5):
            os.write(t.fd, b" ")
            time.sleep(0.009)
        t.wait(lambda _: "6/8" in side() and frames()[-1]["quality"] == "Fast")
        t.wait(lambda _: "6/8" in side() and frames()[-1]["quality"] == "Balanced")
        shown = [r for r in frames()[start:] if r["output_bytes"]]
        assert [r["quality"] for r in shown] == ["Fast", "Balanced"], shown
        for label in ("Fast", "Balanced", "HD", "Balanced"):
            os.write(t.fd, b"R")
            t.wait(lambda _: frames()[-1]["quality"] == label)
        os.write(t.fd, b"i")
        t.wait(
            lambda s: (
                "DRAFT_BEFORE" in s
                and t.tm("display", "-p", "#{pane_id}:#{@preview}").strip() == "%0:"
            )
        )
        print(
            "PASS five inputs, one fast frame, one idle upgrade, quality cycle and draft"
        )
