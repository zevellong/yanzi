"""Temporary right-hand document pane for native Codex. No keyboard hooks outside this pane."""

import http.client
import io
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import tty
import zipfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from urllib.parse import unquote, urlsplit

from markdown_it.common.normalize_url import normalizeLink
from rich.cells import cell_len, set_cell_size
from rich.console import Console
from rich.markdown import Markdown
from rich.style import Style
from rich.text import Text

NATIVE = len(sys.argv) == 3 and sys.argv[1] == "--konsole"
IN_TMUX = sys.argv[1:2] == ["--pane"]
REMOTE = any(
    os.getenv(k) for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "SIDE_REMOTE")
)
SIDE_UI = CHANNEL = SIDE_CACHE = BROWSER = OPEN_WEB = CLIENT_LINK = HOST = None


def tr(label):
    return label


def run_pane(channel, cache, ui, browser, translate, opener, client_link):
    """One isolated viewer process per workspace."""
    global SIDE_UI, CHANNEL, SIDE_CACHE, BROWSER, tr, OPEN_WEB, CLIENT_LINK
    SIDE_UI, CHANNEL, SIDE_CACHE, BROWSER = ui, channel, cache, browser
    tr, OPEN_WEB, CLIENT_LINK = translate, opener, client_link
    main()


DESKTOP = NATIVE or bool(HOST and HOST.desktop)
from yanzi_cli.preview import feedback, formats, quality, render
from yanzi_cli.preview import graphics as graphics_lib

graphics = HOST.graphics if HOST else graphics_lib.Graphics()
frame = None
RESET = "\033[0m"


def clean(text):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)


def run(*args, timeout=12, **env):
    return subprocess.run(
        args,
        check=True,
        timeout=timeout,
        # Chafa can read /dev/tty even with redirected stdio. Isolate the
        # encoder so one process owns both the geometry and terminal modes.
        start_new_session=args[0] == "chafa",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={
            k: v
            for k, v in {**os.environ, **env}.items()
            if k != "QTWEBENGINE_DISABLE_SANDBOX"
        },
    ).stdout


def at(row, col=1):
    if HOST:
        col += HOST.offset
    return f"\033[{row};{col}H"


def emit(data):
    buf = data.encode() if isinstance(data, str) else data
    if frame is not None:
        frame.extend(buf)
        return
    if HOST:
        HOST.side_out.extend(buf)
        return
    sys.stdout.buffer.write(buf)
    sys.stdout.buffer.flush()


from yanzi_cli.preview import side_content as content
from yanzi_cli.preview import targets


def plain(line):
    return targets.ANSI.sub("", line)


def location(value):
    return value if value.startswith(("http://", "https://")) else Path(value)


def markdown_links(document):
    """Use the renderer's resolved anchors before Rich wraps a paragraph."""
    for block in document.parsed:
        title = None
        for token in block.children or ():
            if token.type == "link_open":
                href = token.attrGet("href")
                title = []
            elif token.type == "image":
                yield token.content, token.attrGet("src")
            elif title is not None:
                if token.type == "link_close":
                    yield "".join(title), href
                    title = None
                elif token.type in ("softbreak", "hardbreak"):
                    title.append(" ")
                elif token.type in ("text", "code_inline"):
                    title.append(token.content)


def link_pairs(document, text):
    # The parser resolves reference links, soft breaks and URL encoding.
    # Keep literal file:// links too, which MarkdownIt leaves as plain text.
    pairs = dict.fromkeys(markdown_links(document))
    for title, url in targets.labels(text):
        pairs.setdefault((title, normalizeLink(url)), None)
    for title, href in pairs:
        if not title or not href:
            continue
        target = href
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href):
            try:
                target = unquote(href, errors="strict")
            except UnicodeError:
                continue
            if "://" in target or target.startswith("file:"):
                continue
        yield f"{title} ({href})", target
        yield title, target


class DocumentConsole(Console):
    """Keep the logical text behind each displayed fragment, including list indents."""

    def render(self, renderable, options=None):
        if isinstance(renderable, Text):
            # Rich has resolved Markdown here, but hasn't wrapped the paragraph.
            # Only the integer id travels through Rich. No OSC 8 escapes are sent.
            renderable = renderable.copy()
            track = self.track_lines and renderable.plain == self.track_plain
            lineno = 1
            pos = 0
            for line in renderable.plain.split("\n"):
                end = pos + len(line)
                if line:
                    meta = {}
                    if self.has_links or "/" in line or "." in line:
                        meta["source_line"] = len(self.sources)
                        self.sources.append(line)
                    if track:
                        meta["source_lineno"] = lineno
                    if meta:
                        renderable.stylize(Style(meta=meta), pos, end)
                lineno += 1
                pos = end + 1
        yield from super().render(renderable, options)

    def layout(self, document, has_links, track_lines=False):
        self.sources = []
        self.has_links = has_links
        self.track_lines = track_lines and isinstance(document, Text)
        self.track_plain = document.plain if self.track_lines else ""
        self.line_rows = {}
        rows, hits, offsets = [], [], {}
        last_ln = 0
        for row_idx, segments in enumerate(self.render_lines(document, pad=False)):
            row, spans, col = [], [], 0
            row_ln = None
            for part, style, _ in segments:
                row.append(style.render(part) if style else part)
                end = col + cell_len(part)
                index = style.meta.get("source_line") if style else None
                if self.track_lines and row_ln is None and style:
                    row_ln = style.meta.get("source_lineno")
                if index is not None:
                    line = self.sources[index]
                    # Wrapping can trim whitespace. Search forward only within
                    # this logical line, never concatenate adjacent records.
                    offset = offsets.get(index, 0)
                    start = line.find(part, offset)
                    if start < 0 and part.endswith("…"):
                        # A narrow table crops a cell; the ellipsis itself is
                        # not part of the logical destination.
                        part = part[:-1].rstrip()
                        start = line.find(part, offset)
                    if start >= 0 and part:
                        offsets[index] = start + len(part)
                        spans.append((col, col + cell_len(part), line, start))
                col = end
            if self.track_lines:
                if row_ln is None:
                    row_ln = last_ln + 1
                if row_ln in self.line_rows:
                    first, _ = self.line_rows[row_ln]
                    self.line_rows[row_ln] = (first, row_idx + 1)
                else:
                    self.line_rows[row_ln] = (row_idx, row_idx + 1)
                last_ln = row_ln
            rows.append("".join(row))
            hits.append(spans)
        return rows or [""], hits or [[]]


class Viewer:
    def __init__(self, src, tmp, monitor=None, *, note=None):
        self.monitor = monitor
        self.note = note
        self.key = object() if note else src
        self.web = isinstance(src, str)
        self.src = Path(urlsplit(src).hostname or "web") if self.web else src
        self.link_base = self.src.parent
        self.directory = not note and not monitor and not self.web and src.is_dir()
        self.ext = "" if self.web or self.directory or monitor or note else src.suffix.lower()
        self.tmp = Path(tmp)
        self.meta = None if self.web or monitor or note else src.stat()
        self.browsing = self.directory
        self.tree = content.FileTree(src) if self.directory else None
        self.visual = None
        self.hints = None
        self.query = None
        self.search = ""
        self.match = None
        self.pending_line = None
        self.focus_line = None
        self.focus_rows = ()
        self.source_rows = {}
        self.truncated = False
        self.source_count = None
        self.gutter = 0
        self.line_labels = {}
        self.row_numbers = []
        self.table_mode = self.ext in formats.DELIMITERS
        self.table_size = ""
        self.links = []
        self.body = None
        self.page = self.top = 0
        self.total = 1
        self.rows = []
        self.notice = ""
        self.dirty = True
        self.cache = {}
        self.region = self.anchor = self.surface = None
        self.marking = False
        self.viewport = graphics_lib.Viewport()
        self.quality = getattr(CHANNEL, "quality", None) or quality.Quality()
        self.motion = quality.Motion()
        self.stats = ""
        self.image_mode = ""
        self.width = self.height = 1  # input can arrive before the first frame
        self.interactive_html = False
        self.paged = self.ext in (".pdf", ".html", ".htm", ".xhtml")
        self.text = not self.paged and self.ext not in (
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".gif",
            ".avif",
            ".bmp",
            ".tif",
            ".tiff",
            ".svg",
        )

    def document(self):
        if self.body is not None:
            return self.body
        if self.web:
            try:
                self.body, self.links = content.webpage(self.key)
                self.body = self.body or tr("网页需要在浏览器中查看，按 o 打开")
            except (ValueError, OSError, LookupError, http.client.HTTPException):
                self.body = tr("网页预览失败，按 o 在浏览器打开")
            return self.body
        if self.ext == ".zip":
            with zipfile.ZipFile(self.src) as z:
                names = z.infolist()
                return f"{len(names)} entries\n\n" + "\n".join(
                    f"{e.file_size:>9,}  {e.filename}" for e in names[:1500]
                )
        if self.ext == ".pdf":
            return run("pdftotext", "-f", "1", "-l", "35", self.src, "-").decode(
                "utf-8", "replace"
            )[:180000]
        if self.paged:
            with self.src.open("rb") as f:
                html = f.read(12 * 1024 * 1024).decode("utf8", "replace")
            self.body, self.links = content.read_html(html, self.src.as_uri())
            return self.body or tr("没有可提取的静态正文")
        with self.src.open("rb") as f:
            raw = f.read(160001)
        if b"\0" in raw[:4096]:
            if os.getenv("YANZI_LANG") == "en" and CHANNEL:
                return f"{self.src.name}\\n\\nBinary file · {self.meta.st_size:,} bytes\\n\\no Open    c Copy path"
            return f"{self.src.name}\\n\\n二进制文件 · {self.meta.st_size:,} 字节\n\n按 o 打开或 c 复制路径"
        s = raw[:160000].decode("utf-8", "replace")
        if self.ext == ".json" and self.width < 36 and self.focus_line is None and len(raw) <= 160000:
            try:
                s = json.dumps(json.loads(s), indent=2, ensure_ascii=False)
            except (ValueError, RecursionError):
                pass
        # Neither the trailing newline nor the truncation notice is a source line.
        self.source_count = max(1, s.count("\n") + int(not s.endswith("\n")))
        self.truncated = len(raw) > 160000
        if self.truncated:
            s += "\n…  o 打开完整文件"
        return s

    def lines(self):
        numbered = self.ext in formats.LEXERS and self.width >= (24 if self.focus_line else 36)
        self.gutter = 0
        self.row_numbers = []
        self.line_labels = {}
        self.table_size = ""
        console = DocumentConsole(
            height=self.height,
            width=max(8, self.width - 3 - self.gutter),
            force_terminal=True,
            color_system="truecolor",
            highlight=False,
            markup=False,
            emoji=False,
        )
        if self.monitor:
            document = self.monitor.render(console.width, self.height, theme=CHANNEL.theme) if CHANNEL else self.monitor.render(console.width, self.height)
            self.rows, self.line_hits = console.layout(document, False)
            self.top = min(self.top, max(0, len(self.rows) - self.height))
            return
        original = clean(self.document())
        if self.table_mode:
            # Do not parse the partial record at the text preview limit.
            data = original.rsplit("\n", 1)[0].rpartition("\n")[0] if self.truncated else original
            document, self.table_size = formats.table(data, self.ext, console.width)
            if document is not None:
                self.rows, self.line_hits = console.layout(document, False)
                if self.truncated:
                    self.table_size += " …"
                self.source_rows = {}
                self.line_width = self.width
                self.top = min(self.top, max(0, len(self.rows) - self.height))
                return
            self.table_mode = False
        text = original.expandtabs(4)
        if numbered and original:
            self.gutter = min(7, max(3, len(str(self.source_count or 1)) + 1))
            console.width = max(8, self.width - 3 - self.gutter)
        if self.ext in (".md", ".markdown"):
            document = Markdown(text, hyperlinks=False)
            # Rich prints "title (encoded URL)". Make both parts one target
            # and disambiguate repeated titles with different destinations.
            self.links = list(link_pairs(document, text))
            self.rows, self.line_hits = console.layout(document, bool(self.links))
            self.source_rows = {}
        else:
            document = formats.source(text, self.ext)
            self.rows, self.line_hits = console.layout(
                document, bool(self.links), track_lines=True
            )
            self.source_rows = console.line_rows
            if self.gutter:
                self.row_numbers = [None] * len(self.rows)
                for number, (first, end) in self.source_rows.items():
                    if not self.source_count or number <= self.source_count:
                        self.line_labels[first] = number
                        self.row_numbers[first:end] = [number] * (end - first)
        self.line_width = self.width
        if self.focus_rows and self.focus_line is not None and self.pending_line is None:
            span, _, _ = self._resolve_line(self.focus_line)
            self.focus_rows = range(*span)
        self.top = min(self.top, max(0, len(self.rows) - self.height))

    def _resolve_line(self, line):
        if self.source_rows:
            max_line = max(self.source_rows)
            if self.source_count is not None:
                max_line = min(max_line, self.source_count)
            clamped = max(1, min(line, max_line))
            return self.source_rows[clamped], clamped, self.truncated and line > max_line
        raw_lines = clean(self.document()).splitlines()
        total = self.source_count or max(1, len(raw_lines))
        clamped = max(1, min(line, total))
        approx = min(len(self.rows) - 1, int((clamped - 1) * len(self.rows) / total))
        snippet = raw_lines[clamped - 1].lstrip("#>-*+ `").strip()[:40] if raw_lines else ""
        if snippet:
            plain_rows = [plain(r) for r in self.rows]
            hits = [i for i, r in enumerate(plain_rows) if snippet in r]
            if hits:
                approx = min(hits, key=lambda i: abs(i - approx))
        return (approx, approx + 1), clamped, self.truncated and line > total

    def _apply_pending_line(self):
        requested = self.pending_line
        self.pending_line = None
        if requested is None or not self.rows:
            return
        start = CHANNEL.reading.position(self) if CHANNEL else None
        span, clamped, beyond = self._resolve_line(requested)
        self.match = None
        self.focus_line = clamped
        self.focus_rows = range(*span)
        self.top = max(0, min(span[0] - self.height // 3, len(self.rows) - self.height))
        self.notice = (
            f"L{requested} · " + tr("超出预览范围 · o 打开原件")
            if beyond
            else tr("行 ") + str(clamped)
        )
        self.dirty = True
        if start:
            CHANNEL.reading.moved(start, self)

    def goto_line(self, line):
        if not line or line < 1 or self.directory or self.monitor or self.web:
            return
        if self.browsing:
            self.toggle_tree()
        if self.paged and not self.text:
            self.text = True
            self.was_text = False
        if not self.text:
            return
        if self.table_mode or (self.focus_line is None and self.ext in formats.LEXERS):
            self.table_mode = False
            self.line_width = 0
        self.visual = None
        self.pending_line = int(line)
        self.focus_line = int(line)
        self.dirty = True
        if self.rows and self.height > 1:
            if getattr(self, "line_width", 0) != self.width:
                self.lines()
            self._apply_pending_line()

    def toggle_table(self):
        self.table_mode = not self.table_mode
        self.top = 0
        self.rows = []
        self.visual = self.match = self.focus_line = self.pending_line = None
        self.focus_rows = ()
        self.notice = self.search = ""
        self.dirty = True

    def release_raster(self):
        self.viewport.release()
        if self.ext == ".pdf":
            self._raster_page = None
            (self.tmp / "page.ppm").unlink(missing_ok=True)

    def profile(self):
        return self.quality.profile(REMOTE, self.motion.upgrade is not None)

    def picture(self):
        if self.ext == ".pdf":
            if not hasattr(self, "pdf_pages"):
                info = run("pdfinfo", self.src, LC_ALL="C")
                count = re.search(rb"(?m)^Pages:\s*(\d+)", info)
                if not count or int(count[1]) < 1:
                    raise ValueError("Missing PDF page count")
                self.pdf_pages = int(count[1])
                self.total = self.pdf_pages
            self.page = min(self.page, self.total - 1)
            profile = self.profile()
            resolution = min(profile.pdf, 1650) if self.viewport.zoom == 1 else profile.pdf
            if profile.label == "HD" and self.viewport.level:
                resolution = 3300  # retain the extra sampling for magnified text
            # Poppler's default PPM contains the same RGB pixels as PNG.
            # Keep only the current page, even across zoom and pan operations.
            dst = self.tmp / "page.ppm"
            key = self.page, resolution
            if getattr(self, "_raster_page", None) != key or not dst.is_file():
                self._raster_page = None
                number = str(self.page + 1)
                run("pdftoppm", "-f", number, "-l", number, "-scale-to",
                    str(resolution), "-singlefile", self.src, dst.with_suffix(""))
                self._raster_page = key
            return dst
        if self.paged:
            self.total, image, self.interactive_html = render.html_page(
                self.src, self.tmp, self.page, self.aspect()
            )
            self.page = min(self.page, self.total - 1)
            return image
        return self.src

    def aspect(self):
        w, h = graphics.cell
        return max(1, self.width - 3) * w / (max(1, self.height - 1) * h)

    def render_image(self):
        start = time.perf_counter()
        profile = self.profile()
        self.stats = ""
        self.metrics = None
        if IN_TMUX and SIDE_UI and graphics.mode != "symbols":
            # Query on redraw, not just at pane creation: zoom, font changes and
            # SSH resizes can change the client grid while tabs stay alive.
            try:
                info = run(
                    "tmux",
                    "display-message",
                    "-p",
                    "-t",
                    os.environ["TMUX_PANE"],
                    "#{sixel_support}|#{client_termfeatures}|#{window_cell_width}|#{window_cell_height}"
                    "|#{client_cell_width}|#{client_cell_height}",
                    timeout=2,
                )
                graphics.tmux_info(info.decode("ascii"))
            except (OSError, KeyError, subprocess.SubprocessError, ValueError):
                graphics.sixel = graphics.mode == "sixel"
        layer = getattr(CHANNEL, "layer", None)
        placement = layer.geometry(self.width, self.height + 4) if layer else None
        if placement:
            graphics.cell = placement[2:]
        key = (
            self.page,
            self.width,
            self.height,
            HOST.offset if HOST else 0,
            graphics.sixel,
            graphics.cell,
            placement,
            profile,
            self.region,
            self.viewport.key,
        )
        if not self.viewport.level:
            self.viewport.release()
        if key in self.cache:
            self.image_mode, self.total, payload, self.surface = self.cache[key]
            self.record_frame(payload, start, None)
            return payload
        path = self.picture()
        width, height = self.width - 3, self.height - 1
        size = graphics_lib.pixel_box(width, height, graphics.cell)
        if placement:
            row, col, cw, ch = placement
            size = min(2400, width*cw), min(2160, height*ch)
        if not placement and not graphics.sixel:
            # Match a character grid, retaining extra samples for Chafa.
            size = min(size[0], width * 4), min(size[1], height * 8)
        dest = self.tmp / "viewport.png"
        output = io.BytesIO() if placement else dest
        path = self.viewport.prepare(
            path, output, size, self.ext == ".pdf", graphics.sixel and not placement,
            profile=profile, region=self.region,
        )
        prepared = self.viewport.encode_started or time.perf_counter()
        self.image_mode = ""
        self.surface = None
        if placement and path is output:
            from yanzi_cli.preview.kitty import frame as kitty_frame
            try:
                cells = None
                if self.viewport.display_size:
                    x, y = self.viewport.display_size
                    cells = max(1, round(x / cw)), max(1, round(y / ch))
                data = kitty_frame(output.getvalue(), layer.image_id, row, col, cells)
                if layer.geometry(self.width, self.height+4) == placement:
                    self.image_mode = "Kitty"
                    if not cells:
                        pixels = self.viewport.output_size
                        cells = pixels[0]/cw, pixels[1]/ch
                    self.surface = (*cells, self.viewport.bounds)
            except (OSError,ValueError):
                pass
            if not self.image_mode:
                # Resized during encoding. The fallback encoder needs a path.
                dest.write_bytes(output.getbuffer())
                path = dest
        if not self.image_mode and graphics.sixel:
            try:
                data = graphics_lib.sixel_frame(
                    run, path, width, height, graphics.cell, profile.work
                )
                self.image_mode = "Sixel"
                if self.viewport.bounds:
                    w, h = self.viewport.output_size
                    self.surface = (w / graphics.cell[0], h / graphics.cell[1], self.viewport.bounds)
            except (OSError, subprocess.SubprocessError, ValueError):
                self.notice = "Sixel 编码失败，已切换字符显示"
        if self.image_mode:
            payload = at(4, 2).encode() + data
        else:
            try:
                data = run(
                    "chafa",
                    "--probe=off",
                    "--polite=on",
                    "--passthrough=none",
                    "--animate=off",
                    "--threads=2",
                    "--scale=max",
                    f"--size={width}x{height}",
                    "--align=left,top",
                    "--dither=none",
                    "-f",
                    "symbols",
                    f"--work={profile.work}",
                    "-c",
                    profile.colors,
                    path,
                    YANZI_REMOTE="0",
                )
            except (OSError, subprocess.SubprocessError):
                from yanzi_cli.preview.render import blocks
                data = blocks(
                    path, width, height
                )
            lines = data.splitlines()[:height]
            if lines and self.viewport.bounds:
                cols = cell_len(plain(lines[0].decode(errors="replace")))
                self.surface = (max(1, cols), len(lines), self.viewport.bounds)
            payload = b"".join(
                at(4 + n, 2).encode() + line
                for n, line in enumerate(lines)
            )
        self.record_frame(payload, start, prepared)
        if len(self.cache) >= 5:
            self.cache.pop(next(iter(self.cache)))
        self.cache[key] = (self.image_mode, self.total, payload, self.surface)
        return payload

    def record_frame(self, payload, start, prepared):
        if not self.quality.prefs["diagnostics"]:
            return
        now = time.perf_counter()
        total = round((now - start) * 1000, 2)
        encode = round((now - prepared) * 1000, 2) if prepared else 0
        self.metrics = dict(
            mode=self.image_mode or "symbols", quality=self.profile().label,
            cache=prepared is None, render_ms=total, encode_ms=encode,
            payload_bytes=len(payload),
        )
        cost = "cache" if prepared is None else f"{total:.0f}ms enc {encode:.0f}ms"
        self.stats = f"{cost} {len(payload)/1024:.1f}KiB"

    def bar(self, row, text, style):
        emit(
            at(row)
            + style
            + set_cell_size(" " + clean(text).replace("\n", " "), self.width - 1)
            + RESET
        )

    def footer(self):
        if self.browsing:
            pos = f"{self.tree.index + 1}/{len(self.tree.rows)}"
            tips = self.tree.warning or "Enter 打开  h/l 折叠/展开  ⌫ 上层"
        elif self.text:
            pos = f"{self.top + 1}–{min(len(self.rows), self.top + self.height)}/{len(self.rows)}"
            if self.gutter and self.source_count:
                lines = [n for n in self.row_numbers[self.top:self.top + self.height] if n]
                if lines:
                    pos = f"{lines[0]}–{lines[-1]}/{self.source_count}"
            if self.table_size:
                pos += f"  ·  {self.table_size}"
            tips = "j/k 滚动   / 查找" + ("   v 版面" if self.paged else "")
        else:
            pos = (
                f"{self.page + 1}/{self.total}"
                if self.paged
                else self.ext.upper().lstrip(".")
            )
            if self.ext == ".pdf" and not self.viewport.trim:
                pos += " " + tr("原页")
            if self.viewport.level:
                pos += f" {self.viewport.zoom:g}×"
            pos += " · " + (self.image_mode or tr("字符"))
            pos += " · " + ("Auto/" if self.quality.mode == "auto" else "") + self.profile().label
            if self.quality.prefs["diagnostics"]:
                pos = self.stats + " · " + pos
            tips = ("↑↓ 翻页  v 正文   " if self.paged else "") + (
                "f 放大" if HOST or NATIVE or IN_TMUX else "q 退出"
            )
            if not IN_TMUX:
                tips += "  i 切换显示"
        if SIDE_UI:
            tips = ""
            if not self.text and not self.browsing and len(self.tabs.items) > 1:
                pos += f"   H/L  {self.tabs.index + 1}/{len(self.tabs.items)}"
            if self.visual is not None and not getattr(self.visual, 'dragged', False):
                pos = "Visual  " + (
                    tr("V 行") if self.visual.linewise else tr("v 字符")
                )
        sub = (
            ("/ " + self.query + "▏")
            if self.query is not None
            else tr(self.notice) or f"{pos}   {tips}"
        )
        if (self.query is None and self.visual is None and self.focus_line is not None
                and self.notice == tr("行 ") + str(self.focus_line)):
            sub = f"{self.notice} · {pos}"
        if (
            self.monitor
            and self.query is None
            and self.visual is None
            and not self.notice
        ):
            sub = tr(
                self.monitor.footer if self.monitor.entries else "Esc 返回    i 输入"
            )
        if CHANNEL:
            sub = SIDE_UI.toolbar(self, sub)
        self.bar(self.height + 4, sub, CHANNEL.theme.label if CHANNEL else "\033[38;5;116m")
        if CHANNEL:
            CHANNEL.hints(
                SIDE_UI.status(self),
                paged=self.paged and not self.text and self.total > 1
                and self.query is None and self.visual is None and not self.monitor,
            )
            return
        tail = (
            "t 目录 c 复制 o 外部 x 关页 Alt+P 隐藏 q 退出 ?"
            if (NATIVE or HOST) and self.width >= 49
            else "t 目录  c 复制  o 外部  x 关页  q 退出  Alt+H"
            if self.width >= 50
            else "t 目录  c 复制  o 外部  q 退出  Alt+H"
            if self.width >= 42
            else "t 树 c 复制 o 外部 q 退出 ?"
        )
        if REMOTE or not DESKTOP:
            tail = tail.replace(" o 外部", "")
        self.bar(
            self.height + 5,
            tail if self.tabs.bar else "",
            "\033[1;38;5;153;48;5;24m" if self.tabs.bar else RESET,
        )

    def draw(self):
        global frame
        self.dirty = False
        frame = bytearray()
        self.metrics = None
        try:
            self.compose()
        finally:
            ready, frame = frame, None
        if CHANNEL:
            if not self.text and not self.browsing:
                # Never interrupt an in-flight escape sequence. Drop only a
                # complete, unsent frame if input arrived during preparation.
                discarded = CHANNEL.frame_obsolete()
                if self.metrics:
                    quality.log_frame(self.metrics, 0 if discarded else len(ready))
                if discarded:
                    self.dirty = True
                    return
            CHANNEL.layer.clear()
            if not self.text and not self.browsing and self.image_mode == "Kitty":
                CHANNEL.layer.marker.touch(mode=0o600)
                CHANNEL.layer.visible = True
        emit(ready)

    def compose(self):
        self.width, h = HOST.box if HOST else os.get_terminal_size()
        self.height = max(1, h - (4 if SIDE_UI else 5))
        if self.hints and self.last_size != (self.width, h):
            self.hints = None
            self.notice = "链接已变化，请重新按 f"
        if self.visual and getattr(self, "line_width", self.width) != self.width:
            self.visual = None
            self.notice = "窗口宽度变化 · 已清除选区"
        emit("\033[0m" + at(1))
        if (
            (not self.text and not self.browsing)
            or not getattr(self, "was_text", False)
            or getattr(self, "last_size", None) != (self.width, h)
        ):
            if HOST:
                emit("".join(at(i) + "\033[K" for i in range(1, h + 1)))
            else:
                emit("\033[2J\033[H")
        if (DESKTOP or self.image_mode or graphics.sixel) and not getattr(
            self, "was_text", False
        ):
            # Some Konsole versions keep Sixel pixels under empty lines after ED 2.
            # Explicitly overwrite each cell when leaving the image layer.
            emit("".join(at(i) + " " * self.width for i in range(1, h + 1)) + at(1))
        self.last_size = (self.width, h)
        self.was_text = self.text or self.browsing
        if self.width < 15 or h < 9:
            emit("q close")
            return
        if self.browsing:
            title = tr("目录  ") + str(self.tree.current)
        elif self.monitor:
            title = self.monitor.title
        elif self.note:
            title = f"✦ {tr('临时')}   {self.note}   ·   {self.ext[1:]}"
        elif self.web:
            title = self.key
        else:
            size = self.meta.st_size
            amount = f"{size} B" if size < 1024 else f"{size / 1024:,.0f} KiB"
            title = f"{amount}   {self.src.name}   ·   {self.src.parent.name}"
        if self.browsing:
            self.show_tree()
        else:
            try:
                if self.text:
                    self.show_document()
                else:
                    emit(self.render_image())
            except (
                ImportError,
                OSError,
                subprocess.SubprocessError,
                ValueError,
                IndexError,
                AttributeError,
                zipfile.BadZipFile,
                RuntimeError,
            ) as exc:
                self.image_mode = ""
                self.surface = None
                fallback = False
                if self.paged and not self.text:
                    self.text = True
                    try:
                        self.show_document()
                        fallback = True
                    except (OSError, subprocess.SubprocessError, ValueError):
                        self.text = False
                self.notice = self.preview_hint(feedback.reason(exc), text=fallback)
                if not fallback:
                    self.bar(4, self.notice, RESET)
            else:
                if self.interactive_html and not self.text:
                    # Leave page controls and the current page visible in the footer.
                    room = self.width - 5 - cell_len(self.src.name)
                    if room >= 18:
                        title = self.src.name + " · " + self.preview_hint("static", width=room)
                    else:
                        title = self.preview_hint("static") + " · " + self.src.name
        if (SIDE_UI and self.text and self.visual and getattr(self.visual, "dragged", False)
                and getattr(CHANNEL, "text_press", None)):
            # Keep tmux from resetting the mouse protocol mid-gesture.
            return
        # Restore the two reserved rows after the raster, including on tab switches.
        self.tabs.header(self.width)
        self.bar(2, title, CHANNEL.theme.dim if CHANNEL else "\033[38;5;109m")
        self.footer()

    def copy_path(self):
        value = str(self.subject)
        if REMOTE or not DESKTOP:
            import base64

            payload = base64.b64encode(value.encode("utf-8"))
            emit(b"\x1b]52;c;" + payload + b"\x07")
            self.notice = "已请求终端复制路径 (OSC 52)"
            return
        import dbus

        try:
            obj = dbus.SessionBus().get_object(
                "org.kde.klipper", "/klipper", introspect=False
            )
            dbus.Interface(obj, "org.kde.klipper.klipper").setClipboardContents(
                value, signature="s", timeout=1
            )
        except dbus.DBusException:
            cmd = (
                ["/usr/bin/wl-copy"]
                if os.getenv("WAYLAND_DISPLAY")
                and shutil.which("wl-copy", path="/usr/bin")
                else ["/usr/bin/xclip", "-selection", "clipboard", "-in"]
            )
            try:
                subprocess.run(
                    cmd,
                    input=value.encode(),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=True,
                )
            except (OSError, subprocess.SubprocessError):
                self.notice = "复制失败，请检查系统剪贴板"
                return
        self.notice = tr("已复制路径  ") + (
            self.subject.name if isinstance(self.subject, Path) else self.src.name
        )

    def preview_hint(self, code, *, text=False, width=None):
        return feedback.message(
            code, self.width - 2 if width is None else width,
            desktop=self.can_open(), keys=getattr(CHANNEL, "keys", None), text=text,
        )

    def can_open(self):
        local_ui = (
            SIDE_UI
            and not os.getenv("SSH_CLIENT")
            and (os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY"))
        )
        return not REMOTE and os.getenv("YANZI_CLIENT_WEB") != "1" and bool(DESKTOP or local_ui)

    def open(self, ask=False):
        if self.note:
            self.notice = "临时卡片没有文件路径"
            return
        if not self.can_open():
            self.notice = "当前终端不启动外部程序，按 c 复制路径"
            return
        target = self.subject
        if (
            not ask
            and isinstance(target, str)
            and (open_web := OPEN_WEB)
        ):
            self.notice = open_web(target)
            return
        try:
            self.notice = targets.desktop(
                target,
                original=self.meta if target == self.key else None,
                ask=ask,
                follow_desktop=bool(SIDE_UI),
            ) or ("请选择打开程序" if ask else "已请求系统打开")
        except ImportError:
            self.notice = "缺少桌面选择器支持，按 c 复制路径"
        except FileNotFoundError:
            self.notice = "找不到文件或指定的程序，请检查打开方式"
        except (OSError, ValueError, TypeError):
            self.notice = "文件已变更、不可打开或桌面服务不可用"

    @property
    def subject(self):
        if self.note:
            return None
        return self.tree.current if self.browsing else self.key

    def toggle_tree(self):
        if self.web:
            self.notice = "网页没有本地目录"
            self.footer()
            return
        if not self.tree:
            self.tree = content.FileTree(self.src)
        if not self.directory:
            self.browsing = not self.browsing
        else:
            self.tree.refresh(self.tree.current)
        self.dirty = True
        self.was_text = False
        self.notice = ""
        self.query = None
        self.search = ""

    def visible_links(self, web_only=False):
        """Map logical spans to the visible Rich fragments, even after wrapping."""
        cache = {}
        for i, spans in enumerate(self.line_hits[self.top : self.top + self.height]):
            for left, right, line, start in spans:
                if line not in cache:
                    cache[line] = list(
                        targets.link_spans(
                            line, self.link_base, self.links, web_only
                        )
                    )
                stop = start + targets.offset(line[start:], right - left)
                for a, b, target in cache[line]:
                    first, last = max(a, start), min(b, stop)
                    if first < last:
                        col = left + cell_len(line[start:first])
                        yield 3 + i, 1 + self.gutter + col, target, line[first:last]

    def show_document(self):
        if not self.rows or getattr(self, "line_width", 0) != self.width:
            self.lines()
            self.line_width = self.width
        if self.pending_line is not None:
            self._apply_pending_line()
        # Only repaint rows whose selection changed during a continuous drag.
        # A new view, resize, scroll or release always gets a complete frame.
        dragging = SIDE_UI and self.visual and getattr(self.visual, "dragged", False)
        previous = getattr(self, "_drag_rows", None)
        state = (self.visual, self.width, self.height, self.top)
        delta = dragging and previous and previous[0] == state
        spans = []
        for i in range(self.height):
            idx = self.top + i
            if dragging:
                span = self.visual.span(idx)
                spans.append(span)
                if delta and previous[1][i] == span:
                    continue
            s = self.rows[idx] if idx < len(self.rows) else ""
            mark = self.visual.paint(idx) if self.visual is not None else None
            # The gutter belongs to the terminal, never to search or copied text.
            prefix = ""
            if self.gutter:
                n = self.line_labels.get(idx, "")
                prefix = f"\033[38;5;245m{n:>{self.gutter-1}} " + RESET
            if idx == 0 and self.meta and self.meta.st_size == 0:
                # Display only. Searching and copying still see an empty document.
                s = "\033[2m" + set_cell_size(tr("(空文件)"), self.width - 2)
            elif mark is not None:
                s = mark
            elif (self.search and self.match == idx) or idx in self.focus_rows:
                style = "\033[30;48;5;222m"
                if not (self.search and self.match == idx):
                    style = CHANNEL.theme.selected if CHANNEL else "\033[30;48;5;153m"
                s = style + set_cell_size(plain(s), max(1,self.width-2-self.gutter))
            emit(at(4 + i, 2) + "\033[K" + prefix + s + RESET)
        self._drag_rows = (state, spans) if dragging else None
        if (
            not self.visual
            and not self.monitor
            and (web_link := CLIENT_LINK)
        ):
            for row, col, target, label in self.visible_links(web_only=True):
                if web_link(target):
                    emit(
                        at(row + 1, col + 1)
                        + f"\033]8;;{target}\033\\\033[4m{label}{RESET}\033]8;;\033\\"
                    )
        if self.hints:
            lines = ["", "", ""] + [
                " " * (1 + self.gutter) + plain(s) for s in self.rows[self.top : self.top + self.height]
            ]
            emit("".join(self.hints.marks(self.width, lines)))

    def show_tree(self):
        t = self.tree
        t.adjust(self.height)
        for r in range(self.height):
            i = t.top + r
            label = t.text(i) if i < len(t.rows) else ""
            style = (
                "\033[1;38;5;231;48;5;24m"
                if t.index == i
                else "\033[38;5;116m"
                if i < len(t.rows) and t.rows[i][2]
                else "\033[38;5;252m"
            )
            self.bar(r + 4, label, style)

    def find(self, step, reset=False):
        if not self.search:
            return
        start = CHANNEL.reading.position(self) if CHANNEL else None
        if self.browsing:
            lines = [str(p.name) for p, _, _ in self.tree.rows]
            index = self.tree.index
        else:
            if not self.text:
                self.text = True
                self.was_text = False
            if not self.rows or getattr(self, "line_width", 0) != self.width:
                try:
                    self.lines()
                    self.line_width = self.width
                except (OSError, ValueError, subprocess.SubprocessError):
                    self.notice = "无法提取正文"
                    self.footer()
                    return
            lines = list(map(plain, self.rows))
            index = self.top if self.match is None else self.match
        hits = [
            i
            for i, line in enumerate(lines)
            if self.search.casefold() in line.casefold()
        ]
        self.dirty = True
        if not hits:
            self.notice = tr("未找到 ") + self.search
            self.match = None
            return
        choices = hits if step > 0 else hits[::-1]
        idx = next(
            (n for n in choices if (n - index) * step >= (0 if reset else 1)),
            choices[0],
        )
        self.focus_rows = ()
        self.match = idx
        self.notice = (
            f"{hits.index(idx) + 1}/{len(hits)}  {self.search}    n 下一个  N 上一个"
        )
        if self.browsing:
            self.tree.index = idx
        else:
            self.top = max(0, min(idx - self.height // 3, len(lines) - self.height))
            if start:
                CHANNEL.reading.moved(start, self)

    def query_key(self, key):
        if key in (b"\x1b", b"\x03"):
            self.query = None
        elif key in (b"\r", b"\n"):
            self.search = self.query
            self.query = None
            self.match = None
            self.find(1, True)
        elif key in (b"\x08", b"\x7f"):
            self.query = self.query[:-1]
        elif key == b"\x15":
            self.query = ""
        elif key and key[0] >= 32 and len(self.query) < 128:
            self.query += key.decode("utf8", "ignore")
        self.footer()

    def follow(self, target):
        if not target:
            return
        line = None
        if isinstance(target, targets.FileTarget):
            target, line = target.path, target.line
        if isinstance(target, Path) and target.is_symlink():
            try:
                target = target.resolve(strict=True)
            except (OSError, RuntimeError):
                self.notice = "链接无效"
                self.footer()
                return
        if isinstance(target, str) and (open_web := OPEN_WEB):
            self.notice = open_web(target)
            self.footer()
            return
        if self.tabs.add(target, line=line) and CHANNEL:
            CHANNEL.activate()

    def mouse(self, button, x, y):
        if not 4 <= y < self.height + 4 or button not in (0, 16):
            return
        if self.browsing:
            i = self.tree.top + y - 4
            if i >= len(self.tree.rows):
                return
            self.tree.index = i
            self.notice = ""
            self.dirty = True
            self.follow(self.tree.action("toggle"))
        elif self.text:
            pos = self.top + y - 4
            if pos >= len(self.rows):
                return
            col = x - 2 - self.gutter
            if col < 0:
                return
            for left, right, line, start in self.line_hits[pos]:
                if left <= col < right:
                    col = cell_len(line[:start]) + col - left
                    break
            else:
                line = plain(self.rows[pos])
            choices = targets.local_click(line, col, self.link_base, self.links)
            if self.web:
                choices = [v for v in choices if isinstance(v, str)]
            if len(choices) == 1:
                self.follow(choices[0])
            elif len(choices) > 1:
                self.notice = "该标题有多个目标，请选择明确的链接"
                self.footer()

    def tree_key(self, key):
        t = self.tree
        if key in (b"h", b"l", b".", b"r", b"\x7f", b"\x08", b"\r", b"\n", b" "):
            action = {
                b"h": "collapse",
                b"l": "expand",
                b".": "dot",
                b"r": "reload",
                b"\x7f": "parent",
                b"\x08": "parent",
                b" ": "toggle",
            }.get(key, "enter")
            self.dirty = True
            self.follow(t.action(action))
            return True
        return False

    def page_step(self, step):
        if self.paged and not self.text:
            page = max(0, min(self.page + step, self.total - 1))
            if page != self.page:
                self.motion.change(self.quality.prefs)
            self.dirty |= page != self.page
            self.page = page

    def navigation(self, key):
        if CHANNEL and not self.text:
            # Zoomed panning is handled by the Side action dispatcher.
            if key in (b"g", b"G"):
                self.page_step(-self.total if key == b"g" else self.total)
            return
        total = (
            len(self.tree.rows)
            if self.browsing
            else len(self.rows)
            if self.text
            else self.total
        )
        n = self.height
        if key in (b"g", b"\x1b[H"):
            n = -total
        elif key in (b"G", b"\x1b[F"):
            n = total
        elif key in (b"j", b"\x1b[B"):
            n = 1
        elif key in (b"k", b"\x1b[A"):
            n = -1
        elif key.startswith(b"\x1b[<65;"):
            n = 4
        elif key.startswith(b"\x1b[<64;"):
            n = -4
        elif key in (b"d", b"\x04"):
            n = self.height // 2
        elif key in (b"u", b"\x15"):
            n = -(self.height // 2)
        elif key in (b"\x1b[5~", b"\x1b[D", b"\x02"):
            n = -self.height
        elif key not in (b"\x1b[6~", b"\x1b[C", b" ", b"\x06"):
            return
        if self.browsing:
            old = self.tree.index
            self.tree.move(n)
            self.dirty = self.dirty or old != self.tree.index
        elif self.text:
            old = self.top
            self.top = max(0, min(self.top + n, len(self.rows) - self.height))
            self.dirty = self.dirty or old != self.top
        else:
            step = (
                n if key in (b"g", b"G", b"\x1b[H", b"\x1b[F") else (1 if n > 0 else -1)
            )
            self.page_step(step)

    def handle(self, key):
        self.notice = ""
        if key in (b"f", b"\x1bf"):
            if HOST:
                HOST.zoom_side()
            elif NATIVE:
                from yanzi_cli.preview.konsole_pane import zoom as konsole_pane_zoom
                konsole_pane_zoom(
                    self.ref["split"], self.ref["view"], self.ref["leftview"]
                )
            elif IN_TMUX:
                run("tmux", "resize-pane", "-Z", "-t", os.environ["TMUX_PANE"])
            else:
                self.notice = "已占满终端"
            self.dirty = True
        elif key == b"\x1b" and (self.search or (self.browsing and not self.directory)):
            if self.search:
                self.search = ""
                self.match = None
                self.dirty = True
            else:
                self.toggle_tree()
        elif key in (b"q", b"\x1b", b"\x03"):
            return False
        elif key in (b"c", b"C", b"y"):
            self.copy_path()
            self.footer()
        elif key == b"o" or (SIDE_UI and key == b"O"):
            self.open(ask=key == b"O")
            self.footer()
        elif key in (b"t", b"\x1bd"):
            self.toggle_tree()
        elif key == b"/":
            if not (self.browsing or self.text or self.paged):
                self.toggle_tree()
            self.query = ""
            self.footer()
        elif key in (b"n", b"N"):
            self.find(1 if key == b"n" else -1)
        elif self.browsing and self.tree_key(key):
            pass
        elif key == b"i" and not (self.browsing or self.text or IN_TMUX):
            graphics.toggle()
            self.dirty = True
        elif key == b"v" and self.paged and not self.browsing:
            self.text = not self.text
            self.dirty = True
        else:
            self.navigation(key)
        return True


class Tabs:
    """One renderer per document so page, scroll and text mode survive a switch."""

    def __init__(self, temp, ref):
        self.channel = CHANNEL
        self.temp = temp
        self.ref = ref
        self.items = []
        self.index = -1
        self.hits = []
        self.browser = BROWSER(self, Viewer, content) if CHANNEL else None
        self.targets = targets

    @property
    def available(self):
        return bool(self.items or (self.browser and self.browser.active))

    @property
    def current(self):
        if self.browser and self.browser.active:
            return self.browser
        return self.items[self.index]

    def dispatch(self, action):
        if self.available:
            SIDE_UI.dispatch(self, action)

    def select(self, index):
        index %= len(self.items)
        browsing = self.browser and self.browser.active
        if browsing:
            self.browser.active = False
        if index == self.index and not browsing:
            if self.channel:
                self.channel.reading.refresh_changed(self, explicit=True)
            return
        if self.index >= 0:
            # Keep the most recent rendered frame, not five large images for every tab.
            prev = self.current
            prev.release_raster()
            prev.motion.reset()
            prev.anchor = None
            prev.marking = False
            prev.hints = prev.recent_selection = None
            if SIDE_UI and prev.query is not None:
                prev.query = None
                run("tmux", "set", "-p", "-t", os.environ["TMUX_PANE"], "@editing", "0")
            prev.cache = {
                k: data
                for k, data in prev.cache.items()
                if k[:3] == (prev.page, prev.width, prev.height) and k[-1] == prev.viewport.key
            }
        self.index = index
        if self.channel:
            self.channel.reading.refresh_changed(self, explicit=True)
            self.channel.reading.select(self.current)
        if self.current.monitor:
            self.current.monitor.due = 0
        self.current.notice = ""
        self.current.was_text = False
        self.current.dirty = True

    def note(self, project, title, body, extension):
        # Display label only. Never join an agent-supplied title to a real path.
        label = Path("✦ " + title.replace("/", "∕"))
        index = next((i for i, v in enumerate(self.items) if v.note == title), None)
        prev = self.items[index] if index is not None else None
        folder = prev.tmp if prev else tempfile.mkdtemp(dir=self.temp)
        view = Viewer(label, folder, note=title)
        view.tabs, view.ref = self, self.ref
        view.link_base = project
        view.ext = "." + extension
        view.table_mode = view.ext in formats.DELIMITERS
        view.body = body.replace("\r\n", "\n").replace("\r", "\n")
        view.source_count = len(view.body.splitlines())
        if prev is None:
            index = len(self.items)
            self.items.append(view)
        else:
            self.items[index] = view
            if self.channel:
                self.channel.reading.close(prev, index)
        self.select(index)
        if self.channel and view not in self.channel.reading.visited:
            self.channel.reading.select(view)

    def add(self, src, activate=True, monitor=None, line=None):
        if CHANNEL and not monitor and isinstance(src, Path):
            if (
                not src.is_absolute()
                or not os.access(src, os.R_OK)
                or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in str(src))
            ):
                return False
            if src.is_dir():
                if not os.access(src, os.X_OK):
                    return False
                CHANNEL.browse(self, src)
                return self.browser.active
        for i, item in enumerate(self.items):
            if (monitor and item.monitor and monitor.sid == item.monitor.sid) or (
                not monitor and not item.monitor and item.key == src
            ):
                if activate:
                    if item.browsing and not item.directory:
                        item.toggle_tree()
                    self.select(i)
                if line is not None:
                    item.goto_line(line)
                return True
        try:
            if (
                not monitor
                and isinstance(src, Path)
                and (src.is_symlink() or not (src.is_dir() or src.is_file()))
            ):
                return
            item = Viewer(src, tempfile.mkdtemp(dir=self.temp), monitor)
        except (OSError, subprocess.SubprocessError):
            return
        if (
            CHANNEL
            and item.paged
            and CHANNEL.prefs["pdf_text" if item.ext == ".pdf" else "html_text"]
        ):
            item.text = True
        item.tabs = self
        item.ref = self.ref
        self.items.append(item)
        if activate:
            self.select(len(self.items) - 1)
        if line is not None:
            item.goto_line(line)
        return True

    def close(self, index):
        item = self.items.pop(index)
        if self.channel:
            self.channel.reading.close(item, index)
        shutil.rmtree(item.tmp, ignore_errors=True)
        if not self.items:
            self.index = -1
            self.hits.clear()
            if self.channel:
                self.channel.hide(empty=True)
                return True
            return False
        if index == self.index:
            self.index = -1
            self.select(min(index, len(self.items) - 1))
        else:
            if index < self.index:
                self.index -= 1
            self.header(self.current.width)
        return True

    def header(self, width):
        self.hits = []
        n = len(self.items)
        more = (
            (" " + SIDE_UI.binding(CHANNEL.keys, "tab.more") + f" +{n - 4} ")
            if CHANNEL and n > 4
            else ""
        )
        available = width - 1 - cell_len(more)
        if not n:
            emit(at(1) + set_cell_size(tr("目录  "), width - 1))
            return
        # Even the narrowest supported split should show a neighbouring tab.
        count = min(n, max(1 if available < 15 else 2, available // 13))
        overflow = count < n
        start = min(max(0, self.index - count // 2), n - count)
        room = available - (4 if overflow else 0)
        col = 1

        def cell(text, w, style, hit):
            nonlocal col
            emit(
                at(1, col)
                + style
                + set_cell_size(clean(text).replace("\n", " "), w)
                + RESET
            )
            self.hits.append((col, col + w, hit))
            col += w

        edge = CHANNEL.theme.label if CHANNEL else "\033[1;38;5;159;48;5;23m"
        active = CHANNEL.theme.selected if CHANNEL else "\033[1;38;5;231;48;5;24m"
        if overflow:
            cell("‹ ", 2, edge, ("select", self.index - 1))
        for slot in range(count):
            i = start + slot
            w = room // count + int(slot < room % count)
            style = (
                active
                if i == self.index
                else "\033[38;5;252;48;5;237m"
            )
            if CHANNEL:
                tag = SIDE_UI.binding(CHANNEL.keys, f"tab.{i + 1}") if i < 4 else ""
                lead = (" " if w >= 9 else "") + (
                    tag + " " if tag and len(tag) < w - 3 else ""
                )
            else:
                lead = f" {i + 1} " if w >= 9 else f"{i + 1} "
            close_width = 2 if w >= 9 else 0
            name = self.items[i].src.name
            space = max(1, w - close_width - len(lead))
            if cell_len(name) > space:
                suffix = self.items[i].src.suffix
                if cell_len(suffix) > space - 3:
                    suffix = ""
                name = set_cell_size(name, space - cell_len(suffix) - 1) + "…" + suffix
            cell(lead + name, w - close_width, style, ("select", i))
            if close_width:
                cell("× ", close_width, style, ("close", i))
        if overflow:
            cell(" ›", 2, edge, ("select", self.index + 1))
        if more:
            cell(more, cell_len(more), edge, ("more", 0))

    def handle(self, key):
        if CHANNEL:
            SIDE_UI.handle(self, key)
            return True
        if (
            self.current.monitor
            and self.current.query is None
            and self.current.visual is None
            and self.current.monitor.handle(self, key)
        ):
            return True
        if key == b"\x1bp":
            if self.channel:
                self.channel.hide()
                return True
            if NATIVE:
                from yanzi_cli.preview import konsole_pane as api
                api.hide(api.window(), self.ref)
                return True
            if IN_TMUX:
                run("tmux", "select-pane", "-t", self.ref["left"])
                run("tmux", "resize-pane", "-Z", "-t", self.ref["left"])
                return True
            return False
        if key == b"\x1bb":
            self.bar = not self.bar
            self.current.dirty = True
            return True
        if key in (b"\x1bi", b"\x1br", b"\x1bs"):
            if NATIVE and key != b"\x1bs":
                from yanzi_cli.preview import konsole_pane as api
                win = api.window()
                api.restore(win, self.ref)
                win.setCurrentView(self.ref["leftview"])
            elif IN_TMUX and key != b"\x1bs":
                run("tmux", "select-pane", "-t", self.ref["left"])
            return True
        if key == b"\x1bh" or (key == b"?" and self.current.query is None):
            from yanzi_cli.preview.hotkeys import show as hotkeys_show
            hotkeys_show(side=True)
            self.current.was_text = False
            self.current.dirty = True
            return True
        if self.current.query is not None:
            self.current.query_key(key)
            return True
        if key == b"x":
            return self.close(self.index)
        if len(self.items) > 1 and (
            key in (b"\x1b[D", b"\x1b[C")
            or (not self.current.browsing and key in (b"h", b"l"))
        ):
            self.select(self.index + (-1 if key in (b"\x1b[D", b"h") else 1))
            return True
        mouse = re.fullmatch(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])", key)
        if mouse:
            button, x, y = map(int, mouse.groups()[:3])
            if mouse[4] == b"m":
                return True
            if y == 1:
                if button in (64, 65):
                    self.select(self.index + (-1 if button == 64 else 1))
                elif button == 0:
                    for left, right, (action, i) in self.hits:
                        if left <= x < right:
                            if action == "close":
                                return self.close(i)
                            self.select(i)
                            break
                return True
            if button not in (64, 65):
                if not self.current.monitor:
                    self.current.mouse(button, x, y)
                return True
        return self.current.handle(key)


def main():
    if CHANNEL:
        req = None
        ref = {"left": os.environ["YANZI_MAIN"], "paths": []}
    elif NATIVE:
        req = Path(sys.argv[2])
        sid = int(os.environ["KONSOLE_DBUS_SESSION"].split("/")[-1])
        for _ in range(50):
            ref = json.loads(req.read_text())
            if ref["session"] == sid:
                break
            time.sleep(0.025)
        else:
            return
        parent = ref["parent"]
    else:
        req = Path(sys.argv[2])
        ref = json.loads(req.read_text())
        parent = ref["parent"]
    saved = termios.tcgetattr(0)
    with tempfile.TemporaryDirectory(
        prefix="side-", dir=SIDE_CACHE
    ) as temp:
        tabs = Tabs(temp, ref)
        from yanzi_cli.preview.bar import default
        tabs.bar = (
            not SIDE_UI and default() == "on"
        )

        def update(info):
            for name in info["paths"]:
                tabs.add(location(name))

        update(ref)
        if not tabs.items and not CHANNEL:
            return

        def resized(*_):
            if not tabs.available:
                return
            v = tabs.current
            if getattr(v, "last_size", None) != os.get_terminal_size():
                v.dirty = True

        signal.signal(signal.SIGWINCH, resized)

        def stop(*_):
            raise SystemExit(0)

        signal.signal(signal.SIGHUP, stop)
        signal.signal(signal.SIGTERM, stop)
        try:
            tty.setraw(0)
            if IN_TMUX and req:
                req.with_suffix(".ready").write_text(str(ref["seq"]))
            tracking = "1002" if CHANNEL else "1000"
            emit(f"\033[?1049h\033[?25l\033[?{tracking}h\033[?1006h")
            pending = b""
            if not IN_TMUX and (probe := graphics.query()):
                emit(probe)
                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    if not select.select(
                        [0], [], [], max(0, deadline - time.monotonic())
                    )[0]:
                        break
                    part = os.read(0, 4096)
                    if not part:
                        return
                    pending += part
                    pending = re.sub(
                        rb"\033\[[0-?]*[ -/]*[@-~]",
                        lambda m: b"" if graphics.reply(m[0]) else m[0],
                        pending,
                    )
                    if graphics.sixel and not pending:
                        break
            while True:
                if CHANNEL:
                    if not pending and not CHANNEL.wait(tabs):
                        if CHANNEL.next_tabs is not None:
                            tabs, CHANNEL.next_tabs = CHANNEL.next_tabs, None
                        continue
                else:
                    if parent and not Path(f"/proc/{parent}").exists():
                        return
                    if not req.is_file():
                        return
                    new = json.loads(req.read_text())
                    if NATIVE and new["session"] != sid:
                        return
                    if new["seq"] != ref["seq"]:
                        update(new)
                        ref = new
                    v = tabs.current
                    if v.dirty:
                        v.draw()
                    if not pending and not select.select([0], [], [], 0.09)[0]:
                        continue
                data, pending = pending or os.read(0, 4096), b""
                if not data:
                    break
                if (
                    re.search(rb"\x1b(?:\[[0-?]*)?$", data)
                    and len(data) < 128
                    # tmux already decoded the client's Escape. Only wait for
                    # fragments of a local PTY write in the Side viewer.
                    and select.select([0], [], [], 0.025 if CHANNEL else 0.16)[0]
                ):
                    extra = os.read(0, 4096)
                    if not extra:
                        return
                    pending = data + extra
                    continue
                for key in re.findall(
                    rb"\x1bO[PQRS]|\x1b[irsfdhbp]|[\xc2-\xf4][\x80-\xbf]{1,3}|\x1b\[<\d+;\d+;\d+[Mm]|\x1b\[[0-?]*[ -/]*[@-~]|.",
                    data,
                    re.DOTALL,
                ):
                    if not tabs.available or (
                        CHANNEL and (CHANNEL.hidden or CHANNEL.active_agent)
                    ):
                        break
                    if graphics.reply(key):
                        tabs.current.dirty = True
                        continue
                    if not tabs.handle(key):
                        if CHANNEL and CHANNEL.clients:
                            CHANNEL.hide()
                            break
                        return
        finally:
            if CHANNEL:
                CHANNEL.layer.clear()
            try:
                emit(f"\030\033\\\033[0m\033[?1006l\033[?{tracking}l\033[?25h\033[?1049l")
            except OSError:
                pass
            try:
                termios.tcsetattr(0, termios.TCSANOW, saved)
                if (
                    req
                    and req.exists()
                    and json.loads(req.read_text()).get("seq") == ref["seq"]
                ):
                    req.unlink(missing_ok=True)
                    req.with_suffix(".ready").unlink(missing_ok=True)
                    if parent:
                        req.parent.rmdir()
            except (OSError, termios.error):
                pass


if __name__ == "__main__":
    main()
