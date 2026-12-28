"""Sample real Konsole pixels while the left Codex pane receives input and wheel events."""

import os
import re
import runpy
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageChops, ImageGrab, features

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
WIDTH, HEIGHT = 1360, 800


def wait(probe, description):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.05)
    raise TimeoutError(description)


def exercise(mode):
    # This function runs under a new Xvfb, never on the user's display.
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = runpy.run_path(str(Path(__file__).with_name("check.py")))["fixture"](root)
        history = next(root.rglob("*.jsonl"))
        lines = r"\n".join(f"logrow{i:03d}" for i in range(200))
        history.write_text(
            history.read_text().replace(
                "- [ReportLabel]", lines + r"\n\n- [ReportLabel]"
            )
        )
        runtime = root / "runtime"
        runtime.mkdir(mode=0o700)
        env.update(
            TMPDIR=d,
            TMUX_TMPDIR=d,
            XDG_RUNTIME_DIR=str(runtime),
            DISPLAY=os.environ["DISPLAY"],
            XAUTHORITY=os.environ["XAUTHORITY"],
            QT_QPA_PLATFORM="xcb",
            DBUS_SESSION_BUS_ADDRESS=f"unix:path={d}/no-bus",
            YANZI_IMAGE=mode,
        )
        # A user-installed Chafa launcher may locate its libraries relative to
        # HOME. Only the image encoder gets that path, never the Codex process.
        if encoder := shutil.which("chafa"):
            wrapper = root / "chafa"
            command = shlex.join(["/usr/bin/env", f"HOME={Path.home()}", encoder])
            wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
            wrapper.chmod(0o700)
            env["PATH"] = d + ":" + env["PATH"]

        def command(*args):
            return sp.check_output(
                args, env=env, cwd=root, text=True, timeout=5
            ).strip()

        with sp.Popen(
            [
                "konsole",
                "--separate",
                "--builtin-profile",
                "--hide-menubar",
                "--hide-tabbar",
                "--notransparency",
                "-e",
                LAB / "yanzi",
                "--no-daemon",
                "resume",
                sid,
            ],
            env=env,
            cwd=root,
        ) as terminal:
            try:
                window = command(
                    "xdotool",
                    "search",
                    "--sync",
                    "--onlyvisible",
                    "--pid",
                    str(terminal.pid),
                ).splitlines()[0]
                command(
                    "xdotool",
                    "windowmove",
                    window,
                    "0",
                    "0",
                    "windowsize",
                    window,
                    str(WIDTH),
                    str(HEIGHT),
                    "windowfocus",
                    window,
                    "mousemove",
                    "120",
                    "250",
                )
                sock = wait(
                    lambda: next(runtime.glob("yanzi/yanzi-*/mux"), None), "private tmux socket"
                )

                def tm(*args):
                    return command("tmux", "-S", sock, *args)

                def left():
                    return tm("capturep", "-p", "-t", "%0")

                def first_row():
                    match = re.search(r"logrow(\d+)", left())
                    assert match, "scroll fixture is not visible"
                    return int(match[1])

                wait(lambda: "PNGLabel" in left(), "offline Codex transcript")
                tm("set", "-w", "@side_uri", str(root / "plot.png"))
                tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/open.py"')
                wait(lambda: "PNG ·" in tm("capturep", "-p", "-t", "%1"), "PNG preview")
                footer = tm("capturep", "-p", "-t", "%1").splitlines()[-1]
                expected = {"sixel":"Sixel", "kitty":"Kitty", "symbols":"字符"}.get(mode)
                if expected is None:
                    expected = "Kitty" if "Kitty" in footer else "Sixel"
                assert expected in footer, f"expected {expected}, got {footer}"
                tm("select-pane", "-t", "%0")
                time.sleep(0.5)

                # The built-in profile fills the private display. Exclude the
                # split border, scrollbar and status line; include the tab row.
                def frame():
                    return ImageGrab.grab(
                        bbox=(830, 0, WIDTH - 40, HEIGHT - 80), xdisplay=env["DISPLAY"]
                    )

                reference = frame()
                colors = reference.getcolors(reference.width * reference.height)
                white = sum(n for n, (r, g, b) in colors if min(r, g, b) > 235)
                blue = sum(
                    n
                    for n, (r, g, b) in colors
                    if b > 140 and b > g + 35 and g > r + 25
                )
                assert white > 10000 and blue > 1000, (
                    "missing white page or blue circle before input"
                )

                def sample(phase, *args, grab=frame, original=reference):
                    baseline = original.tobytes()
                    count = changed = 0
                    first_change = None
                    start = time.monotonic()
                    with sp.Popen(["xdotool", *args], env=env, cwd=root) as action:
                        settle = None
                        while settle is None or time.monotonic() < settle:
                            if settle is None and action.poll() is not None:
                                settle = time.monotonic() + 0.3
                            image = grab()
                            count += 1
                            if image.tobytes() != baseline:
                                changed += 1
                                if first_change is None:
                                    first_change = ImageChops.difference(
                                        original, image
                                    ).getbbox()
                            time.sleep(0.005)
                        assert action.returncode == 0
                    fps = count / (time.monotonic() - start)
                    print(
                        f"{expected} {phase}: {changed}/{count} changed, {fps:.0f} samples/s",
                        flush=True,
                    )
                    assert changed == 0, (phase, "unexpected pixel change", first_change)
                    assert fps >= 30, "sampling too slow to check transient changes"

                draft = "KEEP_DRAFT_" + "preview-stability-" * 7 + "END"
                sample("type", "type", "--delay", "30", draft)
                assert draft in "".join(left().split()), (
                    "draft did not reach the left composer"
                )
                before = first_row()
                sample("up", "click", "--repeat", "24", "--delay", "40", "4")
                above = first_row()
                assert above < before, (before, above, "wheel did not scroll up")
                sample("down", "click", "--repeat", "24", "--delay", "40", "5")
                assert first_row() > above, "wheel did not scroll down"
                assert draft in "".join(left().split()), "scrolling altered the draft"
                print(
                    "PASS",
                    expected,
                    "Side remains stationary during typing and scrolling",
                )

                # Watch the plain log lines *during* f startup, not just after
                # the popup settles. A blank first frame otherwise goes unnoticed.
                command("xdotool", "key", "F6")
                wait(lambda: "v mark" in left() and "ReportLabel" in left(), "Preview")
                time.sleep(0.3)

                def log_rows():
                    return ImageGrab.grab(bbox=(5, 30, 250, 220), xdisplay=env["DISPLAY"])

                logs = log_rows()
                assert len(logs.getcolors(logs.width * logs.height)) > 5
                for _ in range(3):
                    sample("f", "key", "f", grab=log_rows, original=logs)
                    badge = ImageGrab.grab(bbox=(0, 0, 700, 710), xdisplay=env["DISPLAY"])
                    assert any(r > 220 and g > 185 and b < 50 for _, (r, g, b) in
                               badge.getcolors(badge.width * badge.height)), "no badges"
                    assert frame().tobytes() == reference.tobytes(), "f disturbed Side"
                    sample("Esc", "key", "Escape", grab=log_rows, original=logs)
                if expected == "Kitty":
                    def blue_pixels():
                        area = frame()
                        return sum(n for n, (r,g,b) in area.getcolors(area.width * area.height)
                                   if b > 140 and b > g + 35 and g > r + 25)

                    def key(name):
                        command("xdotool","key",name)
                        time.sleep(.45)

                    key("shift+a")
                    assert blue_pixels() < 1000, "image leaked over manager"
                    key("Escape")
                    wait(lambda: blue_pixels() > 1000, "manager close restores Kitty")
                    key("shift+f")
                    assert blue_pixels() < 1000, "image leaked over fullscreen Output"
                    key("Escape")
                    wait(lambda: blue_pixels() > 1000, "restore split")
                    key("Tab")
                    key("plus")
                    wait(lambda: "1.5×" in tm("capturep","-pt","%1"), "zoom in")
                    key("0")
                    assert blue_pixels() > 1000
                    key("q")
                    assert blue_pixels() < 1000, "image leaked after hide"
                    tm("set", "-w", "@side_uri", str(root / "plot.png"))
                    tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/open.py"')
                    wait(lambda: blue_pixels() > 1000, "image after hide")
                    key("Tab")
                    api = runpy.run_path(str(LAB / "hub.py"))
                    spec = runpy.run_path(str(LAB / "launch.py"))["Launch"]("agy", ["sleep", "90"])
                    wid, pane = tm("new-window", "-dP", "-F", "#{window_id} #{pane_id}", "--", *spec.command).split()
                    try:
                        api["register"](sock.parent, spec, wid, pane)
                        key("greater")
                        wait(lambda: tm("display", "-p", "#{@main_pane}") == pane, "other agent")
                        assert blue_pixels() < 1000, "image leaked into another agent"
                        key("less")
                        wait(lambda: blue_pixels() > 1000, "image after switching agents")
                    finally:
                        tm("kill-window", "-t", wid)
                    print("PASS Kitty manager, fullscreen, zoom, hide and agent switch")
                # Click the actual Konsole grid, including the continuation of
                # a wrapped draft. A scroll in the other pane must not focus it.
                def focus():
                    return tm("display", "-p", "#{pane_id}:#{@preview}")

                def click_at(x, needle, expected_focus):
                    rows = sp.check_output(
                        ["tmux", "-S", sock, "capturep", "-p", "-t", "%0"],
                        env=env, text=True, timeout=3,
                    ).splitlines()
                    row = next(i for i, line in enumerate(rows) if needle in line)
                    cell_h = int(tm("display", "-p", "#{client_cell_height}"))
                    height = int(tm("display", "-p", "#{client_height}"))
                    y = HEIGHT - 7 - round((height - row - .5) * cell_h)
                    command("xdotool", "mousemove", str(x), str(y), "click", "1")
                    wait(lambda: focus() == expected_focus, f"{needle} → {expected_focus}")
                    assert draft in "".join(left().split())

                click_at(100, "END", "%0:")
                command("xdotool", "mousemove", "980", "230", "click", "4")
                time.sleep(.2)
                assert focus() == "%0:"
                click_at(980, "logrow", "%1:1")
                click_at(90, "logrow", "%0:1")
                click_at(100, "KEEP_DRAFT", "%0:")
                click_at(100, "logrow", "%0:1")
                click_at(980, "logrow", "%1:1")
                click_at(100, "END", "%0:")
                print("PASS Konsole mouse focus, wrapped draft and wheel", expected)

                def drag_text(pane, label, count):
                    rows = sp.check_output(
                        ["tmux", "-S", sock, "capturep", "-p", "-t", pane],
                        env=env, text=True, timeout=3,
                    ).splitlines()
                    row = next(i for i, text in enumerate(rows) if label in text)
                    off, w, h, n = map(int, tm(
                        "display", "-p", "-t", pane,
                        "#{pane_left} #{client_cell_width} #{client_cell_height} #{client_height}",
                    ).split())
                    x = round((off + rows[row].index(label) + .5) * w) + 2
                    y = HEIGHT - 7 - round((n - row - .5) * h)
                    command("xdotool", "mousemove", str(x), str(y), "mousedown", "1",
                            "sleep", ".12", "mousemove", str(x + w * (count if pane == "%0" else count - 1)), str(y),
                            "sleep", ".15", "mouseup", "1")
                    time.sleep(.25)
                    got = tm("show-buffer")
                    assert got == label[:count], (pane, got)

                click_at(90, "logrow", "%0:1")
                # Start inside the rendered link. Its first cell can map
                # to the Markdown list marker in the native transcript.
                drag_text("%0", "eportLabel", 6)
                assert "plot.png" in tm("capturep", "-p", "-t", "%1")
                tm("set", "-w", "@side_uri", str(root / "report.md"))
                tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/open.py"')
                wait(lambda: "PROBE_OK" in tm("capturep", "-p", "-t", "%1"), "Side text")
                drag_text("%1", "PROBE_OK", 5)
                click_at(100, "END", "%0:")
                print("PASS Konsole drag across link and Side text", expected)
            finally:
                for sock in runtime.glob("yanzi/yanzi-*/mux"):
                    sp.run(
                        ["tmux", "-S", sock, "kill-server"],
                        env=env,
                        timeout=3,
                        check=False,
                    )
                if terminal.poll() is None:
                    terminal.terminate()


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable assertions")
    modes = sys.argv[1:] or ["auto", "sixel", "symbols"]
    if not set(modes) <= {"auto", "kitty", "sixel", "symbols"}:
        sys.exit("Usage: check_image_stability.py [auto|kitty|sixel|symbols]")
    required = ["xvfb-run", "Xvfb", "xauth", "xdotool", "konsole", "tmux"]
    if "auto" in modes:
        required.append("chafa")
    missing = [name for name in required if not shutil.which(name)]
    if missing or not features.check_feature("xcb"):
        sys.exit(f"Requires Pillow with XCB and these missing tools: {missing}")
    for mode in modes:
        sp.run(
            [
                "xvfb-run",
                "-a",
                "-s",
                f"-screen 0 {WIDTH}x{HEIGHT}x24 -nolisten tcp",
                sys.executable,
                "-IB",
                "-c",
                'import runpy, sys; runpy.run_path(sys.argv[1])["exercise"](sys.argv[2])',
                str(Path(__file__).resolve()),
                mode,
            ],
            check=True,
            timeout=60,
        )
