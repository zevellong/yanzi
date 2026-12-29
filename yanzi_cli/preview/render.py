"""Local rendering on demand. No listener or browser is started."""

import os
import signal
import subprocess
import sys
import unicodedata
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

BASE = Path(__file__).resolve().parent


def safe(s):
    return "".join(
        c if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf", "Cs"} else " "
        for c in str(s)
    )


def blocks(path, width, height):
    from PIL import Image

    with Image.open(path) as im:
        im.thumbnail((min(400, width), min(320, height * 2)))
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
    px = bg.load()

    def cell(x, y):
        a = px[x, y]
        b = px[x, min(y + 1, bg.height - 1)]
        return f"\x1b[38;2;{a[0]};{a[1]};{a[2]};48;2;{b[0]};{b[1]};{b[2]}m▀"

    return "\n".join(
        "".join(cell(x, y) for x in range(bg.width)) + "\033[0m"
        for y in range(0, bg.height, 2)
    ).encode()


def qt_environment():
    # Python -I does not isolate the ELF loader or Qt's plugin search paths.
    # Never change the Agent's environment or the encoder's library paths.
    env = os.environ.copy()
    for name in (
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "QT_PLUGIN_PATH",
        "QT_QPA_PLATFORM_PLUGIN_PATH",
        "QML2_IMPORT_PATH",
        "QML_IMPORT_PATH",
        "QTWEBENGINEPROCESS_PATH",
        "QTWEBENGINE_RESOURCES_PATH",
        "QTWEBENGINE_LOCALES_PATH",
        "QTWEBENGINE_DISABLE_SANDBOX",
    ):
        env.pop(name, None)
    env.update(
        QT_QPA_PLATFORM="offscreen",
        QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-background-networking",
    )
    return env


def html_page(path, folder, index, aspect=1.5):
    from yanzi_cli.preview.feedback import PreviewError

    env = qt_environment()
    env.update(YANZI_CACHE=str(folder), YANZI_REMOTE="1")
    proc = subprocess.run(
        [sys.executable, "-I", BASE / "layout.py", path, str(index), str(aspect)],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=16,
    )
    if proc.returncode == 4:
        raise PreviewError("timeout")
    if proc.returncode in (3, -signal.SIGABRT, -signal.SIGSEGV):
        raise PreviewError("qt")
    if proc.returncode == -signal.SIGXCPU:
        raise PreviewError("timeout")
    if proc.returncode == -signal.SIGXFSZ:
        raise PreviewError("output")
    lines = os.fsdecode(proc.stdout).splitlines()
    if proc.returncode or len(lines) < 2 or not lines[0].isdigit():
        raise PreviewError("layout")
    return int(lines[0]), Path(lines[1]), lines[2:] == ["static"]


def picture(path, folder, page=1):
    ext = path.suffix.lower()
    if ext == ".pdf":
        target = folder / "preview"
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                str(page),
                "-l",
                str(page),
                "-singlefile",
                "-scale-to",
                "1650",
                "-png",
                str(path),
                str(target),
            ],
            timeout=20,
            check=True,
            stderr=subprocess.PIPE,
        )
        image = target.with_suffix(".png")
    elif ext in {".html", ".htm", ".xhtml"}:
        count, image, _ = html_page(path, folder, page - 1)
        if page > count:
            raise ValueError("Page out of range")
    elif ext in {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".tiff",
        ".tif",
        ".webp",
        ".avif",
    }:
        if page != 1:
            raise ValueError("This file has no document pages")
        image = path
    else:
        raise ValueError("Unsupported image type")
    if not image.is_file():
        raise ValueError("Cannot render this page")
    return image


def summary(p):
    if p.is_dir():
        import itertools

        with os.scandir(p) as it:
            rows = [
                x.name + ("/" if x.is_dir(follow_symlinks=False) else "")
                for x in itertools.islice(it, 61)
            ]
        return "\n".join(sorted(rows[:60])) + (
            "\n… [first 60 entries]" if len(rows) > 60 else ""
        )
    if p.suffix.lower() == ".pdf":
        return (
            subprocess.run(
                ["pdftotext", "-f", "1", "-l", "2", str(p), "-"],
                capture_output=True,
                text=True,
                errors="replace",
                check=True,
                timeout=12,
            ).stdout[:5000]
            + "\n[PDF excerpt, first two pages]"
        )
    if p.suffix.lower() in {".html", ".htm", ".xhtml"}:
        with p.open("rb") as f:
            raw = f.read(12 * 1024 * 1024)
        from yanzi_cli.preview.side_content import read_html

        body = read_html(raw.decode("utf8", "replace"), p.as_uri())[0]
        return body[:5000] + "\n[HTML text excerpt]"
    if p.suffix.lower() in {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".webp",
        ".tif",
        ".tiff",
        ".avif",
    }:
        try:
            from PIL import Image

            with Image.open(p) as im:
                return f"[{im.format}, {im.width} × {im.height}, {im.mode}, {p.stat().st_size} bytes]"
        except (ImportError, OSError):
            return f"[image, {p.stat().st_size} bytes]"
    with p.open("rb") as fh:
        raw = fh.read(5001)
    if b"\0" in raw or raw.startswith((b"\x89PNG", b"\xff\xd8")):
        return f"[binary file, {p.stat().st_size} bytes]"
    return raw[:5000].decode("utf8", "replace") + (
        "\n… [excerpt]" if len(raw) > 5000 else ""
    )
