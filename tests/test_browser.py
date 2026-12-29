"""Isolated Side browser checks. No tmux server, browser or desktop needed."""

import importlib.util
import io
import os
import runpy
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SIDE = runpy.run_path(str(ROOT / "yanzi_cli/preview/side_view.py"))
Browser = runpy.run_path(str(ROOT / "yanzi_cli/workspace/browser.py"))["Browser"]


def mouse(button, x, y, end="M"):
    return f"\033[<{button};{x};{y}{end}".encode()


class BrowserTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "files"
        self.root.mkdir()
        self.env = patch.dict(os.environ, dict(
            HOME=temp.name, XDG_CACHE_HOME=temp.name, XDG_CONFIG_HOME=temp.name,
            XDG_RUNTIME_DIR=temp.name, TMPDIR=temp.name, YANZI_LANG="en",
        ))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.size = patch("shutil.get_terminal_size", return_value=(80, 15))
        self.terminal = self.size.start()
        self.addCleanup(self.size.stop)
        self.channel = Mock()
        self.channel.keys = {"preview": {"e": "view.ask"}}
        self.channel.prefs = {"natural": True, "hidden": False, "mouse_pages": True}
        self.channel.fullscreen.return_value = False
        self.original = SimpleNamespace(page=27)
        self.tabs = SimpleNamespace(
            channel=self.channel, header=Mock(), temp=temp.name, add=Mock(),
            items=[self.original], index=0,
        )
        self.b = Browser(self.tabs, SIDE["Viewer"], SIDE["content"])
        self.addCleanup(setattr, self.b, "active", False)

    def draw(self, width=80):
        self.terminal.return_value = (width, 15)
        with patch("sys.stdout", new=SimpleNamespace(buffer=io.BytesIO())) as out:
            self.b.draw()
            return out.buffer.getvalue().decode()

    def loaded(self):
        self.b.due = 0
        end = time.monotonic() + 24
        while (delay := self.b.timeout()) is not None:
            self.assertLess(time.monotonic(), end)
            time.sleep(delay)
        self.assertTrue(self.b.dirty)
        self.assertTrue(self.b.lines)
        self.assertNotEqual(self.b.lines, ["Preview unavailable"])

    def test_large_file_notice_and_recovery(self):
        self.channel.keys = {"preview": {"o": "file.open", "c": "copy.path"}}
        os.environ["DISPLAY"] = ":fixture"
        for name in ("SSH_CLIENT", "SSH_CONNECTION", "SSH_TTY", "SIDE_REMOTE", "YANZI_CLIENT_WEB"):
            os.environ.pop(name, None)
        path = self.root / "A.html"
        with path.open("wb") as stream:
            stream.truncate(9 << 20)
        (self.root / "B.txt").write_text("Another file")
        self.b.open(self.root)
        self.draw()
        self.loaded()
        assert self.b.issue == "size"
        display = self.draw()
        assert "9.0 MiB" in display and "o Open" in display and "Enter Try full preview" in display
        os.environ["SSH_CLIENT"] = "fixture"
        assert "c Copy path" in self.draw()
        self.b.handle(b"j")
        self.loaded()
        assert not self.b.issue and "Another file" in self.draw()

    def test_question_hint_follows_binding(self):
        self.channel.keys = {"preview": {"E": "view.ask"}}
        self.b.open(self.root)
        self.draw()
        self.assertIn("E Ask", self.channel.hints.call_args.args[0])

    def test_enter_parent_memory_and_cancel(self):
        b = self.b
        sub = self.root / "Sub"
        sub.mkdir()
        for n in range(60):
            (sub / f"Fig{n}.png").touch()
        (self.root / "A.txt").touch()
        self.assertTrue(b.open(self.root))
        self.assertEqual(b.subject, sub)
        b.handle(b"l")
        self.draw()
        for _ in range(50):
            b.handle(b"j")
        self.assertEqual(b.subject.name, "Fig50.png")
        self.assertIsNone(b.worker)
        top = b.top
        b.handle(b"\x1b[D")
        self.assertEqual(b.subject, sub)
        b.handle(b"\x1b[C")
        self.assertEqual((b.subject.name, b.top), ("Fig50.png", top))
        b.open(sub, select=sub / "Fig2.png")
        b.open(sub)
        self.assertEqual(b.subject.name, "Fig2.png")
        b.handle(b"t")
        self.assertFalse(b.active)
        self.channel.browser_return.assert_called_once_with(self.tabs)
        self.assertEqual(self.original.page, 27)
        self.tabs.add.assert_not_called()

    def test_search_refresh_and_layout(self):
        b = self.b
        for name in (".dot", "A", "F6iq", "F6iq2"):
            (self.root / name).touch()
        b.open(self.root)
        self.draw(28)
        self.assertEqual(b.preview_width, 0)
        self.assertIsNone(b.timeout())
        b.handle(b".")
        self.assertEqual(b.rows[0][0].name, ".dot")
        self.draw(61)
        self.assertEqual(b.parent_width, 0)
        self.assertGreater(b.preview_width, 0)
        self.draw(120)
        self.assertGreater(b.parent_width, 0)
        for key in (b"/", b"F", b"6", b"i", b"q", b"\r"):
            b.handle(key)
        self.assertEqual(b.subject.name, "F6iq")
        b.handle(b"n")
        self.assertEqual(b.subject.name, "F6iq2")
        b.handle(b"\x1b")
        self.assertTrue(b.active)
        b.subject.unlink()
        b.handle(b"\r")
        self.assertEqual(b.subject.name, "F6iq")
        self.assertTrue(b.notice)
        self.tabs.add.assert_not_called()
        self.assertFalse(b.open(self.root / "missing"))
        self.assertEqual(b.path, self.root)
        b.handle(b"\x1b")
        self.assertFalse(b.active)

    def test_preferences_and_disappearing_directory(self):
        self.channel.prefs.update(hidden=True, natural=False)
        b = Browser(self.tabs, SIDE["Viewer"], SIDE["content"])
        self.addCleanup(setattr, b, "active", False)
        sub = self.root / "folder"
        sub.mkdir()
        for name in ("Fig10", "Fig2", ".dot"):
            (sub / name).touch()
        b.open(sub)
        self.assertEqual([p.name for p, _ in b.rows], [".dot", "Fig10", "Fig2"])
        self.channel.prefs["natural"] = True
        b.handle(b"r")
        self.assertEqual([p.name for p, _ in b.rows], [".dot", "Fig2", "Fig10"])
        shutil.rmtree(sub)
        b.handle(b"r")
        self.assertEqual(b.path, self.root)
        self.assertTrue(b.notice)
        self.assertTrue(b.active)

    def test_old_worker_dropped_and_wrapped_links(self):
        b = self.b
        (self.root / "A.md").write_text("obsolete")
        path = self.root / "B.md"
        target = self.root / "C.txt"
        target.touch()
        path.write_text(f"[{'标题' * 25}]({target.as_uri()})\n\n\033]52;bad\a")
        b.open(self.root)
        self.draw()
        b.due = 0
        self.assertIsNotNone(b.timeout())
        job = b.worker
        b.handle(b"j")
        self.assertIsNotNone(job.poll())
        self.assertFalse(list(b.visible_links()))
        self.loaded()
        screen = self.draw()
        self.assertNotIn("obsolete", screen)
        self.assertNotIn("\033]52;", screen)
        hits = list(b.visible_links())
        self.assertGreater(len(hits), 1)
        self.assertEqual({hit[2] for hit in hits}, {target})
        y, x, _, _ = hits[0]
        self.assertGreaterEqual(x, b.preview_x - 1)
        self.tabs.add.side_effect = lambda p: setattr(b, "active", False)
        b.handle(mouse(0, x + 1, y + 1))
        self.tabs.add.assert_called_once_with(target)
        self.assertFalse(b.active)

    def test_directory_preview_click_forwards_line(self):
        (self.root / "A.md").write_text("[go](B.py#L3)")
        target = self.root / "B.py"
        target.write_text("one\ntwo\nthree\n")
        b = self.b
        b.open(self.root)
        self.draw()
        self.loaded()
        self.draw()
        y, x, _, _ = next(b.visible_links())
        self.tabs.add.side_effect = lambda p, line: setattr(b, "active", False)
        b.handle(mouse(0, x + 1, y + 1))
        self.tabs.add.assert_called_once_with(target, line=3)
        self.assertFalse(b.active)

    def test_list_click_double_click_and_failing_files(self):
        b = self.b
        (self.root / "A").touch()
        (self.root / "B").touch()
        os.mkfifo(self.root / "pipe")
        b.open(self.root)
        self.draw()
        b.handle(b"G")
        b.due = 0
        self.assertIsNone(b.timeout())
        self.assertEqual(b.lines, ["Preview unavailable"])
        self.assertTrue(b.active)
        self.tabs.add.side_effect = lambda p: setattr(b, "active", False)
        for ending in ("M", "m"):
            b.handle(mouse(0, b.list_x + 1, 5, ending))
        self.assertEqual(b.subject.name, "B")
        self.tabs.add.assert_not_called()
        b.handle(mouse(0, b.list_x + 1, 5))
        self.tabs.add.assert_called_once_with(self.root / "B")

    @unittest.skipUnless(importlib.util.find_spec("PIL") and shutil.which("pdfinfo")
                         and shutil.which("pdftoppm"), "Pillow and Poppler required")
    def test_temporary_picture_and_pdf_mouse_regions(self):
        from PIL import Image

        b = self.b
        pages = [Image.new("RGB", (80, 120), color) for color in ("red", "blue", "green")]
        pages[0].save(self.root / "A.pdf", save_all=True, append_images=pages[1:])
        pages[1].save(self.root / "B.png")
        b.open(self.root)
        self.draw(120)
        self.loaded()
        self.assertTrue(b.fast)
        self.assertEqual(b.preview.total, 3)
        x = b.preview_x + 5
        b.handle(mouse(65, x, 5))
        self.assertEqual(b.preview.page, 0)
        b.handle(mouse(65, x, 3))
        self.assertEqual(b.preview.page, 1)
        self.channel.fullscreen.return_value = True
        self.channel.prefs["mouse_pages"] = False
        b.handle(mouse(65, x, 5))
        self.assertEqual(b.preview.page, 1)
        self.channel.prefs["mouse_pages"] = True
        b.handle(mouse(65, x, 5))
        self.assertEqual(b.preview.page, 2)
        b.handle(mouse(2, x, 5))
        b.handle(mouse(2, x + 1, 5, "m"))
        self.assertEqual(b.preview.page, 2)
        b.handle(mouse(2, x, 5))
        b.handle(mouse(2, x, 5, "m"))
        self.assertEqual(b.preview.page, 1)
        self.loaded()
        self.assertEqual(b.preview.page, 1)
        self.assertIn("2/3", self.draw(120))
        b.handle(mouse(65, b.list_x + 1, 5))
        self.assertEqual(b.subject.name, "B.png")
        self.assertFalse(b.fast)
        self.loaded()
        self.assertFalse(b.preview.text)
        self.assertIn("\033[", b.lines[0])
        b.handle(b"\x1b[A")
        self.assertEqual(b.subject.name, "A.pdf")
        self.assertEqual(self.original.page, 27)
        self.tabs.add.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("PySide6") and os.getuid() != 0,
                         "QtWebEngine required")
    def test_temporary_html(self):
        path = self.root / "report.html"
        path.write_text('<p style="break-after: page">first</p><p>second</p>')
        self.b.open(self.root)
        self.draw()
        self.loaded()
        self.assertTrue(self.b.fast)
        self.assertEqual(self.b.preview.total, 2)
        self.b.page_step(1)
        self.loaded()
        self.assertEqual(self.b.preview.page, 1)
        self.assertTrue(self.b.fast)


if __name__ == "__main__":
    unittest.main()
