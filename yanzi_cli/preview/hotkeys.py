"""Shortcut help and persistent settings for Side."""

import os
import select
import sys
import termios
import tty
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from rich.cells import set_cell_size

RESET = "\033[0m"
BG = "\033[48;5;234m"
TITLE = "\033[1;38;5;116m"
KEY = "\033[1;38;5;223;48;5;237m"
TEXT = "\033[38;5;252m"
DIM = "\033[38;5;109m"


def groups():
    data = []
    for line in Path(__file__).with_name("side-help.txt").read_text().splitlines():
        if line.startswith("# "):
            data.append([(None, line[2:])])
        elif "|" in line:
            data[-1].append(tuple(line.split("|", 1)))
    return data


def page(width, side):
    sections = groups()
    if side:
        sections = sections[2:] + sections[:2]

    def block(section, w):
        out = []
        kw = min(12, max(6, w // 3))
        for key, desc in section:
            if key is None:
                out.append(TITLE + " " + desc + RESET + BG)
            else:
                out.append(
                    KEY
                    + set_cell_size(" " + key, kw)
                    + RESET
                    + BG
                    + TEXT
                    + "  "
                    + set_cell_size(desc, max(1, w - kw - 3))
                    + RESET
                    + BG
                )
        return out

    rows = []
    if width >= 81:
        w = (width - 5) // 2
        for a, b in zip(sections[:2], sections[2:]):
            one, two = block(a, w), block(b, w)
            rows.extend(
                (l if i < len(one) else "")
                + f"\033[{w + 4}G"
                + (two[i] if i < len(two) else "")
                for i, l in enumerate(one)
            )
            rows.extend(f"\033[{w + 4}G" + l for l in two[len(one) :])
            rows.append("")
    else:
        for section in sections:
            rows.extend(block(section, width - 2))
            rows.append("")
    return rows[:-1]


def settings():
    from yanzi_cli.preview import bar
    notice = ""
    last = None
    while True:
        w, h = os.get_terminal_size()
        if last != (w, h):
            last = w, h
            status = "显示" if bar.default() == "on" else "隐藏"
            lines = [
                "设置   ·   快捷键栏",
                "",
                "新窗口默认" + status,
                "1   默认显示",
                "0   默认隐藏",
                "",
                "Alt+B 只切换当前窗口",
                "Esc 返回帮助",
                notice,
            ]
            frame = "".join(
                f"\033[{i};1H"
                + RESET
                + BG
                + "\033[2K"
                + (TITLE if i == 1 else TEXT)
                + set_cell_size("  " + t, w - 1)
                for i, t in enumerate((lines + [""] * h)[:h], 1)
            )
            os.write(1, (frame + RESET).encode())
        if not select.select([0], [], [], 0.2)[0]:
            continue
        key = os.read(0, 128)
        if key in (b"", b"\033", b"q", b"\x03", b"s", b"\r"):
            return
        if key in (b"1", b"0"):
            try:
                bar.save("on" if key == b"1" else "off")
                notice = "已保存，下次启动生效"
            except (TypeError, ValueError, OSError):
                notice = "无法写入，请检查配置文件"
            last = None


def show(side=False):
    old = termios.tcgetattr(0)
    try:
        tty.setraw(0)
        os.write(1, b"\033[?25l")
        start = 0
        last = None
        while True:
            w, h = os.get_terminal_size()
            n = max(1, h - 4)
            if last != (w, h, start):
                rows = page(w, side)
                start = max(0, min(start, max(0, len(rows) - n)))
                last = w, h, start
                header = "  SIDE   快捷键" if side else "  CODEX    ·    键盘操作"
                footer = (
                    "  Esc 关闭   j/k 滚动" if len(rows) > n else "  Esc 或 Alt+H 关闭"
                )
                if len(rows) > n and w >= 33:
                    footer += f"   {start + 1}–{min(start + n, len(rows))}/{len(rows)}"
                footer = "  s 设置  " + footer.strip()
                view = [TITLE + set_cell_size(header, w - 1), ""] + rows[
                    start : start + n
                ]
                view += [""] * (h - len(view) - 1) + [
                    DIM + set_cell_size(footer, w - 1)
                ]
                frame = "".join(
                    f"\033[{i};1H" + RESET + BG + "\033[2K " + line
                    for i, line in enumerate(view, 1)
                )
                os.write(1, (frame + RESET).encode())
            if not select.select([0], [], [], 0.18)[0]:
                continue
            key = os.read(0, 256)
            if key == b"\033" and select.select([0], [], [], 0.04)[0]:
                key += os.read(0, 128)
            if key in (b"", b"\033", b"\033h", b"?", b"q", b"\x03", b"\r"):
                return
            if key == b"s":
                settings()
                last = None
            elif key in (b"j", b"\033[B") or key.startswith(b"\033[<65;"):
                start += 1
            elif key in (b"k", b"\033[A") or key.startswith(b"\033[<64;"):
                start -= 1
            elif key in (b" ", b"d", b"\033[6~"):
                start += n
            elif key in (b"u", b"\033[5~"):
                start -= n
            elif key in (b"g", b"G"):
                start = 0 if key == b"g" else len(rows)
    finally:
        os.write(1, (RESET + ("" if side else "\033[?25h")).encode())
        termios.tcsetattr(0, termios.TCSANOW, old)


if __name__ == "__main__":
    show()
