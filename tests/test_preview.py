"""Run with python3 -B -m unittest discover -s tests -v."""

import base64
import importlib.util
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "yanzi_cli/preview"
CLI = SCRIPTS / "preview.py"


class Preview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.env = dict(
            os.environ,
            HOME=str(self.tmp),
            XDG_CONFIG_HOME=str(self.tmp / "config"),
            CODEX_HOME=str(self.tmp / ".codex"),
            TMPDIR=str(self.tmp),
            TMP=str(self.tmp),
            TEMP=str(self.tmp),
            SSH_TTY="simulated",
        )
        for name in (
            "CODEX_THREAD_ID",
            "TMUX",
            "TMUX_PANE",
            "KONSOLE_DBUS_SESSION",
            "KONSOLE_DBUS_SERVICE",
        ):
            self.env.pop(name, None)

    def command(self, *args, check=True):
        return subprocess.run(
            args,
            check=check,
            cwd=self.tmp,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            timeout=35,
        )

    def preview(self, *args):
        return self.command(sys.executable, "-I", CLI, *args).stdout

    def test_limited_terminal_and_untrusted_text(self):
        path = self.tmp / "-图 1.md"
        path.write_text("测试正文\x1b]52;bad\x07", encoding="utf8")
        text = self.preview("--", path.name)
        self.assertIn("Text preview only", text)
        self.assertIn("测试正文", text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertIn(path.name, self.preview("--mode", "text", "--", "."))
        self.assertIn("SSH", self.preview("--doctor"))

    def test_missing_path_and_wrong_terminal(self):
        for args in [
            ("--", "missing.png"),
            ("--mode", "konsole", "--", "."),
            ("--mode", "tty", "--", "."),
        ]:
            result = self.command(sys.executable, "-I", CLI, *args, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)

    def test_large_html_without_script_text(self):
        path = self.tmp / "report.html"
        path.write_text(
            "<style>.hide{}</style><script>"
            + "hiddenStuff" * 125000
            + "</script><h1>结果可见</h1>",
            encoding="utf8",
        )
        text = self.preview("--mode", "text", "--", path)
        self.assertIn("结果可见", text)
        self.assertNotIn("hiddenStuff", text)
        self.assertNotIn(".hide", text)

    def test_image_ownership(self):
        data = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        path = self.tmp / "a.png"
        path.write_bytes(data)
        self.assertEqual(
            json.loads(self.preview("--image", "--", path)),
            {"image": str(path.resolve()), "temporary": False},
        )
        self.assertEqual(path.read_bytes(), data)
        self.assertFalse(list(self.tmp.glob("side-render-*")))
        if importlib.util.find_spec("PIL"):
            self.assertIn("1 × 1", self.preview("--mode", "text", "--", path))
            self.assertIn(
                "▀".encode(),
                runpy.run_path(str(SCRIPTS / "render.py"))["blocks"](path, 5, 5),
            )

    def test_links(self):
        hit = runpy.run_path(str(SCRIPTS / "targets.py"))["local_click"]
        path = self.tmp / "中文.md"
        path.touch()
        self.assertEqual(hit("图表", 1, self.tmp, [("图表", path.as_uri())]), [path])
        self.assertEqual(hit("./中文.md", 2, self.tmp), [path])
        self.assertFalse(hit("Tip: /btw or /side.", 7, self.tmp))

    def test_shortcut_settings(self):
        with patch.dict(os.environ, self.env):
            bar = runpy.run_path(str(SCRIPTS / "bar.py"))
            self.assertEqual(bar["default"](), "on")
            self.assertFalse(bar["PREFS"].exists())
            bar["PREFS"].parent.mkdir(parents=True)
            bar["PREFS"].write_text('{"other":23}')
            bar["save"]("off")
            self.assertEqual(bar["default"](), "off")
            bar["save"]("on")
            self.assertEqual(bar["preferences"](), {"other": 23, "shortcut_bar": True})
            bar["PREFS"].write_text("invalid")
            self.assertEqual(bar["default"](), "on")
            with self.assertRaises(ValueError):
                bar["save"]("off")
            self.assertEqual(bar["PREFS"].read_text(), "invalid")

    @unittest.skipUnless(
        importlib.util.find_spec("PySide6")
        and shutil.which("pdftoppm")
        and sys.platform == "linux"
        and os.getuid() != 0,
        "QtWebEngine and Poppler required",
    )
    def test_static_html_and_pdf(self):
        path = self.tmp / "print.html"
        path.write_text(
            '<p style="break-after: page">one</p><p>two</p>', encoding="utf8"
        )

        def check_page(doc):
            result = json.loads(self.preview("--image", "--page", "2", "--", doc))
            self.assertTrue(result["temporary"])
            img = Path(result["image"])
            self.assertTrue(img.is_relative_to(self.tmp.resolve()))
            self.assertTrue(img.read_bytes().startswith(b"\x89PNG"))

        check_page(path)
        self.env.update(
            YANZI_CACHE=str(self.tmp),
            YANZI_REMOTE="1",
            QT_QPA_PLATFORM="offscreen",
            QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-background-networking",
        )
        self.env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
        from PIL import Image

        def layout(ratio):
            out = self.command(sys.executable, "-I", SCRIPTS / "layout.py", path, "0", ratio)
            image = Path(out.stdout.splitlines()[1])
            with Image.open(image) as src:
                self.assertAlmostEqual(src.width / src.height, float(ratio), delta=0.03)
            return image

        wide = layout("1.5")
        self.assertNotEqual(wide, layout("0.5"))
        self.assertEqual(wide, layout("1.5"))
        pdf = next(self.tmp.glob("*.pdf"))
        check_page(pdf)
        if shutil.which("pdftotext"):
            self.assertIn("two", self.preview("--mode", "text", "--", pdf))
