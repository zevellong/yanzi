"""A single, explicitly deleted Kitty image in the visible Side pane."""

import base64
import os
import secrets
import subprocess
from contextlib import suppress


def enabled():
    mode = os.getenv("YANZI_IMAGE", "auto").lower()
    if mode == "kitty":
        return True
    if (
        mode != "auto"
        or os.getenv("YANZI_BROWSER")
        or os.getenv("YANZI_CLIENT_WEB") == "1"
    ):
        return False
    if any(
        os.getenv(k) for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "SIDE_REMOTE")
    ):
        return False
    # 26.12.0 is the oldest verified Konsole. Probing in this pane could
    # deliver a protocol response to the input CLI.
    version = os.getenv("KONSOLE_VERSION", "")
    return (
        len(version) == 6
        and version.isascii()
        and version.isdigit()
        and int(version) >= 261200
    )


def passthrough(data):
    return b"\033Ptmux;" + data.replace(b"\033", b"\033\033") + b"\033\\"


def frame(png, image_id, row, col, cells=None):
    """Only PNG bytes produced by our renderer reach the terminal."""
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 8 * 1024 * 1024:
        raise ValueError("Invalid or oversized Kitty image")
    data = base64.b64encode(png)
    result = bytearray()
    extent = f"c={cells[0]},r={cells[1]}," if cells else ""
    for offset in range(0, len(data), 4096):
        more = int(offset + 4096 < len(data))
        params = f"a=T,f=100,i={image_id},C=1,z=-1,{extent}" if not offset else ""
        chunk = (
            f"\033_G{params}q=2,m={more};".encode()
            + data[offset : offset + 4096]
            + b"\033\\"
        )
        # Keep the real cursor and tmux's shadow cursor synchronized.
        result.extend(
            passthrough(f"\0337\033[{row};{col}H".encode() + chunk + b"\0338")
        )
    return bytes(result)


class Layer:
    def __init__(self, pane, state, tm):
        self.pane = pane
        self.tm = tm
        self.marker = state / "kitty"
        self.image_id = secrets.randbelow(2**31 - 1) + 1
        self.visible = False
        self.on = False

    def geometry(self, width, height):
        if not enabled():
            return None
        try:
            if not self.on:
                self.tm("set", "-p", "-t", self.pane, "allow-passthrough", "on")
                self.on = True
            spec = self.tm(
                "display",
                "-pt",
                self.pane,
                "#{window_active} #{pane_left} #{pane_top} #{pane_width} #{pane_height} #{client_cell_width} #{client_cell_height} #{window_zoomed_flag} #{pane_active}",
            )
            active, x, y, cols, rows, cw, ch, zoom, focus = map(int, spec.split())
            if (
                active
                and (not zoom or focus)
                and cols == width
                and rows == height
                and 2 <= cw <= 80
                and 4 <= ch <= 160
            ):
                return y + 4, x + 2, cw, ch
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return None

    def clear(self):
        if not self.visible:
            return
        self.visible = False
        with suppress(OSError, subprocess.SubprocessError):
            os.write(
                1, passthrough(f"\033_Ga=d,d=I,i={self.image_id},q=2;\033\\".encode())
            )
            self.tm("display", "-p", "")
        self.marker.unlink(missing_ok=True)
