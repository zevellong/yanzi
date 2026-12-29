"""Offline component timings and key-to-PTY latency in an isolated real client."""

import argparse
import math
import os
import runpy
import select
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import cairo

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
LAB = fixture["LAB"]
sys.path.insert(0, str(LAB.parents[1]))


def documents(root, pages):
    path = root / "pages.pdf"
    surface = cairo.PDFSurface(str(path), 600, 800)
    ctx = cairo.Context(surface)
    for n in range(pages):
        for i in range(45):
            ctx.move_to(30, 40 + 16 * i)
            ctx.show_text(
                f"Page {n + 1} / result {i}     alpha    123456.789    beta    9876.54321"
            )
        ctx.show_page()
    surface.finish()
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 3840, 2160)
    ctx = cairo.Context(surface)
    ctx.set_source_rgb(1, 1, 1)
    ctx.paint()
    ctx.set_source_rgb(0.1, 0.35, 0.65)
    for i in range(120):
        ctx.arc(i * 32, 1080, 900, 0, math.tau)
        ctx.stroke()
    surface.write_to_png(str(root / "large.png"))


def measure(label, operation, samples):
    start = time.perf_counter()
    operation()
    samples[label].append((time.perf_counter() - start) * 1000)


def report(samples):
    for label, times in samples.items():
        data = sorted(times[1:])  # one warmup
        p95 = data[math.ceil(0.95 * len(data)) - 1]
        print(f"{label:31} {statistics.median(data):8.1f} {p95:8.1f}", flush=True)
    samples.clear()


def components(root, env, count):
    from yanzi_cli.preview.side_view import Viewer, graphics

    graphics.sixel = False

    samples = defaultdict(list)
    for label, args in [
        ("python -IB", ["-c", "pass"]),
        ("--version", [LAB / "yanzi", "--version"]),
        *[
            (
                name + " startup + imports",
                ["-c", "import runpy,sys; runpy.run_path(sys.argv[1])", LAB / name],
            )
            for name in ("control.py", "hints.py")
        ],
    ]:
        for _ in range(count):
            measure(
                label,
                lambda: subprocess.run(
                    [sys.executable, "-IB", *args],
                    env=env,
                    cwd=root,
                    check=True,
                    stdout=subprocess.DEVNULL,
                ),
                samples,
            )
    report(samples)
    for ext, body in (
        ("py", "def hello(): return 'Hello'\n"),
        ("csv", "abc,12,3.45,hello\n"),
    ):
        path = root / f"bench.{ext}"
        path.write_text(body * 100)

        def layout():
            view = Viewer(path, root)
            view.width, view.height = 70, 32
            view.lines()
            assert view.rows

        for _ in range(count):
            measure(ext + " 100 rows layout", layout, samples)
    view = Viewer(root / "pages.pdf", root)
    for n in range(count):
        view.page = n
        measure("PDF raster (Poppler)", view.picture, samples)

    def cold_frame(path):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            first = Viewer(path, tmp)
            first.width, first.height = 70, 32
            first.render_image()

    for path in ("large.png", "pages.pdf"):
        for _ in range(count):
            measure(path + " first frame", lambda: cold_frame(root / path), samples)
    image = Viewer(root / "large.png", root)
    image.width, image.height = 70, 32
    image.viewport.level = 2
    image.render_image()
    image.viewport.level = 3
    for n in range(count):
        image.viewport.x = n / count
        measure("4K pan (symbols frame)", image.render_image, samples)
    report(samples)


def interactive(root, env, sid, count):
    from yanzi_cli.workspace import hub
    from yanzi_cli.workspace.launch import Launch

    samples = defaultdict(list)
    with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
        t.wait(lambda screen: "ReportLabel" in screen)

        def press(data, token):
            os.write(t.fd, data)
            deadline = time.monotonic() + 5
            buf = b""
            while time.monotonic() < deadline:
                if select.select([t.fd], [], [], 0.1)[0]:
                    buf = (buf + os.read(t.fd, 65536))[-131072:]
                    if token in buf:
                        return
            raise TimeoutError((data, token, buf[:200], buf[-350:]))

        for _ in range(count):
            measure(
                "tmux display", lambda: t.tm("display", "-p", "#{pane_id}"), samples
            )
            measure("F6 to PREVIEW", lambda: press(b"\x1b[17~", b"PREVIEW"), samples)
            measure("i to INSERT", lambda: press(b"i", b"INSERT"), samples)
        report(samples)
        press(b"\x1b[17~", b"PREVIEW")
        time.sleep(0.15)
        for key, label in ((b"f", b"yanzi f"), (b"A", b"Esc Back")):
            for _ in range(count):
                t.read()
                measure(key.decode() + " to popup", lambda: press(key, label), samples)
                time.sleep(0.15)
                t.read()
                press(b"\x1b", b"PREVIEW")
                time.sleep(0.28)
        report(samples)
        spec = Launch("agy", ["sleep", "90"])
        wid, pane = t.tm(
            "new-window", "-dP", "-F", "#{window_id} #{pane_id}", "--", *spec.command
        ).split()
        try:
            hub.register(t.sock.parent, spec, wid, pane)
            t.tm("set", "-wt", wid, "@preview", "1")

            def switch(key, target):
                os.write(t.fd, key)
                deadline = time.monotonic() + 3
                while t.tm("display", "-p", "#{@main_pane}").strip() != target:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            (
                                key,
                                target,
                                t.tm(
                                    "list-windows",
                                    "-F",
                                    "#{window_active} #{@main_pane} #{@preview} #{pane_id}",
                                ),
                                t.buf[-150:],
                            )
                        )
                    if select.select([t.fd], [], [], 0.003)[0]:
                        t.buf = os.read(t.fd, 65536)

            for _ in range(count):
                t.read()
                measure("> to active pane", lambda: switch(b">", pane), samples)
                t.read()
                measure("< to active pane", lambda: switch(b"<", "%0"), samples)
            report(samples)
        finally:
            t.tm("kill-window", "-t", wid)

        def open_file(name, token):
            t.tm("set", "-w", "@side_uri", str(root / name))
            t.tm("run-shell", 'exec "$YANZI_PYTHON" -I "$YANZI/open.py"')
            t.wait(lambda _: token in t.tm("capturep", "-p"))
            t.read()

        def next_page(token):
            os.write(t.fd, b" ")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if select.select([t.fd], [], [], 0.01)[0]:
                    os.read(t.fd, 65536)
                if token in t.tm("capturep", "-p").rstrip().split("\n")[-1]:
                    return
            raise TimeoutError(token)

        open_file("pages.pdf", f"1/{count + 1}")
        for n in range(count):
            time.sleep(0.45)
            t.read()
            measure(
                "PDF Space after 450ms idle",
                lambda: next_page(f"{n + 2}/{count + 1}"),
                samples,
            )
        report(samples)


def frame_costs(root, count):
    """Compare identical visible areas, excluding transport and client drawing."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from yanzi_cli.preview import quality, side_view

    print("mode     quality  document   total ms  encode ms  payload bytes")
    layer = SimpleNamespace(image_id=1, geometry=lambda *_: (4, 2, 12, 24))
    for mode in ("sixel", "symbols", "kitty"):
        channel = SimpleNamespace(layer=layer) if mode == "kitty" else None
        with patch.object(side_view, "CHANNEL", channel), patch.object(
            side_view.graphics, "sixel", mode == "sixel"
        ), patch.object(side_view.graphics, "cell", (12, 24)):
            for name in quality.PROFILES:
                for path in ("large.png", "pages.pdf"):
                    results = []
                    for _ in range(count):
                        v = side_view.Viewer(root / path, root)
                        v.width, v.height = 147, 58
                        v.quality.configure({"quality": name, "diagnostics": True})
                        v.render_image()
                        if v.metrics["mode"].lower() != mode:
                            raise RuntimeError(f"Expected {mode}, check Chafa and Poppler")
                        results.append(v.metrics)
                    total, enc, size = (
                        statistics.median(r[k] for r in results[1:])
                        for k in ("render_ms", "encode_ms", "payload_bytes")
                    )
                    print(f"{mode:8} {name:8} {path:10} {total:8.1f} {enc:10.1f} {size:14.0f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--frames", action="store_true", help="Offline 4K PNG and PDF frame timings and payload sizes")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("need at least one round")

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, LC_MESSAGES="C")
        count = args.rounds + 1
        documents(root, count + 1)
        if args.frames:
            frame_costs(root, count)
            return
        print(f"{'ms, excluding warmup':31}   median      p95")
        components(root, env, count)
        interactive(root, env, sid, count)


if __name__ == "__main__":
    main()
