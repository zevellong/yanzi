"""One Preview picker over visible Output and Side. Recheck before opening."""

import fcntl
import hashlib
import itertools
import json
import os
import re
import secrets
import select
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rich.cells import cell_len, set_cell_size

from yanzi_cli.workspace.scope import MAIN
from yanzi_cli.workspace.scope import state as window_state

LAB = Path(__file__).resolve().parent
from yanzi_cli.workspace import open as opener

tm = opener.tm
tr = opener.tr
web = opener.web
ESCAPE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\]8;[^;\x07\x1b]*;([^\x07\x1b]*)(?:\x07|\x1b\\))"
)
BARE = re.compile(r"(?<!\S)(?:https?://|/[^/\s]+/)[^\s]*", re.IGNORECASE)
LINE_REF = re.compile(
    r"(?<![^\s(\[\{<\"'`，。；：（【])"
    r"([^\s()\[\]{}<>\"'`，。；：（）【】]+?(?::\d+(?::\d+)?|#L?\d+(?:-L?\d+)?))"
    r"(?=[\s)\]\}>\"'`.,;，。；：）】]|$)"
)
LETTERS = "ASDFGHJKLQWERTYUIOPZXCVBNM"
SGR = re.compile(r"\x1b\[[0-9;:]*m")
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def target_text(uri):
    if web.valid_url(uri):
        return uri
    path, line = opener.local_target(uri)
    return f"{path}:{line}" if line is not None else str(path)


def styled(raw, client_links=False):
    # Keep the original SGR. Only rebuild validated web links on SSH clients;
    # no other OSC instructions, cursor moves or modes are replayed.
    def keep(match):
        if SGR.fullmatch(match[0]):
            return match[0]
        uri = match[1]
        if client_links and uri is not None and (not uri or web.valid_url(uri)):
            return f"\033]8;;{uri}\033\\"
        return ""

    return ESCAPE.sub(keep, raw)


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


def remember_files():
    # Codex 0.180 removes file OSC 8 (not web OSC 8) when F12 enters
    # transcript mode. Retain targets only for identical visible lines in
    # this thread. No prompt text, scrollback or session history is saved.
    title = tm("display", "-p", "-t", MAIN, "#{pane_title}")
    files = {}
    raw = tm("capturep", "-peN", "-t", MAIN)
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


def valid(uri):
    if web.valid_url(uri):
        return True
    try:
        path, _ = opener.local_target(uri)
        return not path.is_symlink()
    except (ValueError, OSError):
        return False


def targets(rows, width, title, saved, base=None):
    from yanzi_cli.preview import targets as path_targets

    for y, (line, spans) in enumerate(rows):
        occupied = list(spans)
        for a, b, uri in saved.get(fingerprint(title, line), []):
            if not any(i < b and a < j for i, j, _ in spans):
                occupied.append((a, b, uri))
        for m in BARE.finditer(line):
            if m.end() == len(line) and cell_len(line) >= width:
                continue  # a wrapped address is not a safe partial target
            if not any(i < m.end() and m.start() < j for i, j, _ in occupied):
                occupied.append((*m.span(), m[0]))
        for m in LINE_REF.finditer(line):
            raw = m[1]
            if raw.lower().startswith(("http://", "https://")):
                continue
            if m.end(1) == len(line) and cell_len(line) >= width:
                continue
            if any(i < m.end(1) and m.start(1) < j for i, j, _ in occupied):
                continue
            stem, _ = path_targets.split_line_suffix(raw)
            if "/" not in stem and "." not in stem:
                continue
            resolved = path_targets.normal(raw, base)
            if isinstance(resolved, path_targets.FileTarget):
                occupied.append((m.start(1), m.end(1), str(resolved)))
        for a, b, uri in sorted(occupied):
            if line[a:b].strip() and valid(uri):
                yield y, cell_len(line[:a]), uri, line[a:b]


class Hints:
    """Prefix-free labels, retained across scrolls for the lifetime of one hint session."""

    def __init__(self, links, side=(), side_first=False, *, triggers=("f",), action="link.hints"):
        # No trigger letter can be part of a code, even after a prefix.
        reserved = {key.upper() for key in triggers}
        self.letters = [letter for letter in LETTERS if letter not in reserved]
        if len(self.letters) < 2:
            raise ValueError("Too few letters for link hints")
        # Unused labels first, then the least recently visible. Never retain
        # more identities than the label pool, even on a very long transcript.
        self.owners = dict.fromkeys(self.letters)
        self.marker = "yanzi " + (", ".join(triggers) or "Links") + " · "
        if web.client_web():
            # The Tabby client reads the fixed marker followed by the actual keys.
            self.marker = "yanzi F · "
            if list(triggers) != ["F"]:
                self.marker += "[" + ",".join(triggers) + "] "
        self.action = action
        self.selected = {}
        self.file_targets = {}
        self.reset(links, side, side_first)

    def reset(self, links, side=(), side_first=False):
        if self.action == "link.multi":
            self.file_targets.clear()
            for _, _, uri, _ in itertools.chain(links, side):
                if not web.valid_url(uri):
                    try:
                        path = target_text(uri)
                        if Path(path).is_file():
                            self.file_targets[uri] = path
                    except (ValueError, OSError):
                        pass
            links = [hit for hit in links if hit[2] in self.file_targets]
            side = [hit for hit in side if hit[2] in self.file_targets]
        output, viewer, seen = {}, {}, {}
        for hit in links:
            # Coordinates change on scroll. Distinct host labels may repeat.
            key = hit[2:]
            occurrence = seen.get(key, 0)
            seen[key] = occurrence + 1
            output[key, occurrence] = [hit]
        for hit in side:
            # Side supplies the same logical target for every wrapped fragment.
            # Keep it distinct from a link to that very file in Output.
            viewer.setdefault(hit[2], []).append(hit)
        groups = viewer | output if side_first else output | viewer

        # Split only as many short labels as necessary, never A alongside AA.
        while len(self.owners) < len(groups):
            stem = min(self.owners, key=lambda k: (len(k), self.owners[k] in groups))
            del self.owners[stem]
            self.owners.update(dict.fromkeys(stem + c for c in self.letters))

        kept = {owner: code for code, owner in self.owners.items() if owner in groups}
        free = [code for code, owner in self.owners.items() if owner not in groups]
        needed = len(groups) - len(kept)
        # Give the focused region first choice of short codes. Within a
        # single region keep the customary AA, AS, S, D, ... ordering.
        fresh = iter(sorted(free[:needed], key=len, reverse=not (output and viewer)))
        self.items = {}
        for identity, hits in groups.items():
            code = kept.get(identity) or next(fresh)
            del self.owners[code]
            self.owners[code] = identity
            self.items[code] = hits
        self.badges = {}
        self.prefix = ""

    @property
    def tip(self):
        if self.action == "link.copy":
            return "yanzi yf · " + tr("复制目标") + " · Esc"
        if self.action == "link.multi":
            return "yanzi gF · " + tr("多选文件") + f" {len(self.selected)} · Enter / Esc"
        status = "输入字母 · Esc 取消" if self.items else "当前画面没有可选链接"
        return self.marker + tr(status)

    def matches(self):
        return (
            (code, hits)
            for code, hits in self.items.items()
            if code.startswith(self.prefix)
        )

    def marks(self, width, lines, left=0):
        for label, hits in self.matches():
            row, col, target, _ = hits[0]
            if not left <= col < left + width or len(label) > width:
                continue
            # Prefer whitespace, including the gap before a parenthesized URL.
            if col > left:
                before = set_cell_size(lines[row], col - left).rstrip("(（[<")
                if before.endswith(" " * len(label)):
                    col = left + cell_len(before) - len(label)
            col = min(col, left + width - len(label))
            for x in range(col, col + len(label)):
                self.badges[row, x] = target
            # Write only our own escapes. In SSH the highlighted web label
            # itself is a client hyperlink, never a server-side browser action.
            colour = 78 if self.file_targets.get(target) in self.selected else 220
            text = f"\033[1;30;48;5;{colour}m{label}\033[0m"
            if (
                isinstance(target, str)
                and self.action == "link.hints"
                and web.client_web()
                and web.valid_url(target)
            ):
                text = f"\033]8;;{target}\033\\{text}\033]8;;\033\\"
            yield f"\033[{row + 1};{col + 1}H{text}"

    def click(self, x, y):
        if (y - 1, x - 1) in self.badges:
            return self.badges[y - 1, x - 1]
        for _, hits in self.matches():
            for row, col, target, text in hits:
                if y - 1 == row and col <= x - 1 < col + cell_len(text):
                    return target
        return None

    def key(self, key):
        if match := MOUSE.fullmatch(key):
            if match[4] == b"M" and match[1] in (b"0", b"16"):
                target = self.click(int(match[2]), int(match[3]))
                return target is not None, target
            return False, None
        self.badges.clear()
        if key in (b"\x7f", b"\x08"):
            self.prefix = self.prefix[:-1]
            return False, None
        if not re.fullmatch(rb"[a-zA-Z]", key):
            return True, None
        self.prefix += key.decode().upper()
        if self.prefix in self.items:
            return True, self.items[self.prefix][0][2]
        return not any(k.startswith(self.prefix) for k in self.items), None


def side_request(tabs, msg):
    """Run on Side's event loop. No filenames, commands or click actions in requests."""
    request = re.fullmatch(
        rb"hints (h[0-9a-f]{8}) ((?:\033\[<6[45];\d{1,5};\d{1,5}M)*)", msg
    )
    if not request:
        return
    reply = window_state().joinpath(request[1].decode())
    try:
        v = tabs.current
        data = None
        # A browser's temporary preview uses character cells. Never paint a
        # popup over a raster document, a monitor or a parked viewer.
        if (v.text or v.browsing) and not v.monitor and not tabs.channel.hidden:
            for event in MOUSE.finditer(request[2]):
                v.navigation(event[0])
            if v.dirty:
                v.draw()
            # FileTarget is a named tuple. JSON would encode it as a list
            # before default=str could turn it into a file URI with #L.
            data = (id(v), [(y, x, str(target), text)
                            for y, x, target, text in v.visible_links()])
        tabs.channel.inbox.sendto(json.dumps(data).encode(), str(reply))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        # The popup may have closed or the document may have disappeared.
        return


def side_links(wheels):
    state = window_state()
    reply = state / ("h" + secrets.token_hex(4))
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(1)
        client.bind(str(reply))
        try:
            # Connected datagrams only accept replies from this private Side.
            client.connect(str(state / "side"))
            client.send(f"hints {reply.name} {wheels}".encode())
            return json.loads(client.recv(1 << 18))
        finally:
            reply.unlink(missing_ok=True)


@dataclass
class Pane:
    name: str
    left: int
    width: int
    height: int
    active: bool
    mode: str
    scroll: int

    def wheels(self, events):
        events = [
            (b, x - self.left, y)
            for b, x, y in events
            if self.left < x <= self.left + self.width and 0 < y <= self.height
        ]
        data = "".join(f"\033[<{b};{x};{y}M" for b, x, y in events)
        if self.name != MAIN:
            return side_links(data)
        # Never inject raw mouse bytes into a shell or a non-mouse host.
        if self.mode == "copy-mode":
            for button, group in itertools.groupby(events, key=lambda hit: hit[0]):
                tm(
                    "send-keys",
                    "-t",
                    MAIN,
                    "-X",
                    "-N",
                    str(5 * len(list(group))),
                    "scroll-up" if button == 64 else "scroll-down",
                )
        elif self.mode == "mouse" and data:
            tm("send-keys", "-t", MAIN, "-l", data)
            time.sleep(0.025)  # Native transcript repaints asynchronously.


def panes(*, insert=False):
    state = tm(
        "list-panes",
        "-F",
        "#{pane_id} #{pane_left} #{pane_width} #{pane_height} #{pane_active} "
        "#{window_zoomed_flag} #{?@preview,1,0} #{?@viewer,1,0} "
        "#{?pane_in_mode,#{pane_mode},#{?#{&&:#{mouse_any_flag},#{mouse_sgr_flag}},mouse,none}} "
        "#{?scroll_position,#{scroll_position},0}",
    )
    for line in state.splitlines():
        name, x, w, h, active, zoom, preview, viewer, mode, offset = line.split()
        if (preview != "1" and not insert) or (zoom == "1" and active != "1"):
            continue
        if name == MAIN or viewer == "1":
            yield Pane(name, int(x), int(w), int(h), active == "1", mode, int(offset))


@dataclass
class Screen:
    pane: Pane
    state: object
    lines: list
    raw: str
    links: list
    body_end: int


def capture(pane):
    # -N keeps spaces carrying background colour; exclude padding from lookup.
    raw = tm(
        "capturep", "-peNM" if pane.mode == "copy-mode" else "-peN", "-t", pane.name
    )
    rows = [(line.rstrip(" "), spans) for line, spans in parse(raw)][: pane.height]
    return raw, rows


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


def chat_target(rows, row, col, raw=None, *, activate=False):
    """Hit-test the visible native chat, never infer its URLs from the main thread."""
    if not 0 < row < len(rows):
        return None
    header = rows[0][0]
    # Long main answers can occupy the first row too. A real divider
    # continues at the same cell across the rows below the chat tabs.
    def dividers(line):
        return {cell_len(line[:m.start()]) for m in re.finditer("│", line)}

    split = max(set.intersection(*(dividers(line) for line, _ in rows[:3])), default=None)
    right = split is not None and col > split
    width = cell_len(header)
    start = split + 1 if right else 0
    end = width if right or split is None else split
    if not start <= col < end:
        return None

    # Work in terminal cells, then translate each row back to string offsets.
    # Chinese characters in the left answer must not shift a right-hand link.
    def bounds(line):
        left = len(set_cell_size(line, start)) if start else 0
        right = len(set_cell_size(line, end)) if end < width else len(line)
        return left, right

    # Each composer may be shaded or ruled, and they can differ in height.
    # The last prompt in this column bounds its transcript, even when empty.
    for y in range(len(rows) - 1, row, -1):
        line = rows[y][0]
        left, right_edge = bounds(line)
        if line[left:right_edge].startswith(("›", "❯", "> ")):
            break
    else:
        return None
    line, links = rows[row]
    left, right_edge = bounds(line)
    spans = [
        (a - left, b - left, uri) for a, b, uri in links
        if left <= a < b <= right_edge
    ]
    visible = line[left:right_edge].rstrip()
    for _, x, uri, text in targets([(visible, spans)], end - start, "", {}):
        if x <= col - start < x + cell_len(text):
            return uri

    # Codex drops OSC 8 from the inactive column but keeps the underline.
    # Only a stationary release may focus it. Never guess a file by its name.
    if raw is None or split is None:
        return None
    cursor = tm("display", "-p", "-t", MAIN, "#{cursor_x}")
    if not cursor.isdecimal() or (int(cursor) > split) == right:
        return None
    from yanzi_cli.workspace.transcript import fragments
    if not any(
        y == row and cell_len(line[:a]) <= col < cell_len(line[:b])
        for y, a, b in fragments(rows, raw.split("\n"), ESCAPE)
    ):
        return None
    if not activate:
        return ""  # Wait for mouse-up or a native drag.
    tm("if-shell", "-t", MAIN, "-F", "#{&&:#{E:@native_side},#{cursor_flag}}",
       f"send-keys -t {MAIN} C-x " + ("s" if right else "c"))
    deadline = time.monotonic() + 0.35
    while time.monotonic() < deadline:
        time.sleep(0.025)
        updated = list(parse(tm("capturep", "-peN", "-t", MAIN)))
        if len(updated) != len(rows) or updated[0][0] != header:
            return None
        fresh = updated[row][0]
        begin, stop = bounds(fresh)
        if fresh[begin:stop].rstrip() != visible:
            return None
        if uri := chat_target(updated, row, col):
            return uri
    return None


def output(pane):
    meta = tm(
        "display",
        "-p",
        "-t",
        MAIN,
        "#{cursor_flag}\t#{cursor_y}\t#{?@reading,1,0}\t"
        "#{?#{&&:#{@agents},#{==:#{pane_current_command},codex}},1,0}\t"
        "#{pane_current_path}\t#{pane_title}",
    )
    cursor, y, reading, local, cwd, title = meta.split("\t", 5)
    state = f"{cursor} {y} {reading} {local} {title}"
    base = Path(cwd) if cwd and Path(cwd).is_dir() else None
    raw, rows = capture(pane)
    lines = [line for line, _ in rows]
    if pane.mode == "copy-mode":
        # -M can lose OSC 8. Match the exact underlying viewport by row, never
        # by a title alone or by searching the rest of the host's scrollback.
        first = -pane.scroll
        under = tm(
            "capturep",
            "-peN",
            "-t",
            MAIN,
            "-S",
            str(first),
            "-E",
            str(first + pane.height - 1),
        )
        for i, (line, spans) in enumerate(parse(under)):
            if i < len(rows) and line.rstrip(" ") == lines[i] and not rows[i][1]:
                rows[i] = (lines[i], spans)
    saved = {}
    if box := composer(lines, raw):
        rows = rows[:box.start]
    if os.getenv("YANZI_HOST") == "codex":
        if reading == "1" and cursor == "0":
            path = window_state().joinpath("reading-links")
            if path.exists():
                saved = json.loads(path.read_text())
        if local == "1":
            # Reading mode strips local OSC 8. Lines outside the original
            # viewport or reflowed after a split cannot use the line cache.
            from yanzi_cli.workspace.transcript import restore
            restore(rows, raw, title, ESCAPE)
    elif cursor == "1":
        # In a line-oriented host the live prompt can lack a box entirely.
        rows = rows[: int(y) + pane.scroll]
    links = list(targets(rows, pane.width, title, saved, base=base))
    if len(rows) >= 3 and "OpenAI Codex" in rows[1][0]:
        links = [hit for hit in links if hit[0] != 2]
    return Screen(pane, state, lines, raw, links, len(rows))


def label_row(lines, label):
    """Find a single visible label even after a line wraps at the split."""
    key = "".join(label.split())
    if not key:
        return None
    parts = ["".join(line.split()) for line in lines]
    text = "".join(parts)
    pos = text.find(key)
    if pos < 0 or text.find(key, pos + 1) >= 0:
        return None
    for i, part in enumerate(parts):
        if pos < len(part):
            return i
        pos -= len(part)


def restore_row(screen, row, label):
    # On first split Codex reflows the transcript asynchronously. The Insert
    # viewport follows the bottom, whereas Preview follows the top.
    previous = screen.pane
    if previous.name != MAIN or previous.mode != "mouse":
        return
    if label_row(screen.lines[: screen.body_end], label) != row:
        return
    cursor, _, reading, _, title = screen.state.split(" ", 4)
    if (
        tm("display", "-p", "-t", MAIN, "#{pane_width}:#{window_zoomed_flag}")
        == f"{previous.width}:0"
    ):
        return
    deadline = time.monotonic() + 0.18
    while True:
        pane = next((p for p in panes(insert=True) if p.name == MAIN), None)
        if not pane or pane.mode != "mouse" or pane.height != previous.height:
            return
        if pane.width < previous.width:
            break
        if time.monotonic() >= deadline:
            return
        time.sleep(0.015)
    time.sleep(0.055)
    raw, rows = capture(pane)
    lines = [line for line, _ in rows]
    box = composer(lines, raw)
    at = label_row(lines[: box.start if box else -1], label)
    if at is None or at == row:
        return
    from yanzi_cli.workspace import settings as prefs
    speed = prefs.load()["codex_speed"] or prefs.native_speed()
    if not 0.1 <= speed <= 20:
        return
    count = round(abs(at - row) / speed)
    if not 0 < count <= 100:
        return
    # Never send mouse input to a shell, dialog, changed thread or Visual.
    state = tm(
        "display",
        "-p",
        "-t",
        MAIN,
        "#{pane_current_command} #{cursor_flag} #{cursor_y} #{?@reading,1,0} "
        "#{E:@transcript} #{E:@selecting} #{pane_title}",
    )
    cmd, visible, y, current, transcript, selecting, now = state.split(" ", 6)
    if (cmd, visible, current, now) != ("codex", cursor, reading, title):
        return
    if reading == "1":
        if transcript != "1" or selecting != "0":
            return
    elif visible != "1" or int(y) not in box:
        return
    pane.wheels([(65 if at > row else 64, 2, at + 1)] * count)


def open_link(uri, screen=None, hit=None):
    opener.open_target(uri)
    if (
        screen is not None
        and hit
        and not web.valid_url(uri)
        and os.getenv("YANZI_HOST") == "codex"
    ):
        try:
            restore_row(screen, hit[0], hit[3])
        except (ValueError, OSError, subprocess.SubprocessError):
            pass  # The file is already open. Do not retry a moving viewport.


def open_at(row, col):
    """Use the same visible fragments for a direct click and hint selection."""
    for pane in panes(insert=True):
        if pane.name == MAIN:
            screen = output(pane)
            for hit in screen.links:
                y, x, uri, text = hit
                if y == row and x <= col < x + cell_len(text):
                    open_link(uri, screen, hit)
                    return True
    return False


def snapshot(events=()):
    screens = []
    for pane in panes():
        side = pane.wheels(events)
        if pane.name == MAIN:
            screens.append(output(pane))
        elif side is not None:
            identity, hits = side
            raw, rows = capture(pane)
            lines = [line for line, _ in rows]
            links = []
            for row, col, target, text in hits:
                end = col + cell_len(text)
                if (
                    0 <= row < len(lines)
                    and 0 <= col < end <= pane.width
                    and set_cell_size(lines[row], end).endswith(text)
                    and valid(target)
                ):
                    links.append((row, pane.left + col, target, text))
            screens.append(Screen(pane, identity, lines, raw, links, len(lines)))
    return screens


def render(screens, hints):
    # Every captured row includes padding (-N). Never clear a visible frame
    # before replacing it, even when filtering labels or scrolling.
    frame = ["\033[0m"]
    client = web.client_web() and hints.action == "link.hints"
    for screen in screens:
        # SGR (and sometimes OSC 8) can span lines, but not the pane boundary.
        pane = screen.pane
        lines = screen.raw.split("\n")
        for y in range(pane.height):
            line = lines[y] if y < len(lines) else ""
            padding = pane.width - cell_len(ESCAPE.sub("", line))
            frame.append(
                f"\033[{y + 1};{pane.left + 1}H"
                + styled(line, client and y < screen.body_end)
                + " " * padding
            )
        frame.append("\033[0m\033]8;;\033\\")
    if len(screens) == 2:
        # tmux's two-pane indicator colours the top and bottom halves of the
        # separator independently. Resolve the live theme, not an RGB guess.
        active, normal = tm(
            "display",
            "-p",
            "#{c/f:#{s|,.*||:#{s|^fg=||:#{E:pane-active-border-style}}}} "
            "#{c/f:#{s|,.*||:#{s|^fg=||:#{E:pane-border-style}}}}",
        ).split()
        host = screens[0].pane
        for y in range(host.height):
            colour = active if (y <= host.height // 2) == host.active else normal
            frame.append(f"\033[{y + 1};{host.width + 1}H{colour}│")
        frame.append("\033[0m")
    tip = hints.tip
    for screen in screens:
        for y in reversed(range(len(screen.lines))):
            col = cell_len(screen.lines[y])
            start = col + 2 if col else 0
            if screen.pane.width - start >= cell_len(tip):
                frame.append(f"\033[{y + 1};{screen.pane.left + start + 1}H{tip}")
                break
        else:
            continue
        break
    hints.badges.clear()
    for screen in screens:
        frame.extend(hints.marks(screen.pane.width, screen.lines, screen.pane.left))
    return "".join(frame).encode()


def inputs():
    """Read complete SGR mouse packets; a wheel press also begins with Esc."""
    pending = b""
    while True:
        if not pending:
            pending = os.read(0, 4096)
            if not pending:
                return
        wheels = []
        while pending.startswith(b"\033"):
            while (
                re.fullmatch(rb"\033(?:\[<?[0-9;]*|O)?", pending) and len(pending) < 48
            ):
                if not select.select([0], [], [], 0.035)[0]:
                    return  # standalone Esc
                more = os.read(0, 4096)
                if not more:
                    return
                pending += more
            match = MOUSE.match(pending)
            if not match:
                if wheels:
                    yield wheels
                if function := re.match(rb"\033(?:O[P-S]|\[\d+~)", pending):
                    yield function[0]
                return
            pending = pending[match.end() :]
            if match[4] == b"M" and match[1] in (b"64", b"65"):
                wheels.append(tuple(map(int, match.groups()[:3])))
            elif match[4] == b"M" and match[1] in (b"0", b"16"):
                if wheels:
                    yield wheels
                    wheels = []
                yield match[0]
        if wheels:
            yield wheels
        if pending:
            yield pending[:1]
            pending = pending[1:]


def dimensions(panes):
    return max(p.left + p.width for p in panes), panes[0].height


def frame_for(screens, hints):
    host, side = [], []
    for screen in screens:
        if screen.pane.name == MAIN:
            host = screen.links
        else:
            side = screen.links
    hints.reset(host, side, any(s.pane.active and s.pane.name != MAIN for s in screens))
    return render(screens, hints)


def popup(screens, frame, action):
    width, height = dimensions([s.pane for s in screens])
    # tmux immediately paints an empty popup. Prepare its contents before
    # opening it and display them before importing Python in the new PTY.
    # Keep terminal text out of shell arguments, the environment and disk.
    with os.fdopen(os.memfd_create("yanzi-hints"), "wb") as buf:
        buf.write(b"\033[?25l\033[?1000h\033[?1006h" + frame)
        buf.flush()
        subprocess.run(
            [
                "tmux", "-S", os.environ["YANZI_SOCKET"], "display-popup",
                "-B", "-E", "-s", "fg=terminal,bg=terminal",
                "-x", "0", "-y", "0", "-w", str(width), "-h", str(height),
                "--", "/bin/sh", "-c",
                'stty raw -echo && /usr/bin/cat "$1" && exec "$2" -I "$3" "$4" "$5"',
                "yanzi-hints", f"/proc/{os.getpid()}/fd/{buf.fileno()}",
                sys.executable, str(Path(__file__).resolve()), hashlib.sha256(frame).hexdigest(), action,
            ],
            check=True,
        )


def main():
    action = "link.hints"
    if sys.argv[-1] in ("link.copy", "link.multi", "link.hints"):
        action = sys.argv.pop()
    # tmux may dispatch both keys of a quick FF before the popup owns input.
    # In that case the second launcher cancels the first instead of opening
    # a competing popup. The file is private to this workspace.
    gate = window_state().joinpath("hints.pending")
    if sys.argv[1:] != ["--popup"]:
        return pick(gate, action)
    with gate.open("ab", buffering=0) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.write(b"x")
            return
        try:
            pick(gate, action)
        finally:
            lock.truncate(0)


def pick(gate, action):
    from yanzi_cli.workspace import keymap
    keys = keymap.current()
    triggers = [k for k, v in keys["preview"].items() if v == "link.hints"]
    if keys["leader"]["key"]:
        triggers.extend(k for k, v in keys["leader.bindings"].items() if v == "link.hints" and k not in triggers)
    hints = Hints([], triggers=triggers, action=action)
    screens = snapshot()
    if not screens:
        tm("display", tr("当前画面没有可选链接"))
        return
    frame = frame_for(screens, hints)
    if gate.stat().st_size:
        return
    if sys.argv[1:] == ["--popup"]:
        return popup(screens, frame, action)
    size = os.get_terminal_size()
    if size != dimensions([s.pane for s in screens]):
        return
    if sys.argv[1:] != [hashlib.sha256(frame).hexdigest()]:
        os.write(1, frame)
    for event in inputs():
        if isinstance(event, list):
            screens = snapshot(event)
            if not screens or size != dimensions([s.pane for s in screens]):
                return
            os.write(1, frame_for(screens, hints))
            continue
        mouse = MOUSE.fullmatch(event)
        input_click = mouse and mouse[1] == b"0" and any(
            s.pane.name == MAIN and int(mouse[2]) <= s.pane.width
            and int(mouse[3]) - 1 in composer(s.lines, s.raw) for s in screens
        )
        if input_click or keymap.return_key(event):
            from yanzi_cli.workspace.control import focus as control_focus
            control_focus("input")
            return
        if keymap.key_name(event) in triggers:
            return
        if action == "link.multi" and event in (b"\r", b"\n"):
            paths = list(hints.selected)
            if paths:
                # Revalidate even selections that have scrolled off screen.
                if any(not Path(p).is_file() or target_text(p) != p for p in paths):
                    raise ValueError("file changed")
                opener.show(action="batch " + json.dumps(paths))
            return
        previous = hints.prefix
        done, uri = hints.key(event)
        if not done:
            if previous != hints.prefix:
                os.write(1, render(screens, hints))
            continue
        if uri:

            def signature(frames):
                return [(s.pane, s.state, s.links) for s in frames]

            if os.get_terminal_size() != size or signature(snapshot()) != signature(
                screens
            ):
                tm(
                    "display",
                    tr("链接已变化，请重新按 f").replace(
                        " f", " " + next(iter(triggers), "f")
                    ),
                )
                return
            if action == "link.copy":
                from yanzi_cli.workspace.visual import copy
                tm("display", tr(copy(target_text(uri))))
            elif action == "link.multi":
                path = target_text(uri)
                if path != hints.file_targets.get(uri):
                    raise ValueError("file changed")
                if path in hints.selected:
                    del hints.selected[path]
                else:
                    hints.selected[path] = None
                    if len(json.dumps(list(hints.selected))) > 60000:
                        tm("display", "Selection too large")
                        del hints.selected[path]
                hints.prefix = ""
                os.write(1, render(screens, hints))
                continue
            else:
                hits = [(s, h) for s in screens for h in s.links if h[2] == uri]
                if len(hits) == 1:
                    open_link(uri, *hits[0])
                else:
                    open_link(uri)
        return


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError):
        tm("display", tr("无法读取链接"))
