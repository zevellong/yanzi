"""Query the current terminal, without guessing from the SSH or desktop environment."""

import os
import re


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


def sixel_frame(render, path, columns, rows, cell):
    """Limit the raster to the pane. Never copy terminal modes from an encoder."""
    width, height = min(2400, columns * cell[0]), min(2160, rows * cell[1])
    # Chafa in pipe mode generally assumes 10x20. Verify the actual raster,
    # including the last six-pixel band, before writing to the terminal.
    cols, lines = max(1, width // 10), max(1, (height - 6) // 20)
    for _ in range(2):
        data = render(
            "chafa",
            "--probe=off",
            "--polite=on",
            "--passthrough=none",
            "--animate=off",
            "--threads=2",
            "--scale=max",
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
