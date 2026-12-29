"""Query the current terminal, without guessing from the SSH or desktop environment."""

import os
import re
import time


class Graphics:
    def __init__(self):
        self.mode = os.getenv("YANZI_IMAGE", "auto").lower()
        if self.mode not in ("sixel", "symbols"):
            self.mode = "auto"
        self.manual = False
        self.sixel = self.mode == "sixel"
        self.cell = (8, 16)
        self.asked = False

    def toggle(self):
        self.manual = True
        self.sixel = not self.sixel

    def tmux_info(self, info):
        """Use the attached terminal's negotiated capabilities, never outer DA probes."""
        if self.mode == "symbols" or self.manual:
            return
        support, features, width, height, *client = info.strip().split("|")
        w, h = int(width), int(height)
        if self.mode == "auto":
            self.sixel = False
        if not (2 <= w <= 80 and 4 <= h <= 160):
            return
        # tmux can report a synthetic 16x32 window grid even when the attached
        # terminal reports 0x0. A full-height raster then scrolls the tabs away.
        if client:
            cw, ch = map(int, client)
            if not (2 <= cw <= 80 and 4 <= ch <= 160):
                return
        # tmux scales window pixels to the client's cell size on output.
        self.cell = w, h
        if self.mode == "auto":
            self.sixel = support == "1" and "sixel" in features.split(",")

    def query(self):
        # CSI 16 t requests the cell size. XTSMGRAPHICS reads the Sixel palette size.
        # Avoid DA1: Codex has its own startup negotiation.
        if self.asked:
            return b""
        self.asked = True
        if self.mode == "symbols":
            return b""
        return b"\033[16t\033[?1;1;0S"

    def reply(self, key):
        if not self.asked or self.mode == "symbols":
            return False
        size = re.fullmatch(rb"\033\[6;(\d{1,6});(\d{1,6})t", key)
        if size:
            h, w = int(size[1]), int(size[2])
            if 2 <= w <= 80 and 4 <= h <= 160:
                self.cell = (w, h)
            return True
        palette = re.fullmatch(rb"\033\[\?1;(\d{1,3})(?:;(\d{1,6}))?S", key)
        if palette:
            if self.mode == "auto" and not self.manual:
                self.sixel = int(palette[1]) == 0 and int(palette[2] or 0) >= 2
            return True
        return False


def sixel_frame(render, path, columns, rows, cell, work=8):
    """Limit the raster to the pane. Never copy terminal modes from an encoder."""
    width, height = min(2400, columns * cell[0]), min(2160, rows * cell[1])
    # Chafa in pipe mode generally assumes 10x20. Verify the actual raster,
    # including the last six-pixel band, before writing to the terminal.
    grid = pixel_box(columns, rows, cell)
    cols, lines = grid[0] // 10, grid[1] // 20
    for _ in range(2):
        data = render(
            "chafa",
            "--probe=off",
            "--polite=on",
            "--passthrough=none",
            "--animate=off",
            "--threads=2",
            "--scale=max",
            f"--work={work}",
            "--bg=white",
            "--align=left,top",
            "--dither=none",
            "-f",
            "sixels",
            f"--size={cols}x{lines}",
            path,
            YANZI_REMOTE="0",
        )
        frame = re.fullmatch(
            rb"\033P[0-9;]*q\"1;1;([0-9]{1,6});([0-9]{1,6})[ -~]+\033\\[\r\n]*", data
        )
        if not frame:
            raise ValueError("Incomplete or unexpected Sixel frame")
        w, h = int(frame[1]), int(frame[2])
        if 0 < w <= width and 0 < h <= height - 5:
            return data.rstrip(b"\r\n")
        cols = max(1, cols * width // max(1, w))
        lines = max(1, lines * (height - 6) // max(1, h))
    raise ValueError("Image too large for pane")


def pixel_box(columns, rows, cell):
    """Reserve the final sixel band and align with Chafa's pipe-mode grid."""
    width, height = min(2400, columns * cell[0]), min(2160, rows * cell[1])
    return max(10, width // 10 * 10), max(20, (height - 6) // 20 * 20)


def open_image(path):
    """Enforce the same pixel limit before Pillow or the thumbnail encoder decodes."""
    from PIL import Image

    from yanzi_cli.preview.feedback import PreviewError

    try:
        source = Image.open(path)
    except Image.DecompressionBombError as exc:
        raise PreviewError("pixels") from exc
    if source.width * source.height > 48_000_000:
        source.close()
        raise PreviewError("pixels")
    return source


class Viewport:
    """One per document. Panning is relative to the available overflow."""

    levels = (1, 1.5, 2, 3, 4)
    directions = {
        "move.left": (-1, 0),
        "move.right": (1, 0),
        "move.up": (0, -1),
        "move.down": (0, 1),
    }

    def __init__(self):
        self.level = 0
        self.x = self.y = 0.5
        self.trim = True
        self.bounds = None
        self.release()

    def release(self):
        self._source = self._identity = None

    @property
    def zoom(self):
        return self.levels[self.level]

    @property
    def key(self):
        return self.level, self.x, self.y, self.trim

    def change(self, action):
        if action == "view.zoom_in":
            self.level = min(self.level + 1, len(self.levels) - 1)
        elif action == "view.zoom_out":
            self.level = max(0, self.level - 1)
        elif action in ("move.start", "cancel"):
            self.level = 0
        elif action == "view.trim":
            self.trim = not self.trim
        elif self.level and action in self.directions:
            dx, dy = self.directions[action]
            self.x = min(1, max(0, self.x + 0.25 * dx))
            self.y = min(1, max(0, self.y + 0.25 * dy))
        else:
            return False
        if not self.level:
            self.x = self.y = 0.5
        return True

    def raster(self, image, size, pdf=False):
        from PIL import Image, ImageFilter, ImageOps

        if image.getexif().get(274, 1) != 1:
            image = ImageOps.exif_transpose(image)
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        elif image.mode != "RGB":
            image = image.convert("RGB")
        if pdf and self.trim:
            bounds = image.convert("L").point([255] * 250 + [0] * 6).getbbox()
            if bounds:
                x, y, right, bottom = bounds
                pad = max(12, round(max(image.size) / 120))
                image = image.crop(
                    (
                        max(0, x - pad),
                        max(0, y - pad),
                        min(image.width, right + pad),
                        min(image.height, bottom + pad),
                    )
                )
        width, height = size
        scale = min(width / image.width, height / image.height) * self.zoom
        # Sample only the visible source rectangle. Even 4x never allocates
        # a bitmap larger than the output grid.
        w, h = min(image.width, width / scale), min(image.height, height / scale)
        x = (image.width - w) * self.x
        y = (image.height - h) * self.y
        self.bounds = (x / image.width, y / image.height, w / image.width, h / image.height)
        target = max(1, round(w * scale)), max(1, round(h * scale))
        view = image.resize(
            target,
            Image.Resampling.LANCZOS,
            box=(x, y, min(image.width, x + w), min(image.height, y + h)),
        )
        if scale < 1:
            view = view.filter(
                ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=3)
            )
        return view

    def prepare(self, path, dest, size, pdf=False, sixel=False, *, profile=None, region=None):
        from PIL import Image

        self.bounds = None
        self.encode_started = None
        self.display_size = None
        full_size = size
        if profile:
            size = profile.box(size)
        try:
            if not self.level:
                self.release()
            stat = path.stat()
            identity = (
                path,
                stat.st_dev,
                stat.st_ino,
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
            )
            if identity != self._identity:
                self.release()
                with open_image(path) as source:
                    pixels = source.width * source.height
                    # Repeated pans use the same decoded pixels. Limit this
                    # to the active document and avoid copying large images.
                    if self.level and pixels <= 12_000_000 and not pdf:
                        source.load()
                        self._source, self._identity = source.copy(), identity
                    else:
                        image = self.raster(source, size, pdf)
            if self._source is not None:
                image = self.raster(self._source, size, pdf)
        except OSError:
            # Chafa can read additional formats such as SVG.
            return path
        if region:
            from PIL import ImageDraw
            x, y, w, h = self.bounds
            left, top, right, bottom = region
            box = ((left-x)*image.width/w, (top-y)*image.height/h,
                   (right-x)*image.width/w, (bottom-y)*image.height/h)
            pen = ImageDraw.Draw(image)
            pen.rectangle(box, outline="#091221", width=6)
            pen.rectangle(box, outline="#ffb71c", width=4)
        self.encode_started = time.perf_counter()
        if sixel and profile and profile.label != "HD":
            # Fewer palette runs matter even when the pane is already narrow.
            image = image.quantize(colors=32 if profile.label == "Fast" else 96,
                                   method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        if size != full_size:
            # Kitty scales at the client. Sixel has no portable display-size
            # field, so enlarge with repeated runs rather than shrink the pane.
            self.display_size = tuple(
                min(limit, max(1, round(n * limit / original)))
                for n, limit, original in zip(image.size, full_size, size)
            )
            if sixel:
                image = image.resize(self.display_size, Image.Resampling.NEAREST)
        self.output_size = image.size
        if sixel:
            # A pipe-mode Chafa frame rounds each dimension up to a full
            # 10×20 cell. Pad the last partial cell instead of stretching text.
            grid = ((image.width + 9) // 10 * 10, (image.height + 19) // 20 * 20)
            if grid != image.size:
                paper = Image.new("RGB", grid, "white")
                paper.paste(image)
                image = paper
        # Intermediate encoder files never travel over SSH.
        level = profile.compression if profile and hasattr(dest, "getvalue") else 1
        image.save(dest, "PNG", compress_level=level)
        return dest
