"""The Side file browser. A selection is never a tab, even while rendering it."""

import json
import os
import re
import resource
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from rich.cells import cell_len, set_cell_size

SELF = Path(__file__).resolve()
SCRIPTS = SELF.parents[1] / "preview"
from yanzi_cli.preview import feedback
from yanzi_cli.preview.targets import FileTarget
from yanzi_cli.workspace import web as WEB

MOUSE = re.compile(rb"\x1b\[<(\d{1,4});(\d{1,6});(\d{1,6})([Mm])")
RESET = "\033[0m"
from yanzi_cli.workspace.themes import theme as theme_for

LIMIT = 10000


def label(zh, en):
    return en if os.getenv("YANZI_LANG") == "en" else zh


def clean(text):
    return "".join(c if c.isprintable() else " " for c in str(text))


def entries(path, dot, natural, keep=None):
    """One level only. Explicit positioning also works past the scan limit."""
    rows = []
    with os.scandir(path) as files:
        for item in files:
            if not dot and item.name.startswith("."):
                continue
            try:
                directory = item.is_dir()
            except OSError:
                directory = False
            rows.append((Path(item.path), directory))
            if len(rows) == LIMIT:
                if (
                    keep and keep.parent == path and (dot or not keep.name.startswith("."))
                    and keep.exists() and all(p != keep for p, _ in rows)
                ):
                    rows.append((keep, keep.is_dir()))
                break

    def sort_key(row):
        p, directory = row
        name = p.name.casefold()
        if natural:
            name = re.split(r"(\d+)", name)
            name[1::2] = map(int, name[1::2])
        return not directory, name, p.name

    rows.sort(key=sort_key)
    return rows


def picture(view, width, height):
    # Use the same static, offline HTML layout and Poppler page renderer as a
    # formal tab. Thumbnails use cells, never a raster covering adjacent columns.
    path = view.picture()
    if not view.paged:
        from yanzi_cli.preview.graphics import open_image
        # Chafa also handles formats Pillow does not recognize (e.g. SVG).
        with suppress(OSError):
            open_image(path).close()
    try:
        data = subprocess.run(
            [
                "chafa", "--probe=off", "--polite=on", "--passthrough=none",
                "--animate=off", "--threads=2", "--scale=max", "--align=left,top",
                "--dither=none", "-f", "symbols", "-c", "full",
                f"--size={width}x{height}", path,
            ],
            check=True, timeout=5, stdout=subprocess.PIPE,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        from yanzi_cli.preview.render import blocks
        data = blocks(path, width, height)
    return data.decode().splitlines()[:height]


def render(src, cache, width, height, page, dot, natural):
    """Run outside the event loop, with no controlling terminal or tmux calls."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (12, 13))
    resource.setrlimit(resource.RLIMIT_FSIZE, (48 << 20, 48 << 20))
    # Chromium reserves a large virtual address space for its sandbox. Limit
    # the other decoders (and Rich) without disabling that sandbox.
    if src.suffix.lower() not in (".htm", ".html", ".xhtml"):
        resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    if src.is_dir():
        children = entries(src, dot, natural)
        return {"rows": [clean(p.name) + ("/" if d else "") for p, d in children]}
    if not src.is_file():
        raise ValueError("not a regular file")
    from yanzi_cli.preview.side_view import Viewer
    viewer = Viewer
    v = viewer(src, cache)
    issue = ""
    v.width, v.height, v.page = width + 3, height, page
    if not v.text:
        if v.meta.st_size > (8 if v.paged and v.ext != ".pdf" else 128) << 20:
            raise feedback.PreviewError("size")
        try:
            rows = picture(v, width, height)
            return {"rows": rows, "total": v.total, "issue": "static" if v.interactive_html else ""}
        except (ImportError, OSError, subprocess.SubprocessError, ValueError) as exc:
            if not v.paged:
                raise
            issue = feedback.reason(exc)
            v.text = True
    # Limit the logical document before wrapping. Do not synthesize a link
    # from the cut-off end of a line.
    body = v.document()
    if len(body) > 32000:
        body = body[:32000].rpartition("\n")[0] + "\n…"
    v.body = body
    v.lines()
    # A wrapped source line can occur in hundreds of spans. Transfer it once.
    sources = {}
    hits = [
        [(x, y, sources.setdefault(line, len(sources)), start) for x, y, line, start in row]
        for row in v.line_hits
    ]
    return {"rows": v.rows, "hits": hits, "sources": list(sources), "links": v.links, "issue": issue}


class Browser:
    monitor = visual = None
    browsing = True
    text = paged = False

    def __init__(self, tabs, viewer_cls, content):
        self.tabs, self.viewer_cls, self.content = tabs, viewer_cls, content
        tabs.browser = self
        self._active = self.was_text = self.dirty = False
        self.dot = self.prefs.get("hidden", False)
        self.path = self.query = self.last_size = None
        self.search = self.notice = ""
        self.positions = {}
        self.rows = []
        self.parents = None
        self.index = self.top = 0
        self.height = self.width = 1
        self.parent_width = self.preview_width = 0
        self.preview_x = self.list_x = 1
        self.preview = self.worker = self.cache = self.due = None
        self.issue = ""
        self.lines = []
        self.dir_top = 0
        self.click = self.press = None
        self.prefix = False

    @property
    def prefs(self):
        return getattr(self.tabs.channel, "prefs", {})

    def _entries(self, path, dot, keep):
        return entries(path, dot, self.prefs.get("natural", True), keep)

    @property
    def active(self):
        return self._active

    @active.setter
    def active(self, value):
        if not value and self._active:
            self._remember()
            self._reset()
            self.query = None
        self._active = value

    @property
    def subject(self):
        return self.rows[self.index][0] if self.rows else self.path

    @property
    def fast(self):
        v = self.preview
        return bool(self.preview_width and v and v.paged and not v.text and v.total > 1)

    def _mouse_pages(self):
        return self.fast and self.prefs.get("mouse_pages", True) and self.tabs.channel.fullscreen()

    def _remember(self):
        if self.path:
            self.positions[self.path] = (self.subject, self.index, self.top)

    def open(self, path, select=None):
        path = Path(path).absolute()
        self._remember()
        keep, index, top = self.positions.get(path, (None, 0, 0))
        dot = self.dot or bool(select and select.name.startswith("."))
        try:
            rows = self._entries(path, dot, select or keep)
        except OSError:
            self.notice = label("无法读取该目录", "Cannot read directory")
            self.dirty = True
            return False
        old = self.path, self.subject
        self.path, self.rows, self.dot = path, rows, dot
        if history := getattr(self.tabs.channel, "reading", None):
            history.visit(path)
        self.parents = None
        self.index = next(
            (i for i, (p, _) in enumerate(rows) if p == (select or keep)),
            max(0, min(index, len(rows) - 1)),
        )
        self.top = top
        self._layout()
        self._adjust()
        self.query = self.click = self.press = None
        self.search = self.notice = ""
        self.prefix = False
        if not self.active or (self.path, self.subject) != old:
            self._reset()
        if not self.active:
            self.was_text = False
        self.active = self.dirty = True
        if (select or keep) and self.subject != (select or keep):
            self.notice = label("原项目已不可用", "Previous entry unavailable")
        return True

    def cancel(self):
        self.active = False
        self.tabs.channel.browser_return(self.tabs)

    def _refresh(self):
        previous = self.path
        path = previous
        while not self.open(path):
            if path == path.parent:
                return
            path = path.parent
        if path != previous:
            self.notice = label("目录不可用，已返回上级", "Directory lost; moved up")
        self._reset()

    def _enter(self, path, line=None):
        try:
            if path.is_dir():
                self.open(path)
                return
            path = path.resolve(strict=True)
            if not path.is_file() or not os.access(path, os.R_OK):
                raise OSError
            if line is None:
                self.tabs.add(path)
            else:
                self.tabs.add(path, line=line)
            if self.active:
                raise OSError
        except (OSError, RuntimeError, ValueError):
            self._refresh()
            self.notice = label("项目已变更或不可读", "Entry changed or unreadable")
            self.dirty = True

    def _adjust(self):
        self.top = max(0, min(max(self.top, self.index - self.height + 1),
                              self.index, len(self.rows) - self.height))

    def _move(self, index):
        index = max(0, min(index, len(self.rows) - 1))
        if index != self.index:
            self.index = index
            self._adjust()
            self._reset()

    def _stop(self):
        if self.worker is not None:
            if self.worker.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(self.worker.pid, signal.SIGKILL)
                self.worker.wait()
            self.worker = None

    def _reset(self):
        self._stop()
        if self.cache:
            shutil.rmtree(self.cache, ignore_errors=True)
        self.cache = self.preview = None
        self.dir_top = 0
        self._schedule(0.11)

    def _schedule(self, delay):
        self._stop()
        self.issue = ""
        self.lines = []
        self.due = time.monotonic() + delay if self.rows else None
        self.dirty = True

    def _start(self):
        src = self.subject
        self.meta = src.stat()
        if not stat.S_ISDIR(self.meta.st_mode) and not stat.S_ISREG(self.meta.st_mode):
            # FIFOs and devices are never read or offered to an external opener.
            self.lines = [label("无法预览", "Preview unavailable")]
            return
        if not self.cache:
            self.cache = Path(tempfile.mkdtemp(dir=self.tabs.temp))
        else:
            # Keep the static HTML print PDF, not a PNG per page visited.
            for image in self.cache.glob("*.png"):
                image.unlink()
        if not self.preview and stat.S_ISREG(self.meta.st_mode):
            self.preview = self.viewer_cls(src, self.cache)
        page = self.preview.page if self.preview else 0
        self.worker = subprocess.Popen(
            [sys.executable, "-IB", SELF, "--render", src, self.cache,
             str(min(300, self.preview_width)), str(min(150, self.height)),
             str(page), str(int(self.dot)), str(int(self.prefs.get("natural", True)))],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
        self.deadline = time.monotonic() + 20

    def _result(self):
        meta = self.subject.stat()
        if self.worker.returncode:
            raise subprocess.CalledProcessError(self.worker.returncode, "preview")
        if not os.path.samestat(meta, self.meta) or meta.st_ctime_ns != self.meta.st_ctime_ns:
            raise feedback.PreviewError("changed")
        with (self.cache / "frame").open("rb") as f:
            data = json.loads(f.read(4 << 20))
        if "error" in data:
            raise feedback.PreviewError(data["error"])
        self.issue = data.get("issue", "")
        rows = data["rows"]
        v = self.preview
        if v:
            v.height, v.width = self.height, self.preview_width + 3
            v.rows = rows
            v.top = min(v.top, max(0, len(rows) - self.height))
            v.text = "hits" in data
            v.total = data.get("total", 1)
            if v.text:
                v.links = data["links"]
                v.line_hits = [
                    [(x, y, data["sources"][n], start) for x, y, n, start in row]
                    for row in data["hits"]
                ]
        self.lines = rows or [label("空", "Empty")]
        self.dir_top = max(0, min(self.dir_top, len(self.lines) - self.height))

    def timeout(self):
        """Drive the one pending selection/page; superseded jobs are never read."""
        if not self.active:
            return None
        self._layout()
        if not self.preview_width:
            return None
        now = time.monotonic()
        try:
            if self.due is not None:
                if now < self.due:
                    return self.due - now
                self.due = None
                self.dirty = True
                self._start()
            if self.worker is not None:
                if self.worker.poll() is None:
                    if now < self.deadline:
                        return 0.035
                    raise TimeoutError
                self._result()
                self.worker = None
                self.dirty = True
        except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
            self._stop()
            self.preview = None
            self.issue = feedback.reason(exc)
            self.lines = [self.preview_hint(self.preview_width)]
            self.dirty = True
        return None

    def preview_hint(self, width):
        desktop = not WEB.client_web() and bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
        message = feedback.message(
            self.issue, width, desktop=desktop, keys=self.tabs.channel.keys,
            size=self.meta.st_size if self.issue == "size" else 0,
            text=bool(self.preview and self.preview.text),
        )
        if self.issue == "size":
            more = label(" · Enter 尝试完整预览", " · Enter Try full preview")
            if cell_len(message + more) <= width:
                return message + more
        return message

    def page_step(self, delta):
        if self.fast:
            v = self.preview
            page = max(0, min(v.total - 1, v.page + delta))
            if page != v.page:
                v.page = page
                self._schedule(0.055)

    def _layout(self):
        size = shutil.get_terminal_size()
        if size == self.last_size:
            return
        self.last_size = size
        self.parents = None
        self.was_text = False
        width, h = size
        self.width, self.height = width, max(1, h - 4)
        self.parent_width = min(30, width // 5) if width >= 90 else 0
        self.list_x = 1 + self.parent_width
        self.preview_x = self.list_x + min(40, width // 3) if width >= 45 else width + 1
        self.preview_width = max(0, width - self.preview_x)
        self._adjust()
        self.press = self.click = None
        self._schedule(0.09)

    def visible_links(self, web_only=False):
        v = self.preview
        if self.preview_width and self.lines and v and v.text:
            for row, col, target, title in v.visible_links(web_only=web_only):
                yield row, self.preview_x - 2 + col, target, title

    def follow(self, target):
        if isinstance(target, FileTarget):
            self._enter(target.path, line=target.line)
        elif isinstance(target, Path):
            self._enter(target)
        elif isinstance(target, str):
            self.notice = WEB.open_web(target)
            self.dirty = True

    def _find(self, step, first=False):
        if not self.search:
            return
        hits = [i for i, (p, _) in enumerate(self.rows) if self.search.casefold() in p.name.casefold()]
        if hits:
            if step < 0:
                hits.reverse()
            self._move(next((n for n in hits if (n - self.index) * step >= (0 if first else 1)), hits[0]))
            self.notice = f"/{self.search}  n/N"
        else:
            self.notice = label("未找到 ", "Not found: ") + self.search
        self.dirty = True

    def _query(self, key):
        if key in (b"\x1b", b"\x03"):
            self.query = None
        elif key in (b"\r", b"\n"):
            self.search, self.query = self.query, None
            self._find(1, True)
        elif key in (b"\x08", b"\x7f"):
            self.query = self.query[:-1]
        elif key == b"\x15":
            self.query = ""
        elif key.decode("utf8", "ignore").isprintable():
            self.query = (self.query + key.decode("utf8", "ignore"))[:128]
        self.dirty = True

    def navigation(self, key, *, ordinary=False):
        # The shared link overlay also calls navigation(); it must never turn
        # a body scroll into a fullscreen fast-page action.
        if mouse := MOUSE.fullmatch(key):
            button, x, y = map(int, mouse.groups()[:3])
            if button not in (64, 65) or mouse[4] != b"M":
                return False
            if not 3 <= y < self.height + 4:
                return False
            step = 1 if button == 65 else -1
            if x >= self.preview_x:
                if y == 3 or (ordinary and self._mouse_pages()):
                    self.page_step(step)
                elif self.lines and (not self.preview or self.preview.text):
                    top = self.preview.top if self.preview else self.dir_top
                    top = max(0, min(top + step * 3, len(self.lines) - self.height))
                    if self.preview:
                        self.preview.top = top
                    else:
                        self.dir_top = top
                    self.dirty = True
            else:
                self._move(self.index + step)
            return True
        step = max(1, self.height // 2)
        moves = {b"j": 1, b"\x1b[B": 1, b"k": -1, b"\x1b[A": -1,
                 b"d": step, b"u": -step, b"G": len(self.rows), b"gg": -len(self.rows)}
        if key not in moves:
            return False
        self._move(self.index + moves[key])
        return True

    def _mouse(self, key, mouse):
        button, x, y = map(int, mouse.groups()[:3])
        if y == 1:
            return False  # formal tab strip
        if mouse[4] == b"m":
            if (self.press == (button, x, y) and self._mouse_pages()):
                self.page_step(1 if button == 0 else -1)
            self.press = None
            return True
        self.press = None
        if button in (64, 65):
            self.click = None
            return self.navigation(key, ordinary=True)
        if button not in (0, 2):
            self.click = None
            return True
        if y == 2 and button == 0:
            if x <= 3:
                self.open(self.path.parent, self.path)
            elif 5 <= x <= 10 and self.rows:
                self._enter(self.subject)
        elif y == 3 and button == 0 and x >= self.preview_x and self.fast:
            if x < self.preview_x + 3:
                self.page_step(-1)
            elif x >= self.width - 3:
                self.page_step(1)
        elif 4 <= y < self.height + 4:
            if x >= self.preview_x:
                if self._mouse_pages():
                    self.press = (button, x, y)
                elif button == 0:
                    for row, col, target, title in self.visible_links():
                        if y == row + 1 and col < x <= col + cell_len(title):
                            self.follow(target)
                            break
            elif x >= self.list_x and button == 0:
                index = self.top + y - 4
                if index < len(self.rows):
                    self._move(index)
                    now = time.monotonic()
                    if self.click and self.click[:2] == (self.subject, y) and now - self.click[2] < 0.4:
                        self.click = None
                        self._enter(self.subject)
                    else:
                        self.click = (self.subject, y, now)
            elif button == 0 and self.parents and y - 4 < len(self.parents):
                self.open(self.path.parent, self.parents[y - 4][0])
        return True

    def handle(self, key):
        if self.query is not None:
            self._query(key)
            return True
        mouse = MOUSE.fullmatch(key)
        if self.notice and not (mouse and mouse[4] == b"m"):
            self.notice = ""
            self.dirty = True
        if self.prefix:
            self.prefix = False
            if key == b"g":
                key = b"gg"
            elif key == b"\x1b":
                return True
        if mouse:
            return self._mouse(key, mouse)
        self.click = self.press = None
        if key == b"g":
            self.prefix = True
        elif key in (b"h", b"\x1b[D", b"\x7f", b"\x08"):
            self.open(self.path.parent, self.path)
        elif key in (b"l", b"\x1b[C", b"\r", b"\n"):
            if self.rows:
                self._enter(self.subject)
        elif key in (b".", b"r"):
            if key == b".":
                self.dot = not self.dot
            self._refresh()
        elif key == b"/":
            self.query = ""
            self.dirty = True
        elif key in (b"n", b"N"):
            self._find(1 if key == b"n" else -1)
        elif key == b"\x1b" and self.search:
            self.search = ""
            self.dirty = True
        elif key in (b"t", b"\x1b", b"\x03"):
            self.cancel()
        else:
            return self.navigation(key)
        return True

    def draw(self):
        self._layout()
        self.dirty = False
        width, height = self.last_size
        theme = theme_for(self.prefs)
        dim, folder_color, selected = theme.dim, theme.label, theme.selected
        frame = [RESET]
        if not self.was_text:
            # Explicit spaces clear old Sixel cells even on terminals where ED
            # only clears the text layer. No destructive clears on regular moves.
            frame.extend(f"\033[{row};1H" + " " * width for row in range(1, height + 1))
        self.was_text = True

        def put(y, x, text, room, style=""):
            if 1 <= y <= height and room > 0:
                frame.append(f"\033[{y};{x}H" + style + set_cell_size(clean(text), room) + RESET)

        put(2, 1, "[↑] " + label("[打开] ", "[Open] ") + str(self.path), width - 1, folder_color)
        if self.parent_width:
            if self.parents is None:
                try:
                    rows = self._entries(self.path.parent, self.dot, self.path)
                    pos = next((i for i, (p, _) in enumerate(rows) if p == self.path), 0)
                    start = max(0, min(pos - self.height // 2, len(rows) - self.height))
                    self.parents = rows[start:start + self.height]
                except OSError:
                    self.parents = []
            put(3, 1, " ../", self.parent_width, dim)
        count = f" {self.index + 1 if self.rows else 0}/{len(self.rows)}"
        if len(self.rows) >= LIMIT:
            count += "+"
        put(3, self.list_x, count, self.preview_x - self.list_x, folder_color)
        if self.preview_width:
            if self.fast:
                v = self.preview
                put(3, self.preview_x, f"[‹] {v.page + 1}/{v.total}", self.preview_width, folder_color)
                put(3, width - 3, "[›]", 3, folder_color)
            else:
                put(3, self.preview_x, self.subject.name, self.preview_width, dim)
        for k in range(self.height):
            y = k + 4
            if self.parent_width:
                p, folder = self.parents[k] if k < len(self.parents) else (None, False)
                put(y, 1, (p.name if p else "") + ("/" if folder else ""), self.parent_width - 1,
                    selected if p == self.path else dim)
            i = self.top + k
            p, folder = self.rows[i] if i < len(self.rows) else (None, False)
            name = (p.name if p else "") + ("/" if folder else "")
            put(y, self.list_x, " " + name, self.preview_x - self.list_x - 1,
                selected if p and i == self.index else folder_color if folder else "")
            if self.preview_width:
                frame.append(f"\033[{y};{self.preview_x}H\033[K")
                n = (self.preview.top if self.preview else self.dir_top) + k
                if n < len(self.lines):
                    line = self.lines[n]
                    plain = re.sub(r"\033\[[0-9;:]*m", "", line)
                    if clean(plain) == plain and cell_len(plain) <= self.preview_width:
                        frame.append(line + RESET)
                    else:
                        put(y, self.preview_x, plain, self.preview_width)
                elif k == 0 and (self.due or self.worker):
                    frame.append("…")
        if WEB.client_web():
            for row, col, url, title in self.visible_links(web_only=True):
                if WEB.valid_url(url) and clean(title) == title:
                    frame.append(
                        f"\033[{row + 1};{col + 1}H\033]8;;{url}\033\\"
                        f"\033[4m{title}{RESET}\033]8;;\033\\"
                    )
        footer = self.notice or (self.preview_hint(width - 1) if self.issue else str(self.subject))
        if self.query is not None:
            footer = "/ " + self.query + "▏"
        put(height, 1, footer, width - 1, folder_color)
        sys.stdout.buffer.write("".join(frame).encode())
        sys.stdout.buffer.flush()
        self.tabs.header(width)
        from yanzi_cli.workspace.visual import binding
        key = binding(self.tabs.channel.keys, "view.ask")
        ask = key + label(" 提问  ", " Ask  ") if key else ""
        self.tabs.channel.hints(
            label("Enter 查找  Esc 取消", "Enter Find  Esc Cancel")
            if self.query is not None else
            label(f"Enter 打开  {ask}h/l 层级  / 查找  . 隐藏  r 刷新  t 返回",
                  f"Enter Open  {ask}h/l Navigate  / Find  . Hidden  r Refresh  t Back"),
            paged=self.fast and self.query is None,
        )


if __name__ == "__main__" and sys.argv[1:2] == ["--render"]:
    src, cache = map(Path, sys.argv[2:4])
    try:
        result = render(src, cache, *map(int, sys.argv[4:]))
    except (ImportError, OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
        result = {"error": feedback.reason(exc)}
    (cache / "frame").write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
