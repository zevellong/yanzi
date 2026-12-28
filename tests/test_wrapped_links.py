"""Mouse coordinates in the rendered Side document, without opening any apps."""

import runpy
import tempfile
import unittest
from pathlib import Path

from rich.cells import cell_len

LIB = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "yanzi_cli/preview/side_view.py")
)


class WrappedLinks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def viewer(self, suffix, text):
        src = self.root / ("doc." + suffix)
        src.write_text(text)
        v = LIB["Viewer"](src, self.root)
        v.width, v.height = 23, 3
        v.text = True  # HTML links are interactive in the extracted text view.
        v.lines()
        return v

    def clicks(self, v):
        # Scroll each fragment to the top, including ones with the start offscreen.
        opened = []
        v.follow = opened.append
        for n, row in enumerate(v.rows):
            line = LIB["plain"](row)
            self.assertNotIn("\x1b]8;", row)
            v.top = n
            for x, ch in enumerate(line):
                if not ch.isspace() and ch != "•":
                    opened.clear()
                    v.mouse(0, 2 + cell_len(line[:x]), 4)
                    yield n, list(opened)

    def test_wrapped_title_and_percent_encoded_destination(self):
        target = self.root / "本周 数据.txt"
        target.touch()
        v = self.viewer("md", f"- [中文标题 {'ABC ' * 8}尾部](<{target}>)")
        for width in (23, 40, 87):
            v.width = width
            v.lines()
            self.assertGreater(len(v.rows), 2)
            for row, opened in self.clicks(v):
                self.assertEqual(opened, [target], (width, row))

    def test_softbreak_reference_and_encoded_local_link(self):
        target = self.root / "中文 说明.md"
        target.touch()
        encoded = target.as_uri().rsplit("/", 1)[1]
        for markup in (
            f"[很长的中文标题\n下一行继续]({encoded})",
            f"[很长的中文标题下一行继续][doc]\n\n[doc]: {encoded}",
        ):
            v = self.viewer("md", markup)
            self.assertGreater(len(v.rows), 3)
            for row, opened in self.clicks(v):
                self.assertEqual(opened, [target], row)
                self.assertIn(target, {t for y, _, t, _ in v.visible_links() if y == 3})

    def test_wrapped_url_with_parentheses_and_query(self):
        url = "https://example.org/path/long_name_(test)?value=abc&more=yes#the-end"
        for markup in (url, f"<{url}>", f"[网页]({url})"):
            v = self.viewer("md", markup)
            for row, opened in self.clicks(v):
                self.assertEqual(opened, [url], row)
                self.assertIn(url, {t for y, _, t, _ in v.visible_links(True) if y == 3})

    def test_cropped_table_link_uses_complete_target(self):
        target = self.root / ("file" * 15 + ".txt")
        target.touch()
        v = self.viewer("md", f"| Name |\n|---|\n| [{'标题' * 15}]({target}) |")
        v.height = len(v.rows)
        hits = list(v.visible_links())
        self.assertTrue(any("标题" in title for _, _, _, title in hits))
        self.assertTrue(any("/tmp" in title or str(self.root)[:4] in title for _, _, _, title in hits))
        self.assertEqual({t for _, _, t, _ in hits}, {target})

    def test_wrapped_html_anchor(self):
        url = "https://example.org/a/b?q=4"
        v = self.viewer("html", f'<a href="{url}">{"很长的标题" * 7}</a>')
        self.assertGreater(len(v.rows), 2)
        for row, opened in self.clicks(v):
            self.assertEqual(opened, [url], row)

    def test_actual_line_breaks_do_not_join_urls(self):
        first = "https://example.org/first/long/?q=abcdef#abcd"
        second = "https://example.org/second/path"
        v = self.viewer("txt", first + "\n" + second)
        for row, opened in self.clicks(v):
            self.assertEqual(opened, [first if row < 3 else second], row)

    def test_partial_file_prefix_is_never_opened(self):
        prefix = self.root / "partial.txt"
        prefix.touch()
        target = self.root / (prefix.name + "long" * 9 + ".txt")
        target.touch()
        v = self.viewer("txt", str(target))
        v.width = len(str(prefix)) + 3
        v.lines()
        self.assertEqual(LIB["plain"](v.rows[0]), str(prefix))
        for row, opened in self.clicks(v):
            self.assertEqual(opened, [target], row)
        target.unlink()
        for row, opened in self.clicks(v):
            self.assertEqual(opened, [], row)
