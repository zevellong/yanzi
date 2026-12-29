"""Navigate only the native reader. Never send a query, prompt or reply to the TUI."""

import os
import re
import sys
import time
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from typing import NamedTuple

from yanzi_cli.workspace.scope import MAIN

LAB = Path(__file__).resolve().parent
from yanzi_cli.workspace import control, hints

tm, fmt = control.tm, control.fmt
en = os.getenv("YANZI_LANG") == "en"

# Depending on the client palette Codex draws either an inverse cell or
# a contrasting foreground/background pair. Prompt shading spans many cells.
_READING_CELL = re.compile(
    r"\x1b\[(?:0;)?(?:1;)?(?:[2-6];)*7m|"
    r"\x1b\[38;[25];[\d;]+m\x1b\[48;[25];[\d;]+m[^\x1b](?=\x1b\[|$)"
)
_BOLD = re.compile(r"\x1b\[(?:0;)?1(?:;[2-9])*m")


def transcript_stops(lines, painted):
    """Screen coordinates only, with the composer and footer already removed."""
    cursor, last = None, None
    stops = set()
    in_prompt = False
    for i, (line, styled) in enumerate(zip(lines, painted)):
        if _READING_CELL.search(styled):
            cursor = i
        if not line.strip():
            continue
        if i == 0 and line.startswith("› ") and len(lines) > 1 and lines[1].strip():
            # A pinned question can be followed by the middle of an answer.
            continue
        prompt = line.startswith("› ")
        answer = line.startswith("• ")
        if prompt or answer:
            if last is not None and not in_prompt:
                stops.add(last)
            in_prompt = prompt
            stops.add(i)
        elif not in_prompt and line.startswith("  "):
            heading = re.match(r"^  #{1,6}[ \t]+\S", line) and _BOLD.search(styled)
            table = i + 1 < len(lines) and lines[i + 1].lstrip().startswith("━━")
            bold = (i == 0 or not lines[i - 1].strip()) and re.fullmatch(
                r"(?:\x1b\[[\d;]*m)*  \x1b\[(?:0;)?1m(?:\x1b\[38;[\d;]+m)?"
                r"[^\x1b]{2,}(?:\x1b\[[\d;]*m)* *",
                styled.rstrip(),
            )
            if heading or table or bold:
                stops.add(i)
        last = i
    # Don't turn the clipped last line of a long paragraph into a section.
    if last is not None and not in_prompt and last + 1 < len(lines):
        stops.add(last)
    return cursor, sorted(stops)


class View(NamedTuple):
    lines: list[str]
    row: int | None
    stops: list[int]


def view():
    raw = tm("capturep", "-peN", "-t", MAIN)
    lines = [line.rstrip() for line, _ in hints.parse(raw)]
    box = hints.composer(lines, raw)
    lines = lines[: box.start if box else -1]
    row, stops = transcript_stops(lines, raw.split("\n"))
    return View(lines, row, stops)


def ready(title):
    return (
        fmt("#{E:@transcript}#{E:@selecting}#{pane_active}|#{pane_title}")
        == "101|" + title
    )


def move(title, distance):
    if not ready(title):
        return False
    if distance:
        tm(
            "send-keys",
            "-t",
            MAIN,
            "-N",
            str(abs(distance)),
            "Down" if distance > 0 else "Up",
        )
    return True


def land(title, frame, target):
    if frame.row is not None:
        return move(title, target - frame.row)
    # A wheel scroll can leave the native cursor outside the viewport.
    # Place it in the gutter, never on a link in the text.
    if ready(title):
        tm(
            "send-keys",
            "-t",
            MAIN,
            "-l",
            f"\x1b[<0;1;{target + 1}M\x1b[<0;1;{target + 1}m",
        )
        return True
    return False


def pages(title, frame, direction, *, limit, overlap=5):
    """Overlapping native screens. Keep seeking bounded even on a live stream."""
    deadline = time.monotonic() + limit
    while len(frame.lines) >= 5 and time.monotonic() < deadline:
        yield frame
        if frame.row is None:
            if not land(title, frame, len(frame.lines) // 2):
                break
            time.sleep(0.055)
            frame = view()
            if frame.row is None:
                break
        edge = len(frame.lines) - 2 if direction > 0 else 1
        step = max(1, len(frame.lines) - min(overlap, len(frame.lines) // 2))
        distance = edge - frame.row + direction * step
        if not move(title, distance):
            break
        time.sleep(0.055)
        nxt = view()
        if nxt.row is None:
            break
        if nxt.lines == frame.lines:
            # At an edge the native reader may have moved the cursor only.
            move(title, frame.row - nxt.row)
            break
        frame = nxt


def answer_origin(lines, row, direction):
    """Return the reading anchor and whether to take the nearest answer marker."""
    # A wheel scroll may hide the cursor. Read from the first visible text
    # below the pinned question, rather than the last turn on the screen.
    first = int(lines[0].startswith("› "))
    if row is None:
        row = next((i for i in range(first, len(lines)) if lines[i].strip()), first)
    if lines[row].startswith("› "):
        return row, True
    # When the start has scrolled away, the first bullet found backwards
    # is the final response of this turn. Otherwise cross its real prompt
    # before accepting a bullet, skipping any earlier progress messages.
    clipped = direction < 0 and not any(
        line.startswith(("› ", "• ")) for line in lines[first : row + 1]
    )
    return row, clipped


def navigate(direction, *, sections, center=False):
    title = fmt("#{pane_title}")
    first = view()
    if len(first.lines) < 5:
        return False
    origin = first.row
    if not sections:
        origin, past_prompt = answer_origin(first.lines, origin, direction)
    previous = None
    for frame in pages(title, first, direction, limit=1.4):
        lines, _, stops = frame
        if frame is first and origin is not None:
            start = origin + direction
        else:
            start = len(lines) - 1 if direction < 0 else 0
        if previous:
            # Ignore overlap (including near the first / last page). Ignore
            # the pinned top line when matching, as it changes on scroll.
            older, newer = (lines, previous) if direction < 0 else (previous, lines)
            for length in range(min(len(older), len(newer)) - 1, 1, -1):
                if older[1 - length :] == newer[1:length]:
                    start = len(lines) - length if direction < 0 else length
                    break
        previous = lines
        indices = range(start, -1 if direction < 0 else len(lines), direction)
        for i in indices:
            if sections:
                if i not in stops or (i == 0 and lines[i].startswith("› ")):
                    continue
                if not center:
                    return land(title, frame, i)
            else:
                if i and lines[i].startswith("› "):
                    past_prompt = True
                if not past_prompt or not lines[i].startswith("• "):
                    continue
                # In reverse the nearest bullet is already the last one.
                # Forward, skip visible progress until the next question.
                if direction > 0:
                    for j in range(i + 1, len(lines)):
                        if lines[j].startswith("› "):
                            break
                        if lines[j].startswith("• "):
                            i = j
            return align(title, "center" if center else "answer", frame, i)
    tm(
        "display-message",
        "-d",
        "800",
        "No further match" if en else "未找到更多跳转位置",
    )
    return False


def compact(text):
    # Ignore decorations, indentation, table borders and Markdown link URLs.
    text = re.sub(r"(?m)^ {0,3}(?:`{3,}|~{3,}).*$", "", text)
    text = re.sub(r"\[([^\]\n]+)\]\([^\n)]*\)", r"\1", text)
    return re.sub(r"[\W_]", "", text)


def locate(title, turns, n, detail, fragment=None):
    """Validate a distinctive prefix against local history before moving.
    All comparisons stay in memory. Only navigation keys go to the reader.
    """
    source = turns[n][detail] if fragment is None else fragment
    goal = compact(source)[:32]
    if not goal or not ready(title):
        return False
    # Extend short repeated labels with their local context when possible.
    texts = [compact(t[detail]) for t in turns]
    if fragment is not None:
        at = texts[n].find(goal)
        if at >= 0 and texts[n].count(goal) == 1:
            goal = texts[n][at : at + 32]
    if fragment is None:
        distinct = sum(t.startswith(goal) for t in texts) == 1
    else:
        distinct = sum(t.count(goal) for t in texts) == 1
    if goal not in texts[n] or not distinct:
        return False

    def match(frame):
        rows = [compact(l) for l in frame.lines]
        for i, line in enumerate(frame.lines):
            if fragment is None and not line.startswith("• " if detail else "› "):
                continue
            if not rows[i] or (not detail and i == 0):
                continue
            if "".join(rows[i : i + 12]).startswith(goal):
                return land(title, frame, i)
        return False

    if match(view()):
        return True
    if not ready(title):
        return False
    tm("send-keys", "-t", MAIN, "G")
    time.sleep(0.065)
    for frame in pages(title, view(), -1, limit=2.5, overlap=12):
        if match(frame):
            return True
    return False


def answer_context(lines, row, height):
    """Keep a nearby question intact without scrolling back through tool output."""
    for gap in range(1, min(row, 3) + 1):
        line = lines[row - gap]
        if line.startswith("• "):
            break
        if line.startswith("› "):
            # Row zero may hold the pinned question. A later prompt belongs
            # to the target turn and takes precedence over that old pin.
            if gap == 3 and (row == gap or height < 20):
                # When only padding separates the two, let Codex pin the
                # question instead of displaying two blank lines.
                return 2 if any(s.strip() for s in lines[row - 2 : row]) else 1
            return gap
    return 2


def align(title, where, frame, row):
    """Scroll to an edge and return to the requested line in the new view."""
    if row is None or len(frame.lines) < 4:
        return False
    if frame.row is None:
        if not land(title, frame, row):
            return False
        time.sleep(0.055)
        frame = view()
        if frame.row is None:
            return False
        row = frame.row
    first = int(frame.lines[0].startswith("› "))
    last = len(frame.lines) - 1
    if where == "answer":
        # Codex leaves a non-scrollable spacer above the composer rule.
        if not frame.lines[last].strip():
            last -= 1
        target = answer_context(frame.lines, row, last + 1)
    else:
        target = {"top": first, "bottom": last}.get(where, (first + last) // 2)
    if row == target:
        return land(title, frame, row)
    # Combine the jump and the scroll in one move so the cursor doesn't
    # flash on the answer at the bottom of the old viewport.
    distance = last - target if row > target else first - target
    if not move(title, row - frame.row + distance):
        return False
    time.sleep(0.065)
    after = view()
    if after.row is None:
        return False
    # The first or last screen can clamp movement. Match nearby context
    # before returning, rather than applying a blind inverse at an edge.
    offsets = range(-3, 4)
    def score(i):
        return sum(
            frame.lines[row + j] == after.lines[i + j]
            for j in offsets
            if 0 <= row + j < len(frame.lines) and 0 <= i + j < len(after.lines)
        )
    hits = [i for i, line in enumerate(after.lines) if line == frame.lines[row]]
    if hits:
        dest = max(hits, key=lambda i: (score(i), -abs(i - target)))
        return land(title, after, dest)
    return move(title, -distance)


def ranges(raw):
    """Visible inverse-video spans, in character offsets, without escape codes."""
    for row, line in enumerate(raw.splitlines()):
        inverse, offset, start = False, 0, 0
        for m in hints.SGR.finditer(line):
            end = offset + m.start() - start
            if inverse and end > offset:
                yield row, offset, end
            codes = m[0][2:-1].split(";")
            if codes[0] in ("", "0") or codes == ["27"]:
                inverse = False
            if codes[0] not in ("38", "48") and "7" in codes:
                inverse = True
            start, offset = m.end(), end
        if inverse and len(line.rstrip()) > start:
            yield row, offset, offset + len(line.rstrip()) - start


def remember_selection():
    import json
    tm("set", "-wu", "-t", MAIN, "@LAST_SELECTION")
    raw = tm("capturep", "-pe", "-t", MAIN)
    lines = [line.rstrip() for line, _ in hints.parse(raw)]
    box = hints.composer(lines, raw)
    painted = raw.splitlines()[:box.start if box else -1]
    spans = list(ranges("\n".join(painted)))
    # True-colour terminals paint the active cell with a separate background.
    # It is still part of the inclusive selection.
    for row, line in enumerate(painted):
        for match in _READING_CELL.finditer(line):
            if match[0].startswith("\x1b[38;"):
                col = len(hints.SGR.sub("", line[:match.start()]))
                spans.append((row, col, col+1))
    spans.sort()
    if not spans:
        return
    a, x, _ = spans[0]
    b, _, y = spans[-1]
    # Only keep a signature and coordinates, never the selected content.
    signature = hints.fingerprint(fmt("#{pane_title}"), "\n".join(lines[a:b+1]))
    tm("set", "-w", "-t", MAIN, "@LAST_SELECTION", json.dumps([signature, a, b, x, y-1]))
    return max((lines[r][lo:hi].strip() for r, lo, hi in spans), key=len)[:64]


def restore_selection(title):
    import json
    stored = fmt("#{@LAST_SELECTION}")
    if not stored:
        return False
    signature, a, b, x, y = json.loads(stored)
    frame = view()
    if not (0 <= a <= b < len(frame.lines)) or signature != hints.fingerprint(
        title, "\n".join(frame.lines[a:b+1])
    ) or not ready(title):
        return False
    # A mouse release would write to the clipboard. Recreate the range with
    # movement keys only, leaving the copy decision to the user.
    if frame.row is None or not move(title, a - frame.row):
        return False
    tm("send-keys", "-t", MAIN, "0")
    time.sleep(.055)
    raw = tm("capturep", "-pe", "-t", MAIN).splitlines()
    cursor = _READING_CELL.search(raw[a]) if a < len(raw) else None
    if not cursor or not ready(title):
        return False
    base = len(hints.SGR.sub("", raw[a][:cursor.start()]))
    if x < base:
        return False
    if x > base:
        tm("send-keys", "-t", MAIN, "-N", str(x-base), "Right")
    tm("setenv", "-gu", "YANZI_MOUSE_MARK", ";", "send-keys", "-t", MAIN, "v")
    if not control.await_flag("#{E:@selecting}"):
        return False
    if b > a:
        tm("send-keys", "-t", MAIN, "-N", str(b-a), "Down")
        tm("send-keys", "-t", MAIN, "0")
        x = 2
    if y > x:
        tm("send-keys", "-t", MAIN, "-N", str(y-x), "Right")
    return True


def search_word(title):
    frame = view()
    if frame.row is None:
        return
    raw = tm("capturep", "-pe", "-t", MAIN).splitlines()[frame.row]
    cursor = _READING_CELL.search(raw)
    if not cursor:
        return
    offset = len(hints.SGR.sub("", raw[:cursor.start()]))
    word = next((m[0] for m in re.finditer(r"\w+", frame.lines[frame.row])
                 if m.start() <= offset < m.end()), "")
    if not word or len(word) > 128 or not ready(title):
        return
    tm("send-keys", "-t", MAIN, "/")
    if control.await_flag("#{E:@finding}") and fmt("#{pane_title}") == title:
        # Only a word (no syntax, whitespace or control bytes) reaches Find.
        tm("if-shell", "-t", MAIN, "-F", "#{E:@finding}", f"send-keys -t {MAIN} -l " + word)
        time.sleep(.075)
        tm("if-shell", "-t", MAIN, "-F", "#{E:@finding}", f"send-keys -t {MAIN} Enter")


def command(action):
    if fmt("#{E:@transcript}#{pane_active}") != "11":
        return
    title = fmt("#{pane_title}")
    selecting = fmt("#{E:@selecting}") == "1"
    if action == "remember":
        if selecting:
            remember_selection()
        return
    if action.startswith("repeat."):
        action = action.removeprefix("repeat.")
        count = min(99, int(fmt("#{YANZI_REPEAT}") or "1"))
        tm("setenv", "-gu", "YANZI_REPEAT")
        if action not in control.km.REPEATABLE:
            return
        if action.startswith("history.") and not selecting:
            deadline = time.monotonic() + 3
            for _ in range(count):
                if time.monotonic() >= deadline or not ready(title) or not navigate(
                    1 if action.endswith("next") else -1, sections="section" in action
                ):
                    break
                time.sleep(.055)
        elif action.startswith("move.") or (not selecting and action.startswith("search.")):
            key = control.km.CANONICAL[action]
            token = {"u":"C-u", "d":"C-d"}.get(key, key)
            tm("send-keys", "-N", str(count), "-t", MAIN, token)
        return
    if selecting:
        return
    if action == "selection.restore":
        if not restore_selection(title):
            tm("display", "Selection unavailable" if en else "当前画面无法恢复选区")
    elif action == "search.word":
        search_word(title)
    elif action == "copy.to_end":
        tm("send-keys", "-t", MAIN, "v", "$", "y")
        if control.await_flag("#{E:@selecting}"):
            tm("send-keys", "-t", MAIN, "Escape")
    elif action.startswith("align."):
        where = action.split(".")[1]
        if where in ("top", "center", "bottom"):
            frame = view()
            align(title, where, frame, frame.row)
        else:
            navigate(1 if where.endswith("next") else -1, sections="section" in where, center=True)
