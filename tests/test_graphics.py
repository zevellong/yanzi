"""The terminal adapter runs without an installed Codex or live credentials in these tests."""

import importlib.util
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1] / "preview"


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
            with self.subTest(info=info), patch.dict(os.environ, {"YANZI_IMAGE": "auto"}):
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
            lib = runpy.run_path(str(BASE / "side-view.py"))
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
