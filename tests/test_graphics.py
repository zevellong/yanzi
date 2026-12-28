"""The terminal adapter runs without an installed Codex or live credentials in these tests."""

import importlib.util
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1] / "yanzi_cli/preview"


@unittest.skipUnless(
    importlib.util.find_spec("rich") and os.name == "posix",
    "Rich and a POSIX terminal required",
)
class Graphics(unittest.TestCase):
    def test_tmux_sixel_needs_supported_server_client_and_cell_size(self):
        graphics = runpy.run_path(str(BASE / "graphics.py"))["Graphics"]
        for info, enabled in (
            ("1|bpaste,RGB,sixel,title|10|21", True),
            ("0|RGB,sixel|10|21", False),
            ("1|RGB,title|10|21", False),
            ("1|RGB,sixel|0|0", False),
            ("1|RGB,sixel|16|32|0|0", False),
            ("1|RGB,sixel|10|21|8|16", True),
        ):
            with (
                self.subTest(info=info),
                patch.dict(os.environ, {"YANZI_IMAGE": "auto"}),
            ):
                g = graphics()
                g.tmux_info(info)
                self.assertEqual(g.sixel, enabled)
                self.assertFalse(g.asked)
                if enabled:
                    self.assertEqual(g.cell, (10, 21))
        with patch.dict(os.environ, {"YANZI_IMAGE": "symbols"}):
            g = graphics()
            g.tmux_info("1|RGB,sixel|10|21")
            self.assertFalse(g.sixel)

    def test_sixel_requires_a_complete_bounded_frame(self):
        frame = runpy.run_path(str(BASE / "graphics.py"))["sixel_frame"]
        data = b'\x1bP0;1;0q"1;1;540;306#1;2;10;20;30#1!540~\x1b\\'
        self.assertEqual(frame(lambda *a, **kw: data, "x", 60, 32, (9, 20)), data)
        for invalid in [
            data[:-2],
            b"\x1b[?25l" + data,
            data + b"\x1b[?80l",
            data.replace(b";540;", b";541;"),
        ]:
            with self.assertRaises(ValueError):
                frame(lambda *a, value=invalid, **kw: value, "x", 60, 32, (9, 20))

    def test_symbols_bypass_and_bad_sixel_fallback(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, {"YANZI_IMAGE": "symbols"}),
        ):
            lib = runpy.run_path(str(BASE / "side_view.py"))
            g = lib["graphics"]
            self.assertEqual(g.query(), b"")
            self.assertFalse(g.reply(b"\x1b[?1;0;256S"))
            doc = Path(d) / "x.png"
            doc.touch()
            v = lib["Viewer"](doc, d)
            v.width, v.height = 67, 34
            calls = []

            def render(*args, **kw):
                calls.append(args[args.index("-f") + 1])
                return (
                    b'\033P0;1;0q"1;1;100;100#'
                    if calls[-1] == "sixels"
                    else b"thumbnail"
                )

            with patch.dict(v.render_image.__globals__, {"run": render}):
                self.assertTrue(v.render_image().endswith(b"thumbnail"))
                g.sixel = True
                self.assertNotIn(b"\033P", v.render_image())
                self.assertFalse(v.image_mode)
                self.assertEqual(calls, ["symbols", "sixels", "symbols"])
                self.assertTrue(v.render_image().endswith(b"thumbnail"))
                self.assertEqual(len(calls), 3)

    def test_manual_image_choice_is_local_and_survives_resize(self):
        with patch.dict(os.environ, {"YANZI_IMAGE": "auto"}):
            graphics = runpy.run_path(str(BASE / "graphics.py"))["Graphics"]
            first = graphics()
            first.query()
            first.reply(b"\x1b[?1;0;256S")
            self.assertTrue(first.sixel)
            first.toggle()
            self.assertFalse(first.sixel)
            self.assertTrue(first.reply(b"\x1b[?1;0;256S"))
            self.assertFalse(first.sixel)
            first.toggle()
            self.assertTrue(first.sixel)
            self.assertFalse(graphics().sixel)


def test_paper_and_viewport():
    from PIL import Image, ImageDraw

    viewport = runpy.run_path(str(BASE / "graphics.py"))["Viewport"]()
    page = Image.new("RGBA", (800, 600))
    draw = ImageDraw.Draw(page)
    draw.rectangle((200, 200, 599, 399), fill="navy")
    raw = viewport.raster(page, (400, 300))
    assert raw.getpixel((10, 10)) == (255, 255, 255)
    cropped = viewport.raster(page, (400, 300), pdf=True)
    assert cropped.height < raw.height and cropped.getpixel((20, 20)) == (0, 0, 128)
    viewport.change("view.trim")
    assert viewport.raster(page, (400, 300), pdf=True).tobytes() == raw.tobytes()
    for _ in range(6):
        viewport.change("view.zoom_in")
    assert viewport.zoom == 4
    assert viewport.raster(page, (400, 300)).getpixel((10, 10)) == (0, 0, 128)
    for _ in range(4):
        viewport.change("move.left")
        viewport.change("move.up")
    assert viewport.x == viewport.y == 0
    assert viewport.raster(page, (400, 300)).getpixel((10, 10)) == (255, 255, 255)
    viewport.change("move.start")
    assert viewport.key == (0, 0.5, 0.5, False)


def test_kitty_transfer_and_local_detection(monkeypatch):
    module = runpy.run_path(str(BASE / "kitty.py"))
    for attr in (
        "YANZI_IMAGE",
        "SSH_TTY",
        "SSH_CLIENT",
        "SSH_CONNECTION",
        "SIDE_REMOTE",
        "YANZI_CLIENT_WEB",
        "YANZI_BROWSER",
    ):
        monkeypatch.delenv(attr, raising=False)
    for version in ("", "261199", "26.12.1", "26120x", "9999999999", "+261200"):
        monkeypatch.setenv("KONSOLE_VERSION", version)
        assert not module["enabled"]()
    for version in ("261200", "261201", "270400"):
        monkeypatch.setenv("KONSOLE_VERSION", version)
        assert module["enabled"]()
    monkeypatch.setenv("YANZI_CLIENT_WEB", "1")
    assert not module["enabled"]()
    monkeypatch.delenv("YANZI_CLIENT_WEB")
    monkeypatch.setenv("SSH_TTY", "/dev/fixture")
    assert not module["enabled"]()
    monkeypatch.setenv("YANZI_IMAGE", "sixel")
    assert not module["enabled"]()
    data = module["frame"](b"\x89PNG\r\n\x1a\n" + b"x" * 10000, 41, 4, 82)
    assert data.count(b"\033Ptmux;") == 4
    assert data.count(b"m=0;") == 1 and data.count(b"m=1;") == 3
    assert data.count(b"\033\033[4;82H") == 4 and b"i=41," in data
    with unittest.TestCase().assertRaises(ValueError):
        module["frame"](b"\033[Hhello", 41, 4, 82)


def test_decoded_cache_lifetime(tmp_path):
    from io import BytesIO

    from PIL import Image

    from yanzi_cli.preview.graphics import Viewport

    image = tmp_path / "chart.png"
    Image.new("RGB", (70, 50), "red").save(image)
    viewport = Viewport()
    viewport.change("view.zoom_in")
    with patch.object(Image, "open", wraps=Image.open) as opened:
        viewport.prepare(image, BytesIO(), (64, 36))
        viewport.change("view.zoom_in")
        viewport.prepare(image, BytesIO(), (64, 36))
        assert opened.call_count == 1
        Image.new("RGB", (100, 90), "blue").save(image)
        output = viewport.prepare(image, BytesIO(), (64, 36))
        assert opened.call_count == 2
        assert Image.open(output).getpixel((0, 0)) == (0, 0, 255)
        viewport.release()
        assert viewport._source is None


def test_pdf_single_page_cache(tmp_path):
    from PIL import Image

    from yanzi_cli.preview import side_view

    source = tmp_path / "book.pdf"
    source.touch()
    view = side_view.Viewer(source, tmp_path)
    view.pdf_pages = view.total = 4

    def render(tool, *args):
        assert tool == "pdftoppm" and "-png" not in args
        number = int(args[args.index("-f") + 1])
        assert args[args.index("-l") + 1] == str(number)
        Image.new("RGB", (16, 16), (number, 0, 0)).save(args[-1].with_suffix(".ppm"))

    with patch.object(side_view, "run", side_effect=render) as poppler:
        path = view.picture()
        assert view.picture() == path
        assert poppler.call_count == 1
        view.page = 1
        assert view.picture() == path
        assert Image.open(path).getpixel((0, 0))[0] == 2
        view.viewport.change("view.zoom_in")
        view.picture()
        assert poppler.call_count == 3 and list(tmp_path.glob("*.ppm")) == [path]
        view.release_raster()
        assert not path.exists()
