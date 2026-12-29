"""Read the native composer before F12 without loading the popup UI."""

import hashlib
import itertools
import json
import re
import time

from yanzi_cli.workspace.scope import MAIN
from yanzi_cli.workspace.scope import state as window_state

ESCAPE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\]8;[^;\x07\x1b]*;([^\x07\x1b]*)(?:\x07|\x1b\\))"
)


def parse(screen):
    """Keep offsets in characters until all fragments of a label have been joined."""
    uri = ""
    for raw in screen.split("\n"):
        text, spans, start = "", [], 0
        for match in itertools.chain(ESCAPE.finditer(raw), [None]):
            end = match.start() if match else len(raw)
            if uri and start < end:
                if spans and spans[-1][1:] == (len(text), uri):
                    left = spans.pop()[0]
                else:
                    left = len(text)
                spans.append((left, len(text) + end - start, uri))
            text += raw[start:end]
            if match:
                if match[1] is not None:
                    uri = match[1]
                start = match.end()
        yield text, spans


def fingerprint(title, line):
    return hashlib.sha256((title + "\0" + line).encode()).hexdigest()


def remember_files(tm):
    # Codex 0.180 removes file OSC 8 (not web OSC 8) when F12 enters
    # transcript mode. Retain targets only for identical visible lines in
    # this thread. No prompt text, scrollback or session history is saved.
    title, _, raw = tm(
        "display",
        "-p",
        "-t",
        MAIN,
        "#{pane_title}",
        ";",
        "capturep",
        "-peN",
        "-t",
        MAIN,
    ).partition("\n")
    files = {}
    lines = []
    for line, spans in parse(raw):
        line = line.rstrip(" ")
        lines.append(line)
        targets = [[a, b, u] for a, b, u in spans if u.startswith("file://")]
        key = fingerprint(title, line)
        if files.setdefault(key, targets) != targets:
            files[key] = []  # Same visible line, different destinations.
    path = window_state().joinpath("reading-links")
    path.write_text(json.dumps({k: v for k, v in files.items() if v}))
    box = composer(lines, raw)
    if box and box.start and "Back to bottom" not in lines[box.start - 1]:
        return title
    return None


def composer(lines, raw=""):
    """Codex draws either rules or a padded, shaded box around its composer."""
    if raw:
        painted = raw.split("\n")
        # A transcript may contain older lines starting with ›. Only accept a
        # highlighted blank upper margin, the prompt, and an end-of-box reset.
        for top in range(min(len(painted), len(lines)) - 3, -1, -1):
            if lines[top].strip() or not lines[top + 1].startswith("›"):
                continue
            if not re.search(r"\x1b\[[0-9;]*48;[25];", painted[top]):
                continue
            for after in range(max(top + 3, len(lines) - 4), len(lines)):
                if not lines[after - 1].strip() and re.match(
                    r"^(?:\x1b\[[0-9;]*m)*\x1b\[(?:0|49)?m", painted[after]
                ):
                    return range(top, after)

    rules = [i for i, line in enumerate(lines) if line.lstrip().startswith("─" * 8)]
    if len(rules) >= 2:
        top, bottom = rules[-2:]
        if top + 1 < bottom and lines[top + 1].lstrip().startswith(("›", "❯", "> ")):
            return range(top, bottom + 1)
    return range(0)


def bottom_banner(line):
    return bool(re.fullmatch(r"(?:New activity · )?↓ Back to bottom · esc", line.strip()))


def resume_bottom(tm, main, guard, *, reopen=False):
    """Wait for the actual main composer. Never send keys to a menu or Find."""
    ready = (
        "#{&&:" + guard + ",#{==:#{pane_current_command}:#{cursor_flag}:#{pane_in_mode}:"
        "#{E:@finding}:#{E:@native_side}:#{E:@transcript},codex:1:0:0:0:0}}"
    )
    deadline = time.monotonic() + 0.8
    sent = 0
    incomplete = 0
    while time.monotonic() < deadline:
        flags = tm("display", "-p", "-t", main, guard + ready + ":#{cursor_y}")
        state, _, y = flags.partition(":")
        if not state.startswith("1"):
            return False
        if state != "11":
            time.sleep(0.02)
            continue
        raw = tm("capturep", "-peN", "-t", main)
        lines = [s.rstrip() for s, _ in parse(raw)]
        box = composer(lines, raw)
        if not box or not y.isdecimal() or not box.start < int(y) < box.stop - 1:
            # The cursor flag can change before the composer is painted.
            # Give it two more frames without sending anything to unknown UI.
            if incomplete >= 2:
                return False
            incomplete += 1
            time.sleep(0.025)
            continue
        incomplete = 0
        stale = box.start and bottom_banner(lines[box.start - 1])
        if sent and not stale:
            if not reopen:
                return True
            return tm("if-shell", "-t", main, "-F", ready,
                      f"send-keys -t {main} F12 ; display -p ok") == "ok"
        if sent < 2:
            if tm("if-shell", "-t", main, "-F", ready,
                  f"send-keys -t {main} C-End ; display -p ok") != "ok":
                return False
            sent += 1
        # Allow the host to retire its previous frame before checking the banner.
        time.sleep(0.04)
    return False
