"""Tests for file:line / #Lline target resolution, hints, and Side line jumping."""

import tempfile
import unittest
from pathlib import Path

from yanzi_cli.preview import side_view, targets
from yanzi_cli.workspace import hints, transcript
from yanzi_cli.workspace import open as opener


class LineTargetResolution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "src").mkdir()
        self.auth = self.root / "src/auth.py"
        self.auth.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 201)) + "\n")
        self.readme = self.root / "README.md"
        self.readme.write_text(
            "# Title\n\n" + "\n\n".join(f"Paragraph number {i}." for i in range(1, 40)) + "\n"
        )

    def test_targets_normal_and_click_with_lines(self):
        self.assertEqual(targets.normal("src/auth.py", self.root), self.auth)
        self.assertEqual(
            targets.normal("src/auth.py:142", self.root),
            targets.FileTarget(self.auth, 142),
        )
        self.assertEqual(
            targets.normal("src/auth.py:142:8", self.root),
            targets.FileTarget(self.auth, 142),
        )
        self.assertEqual(
            targets.normal("src/auth.py#L142", self.root),
            targets.FileTarget(self.auth, 142),
        )
        self.assertEqual(
            targets.normal("src/auth.py#L142-L150", self.root),
            targets.FileTarget(self.auth, 142),
        )
        self.assertEqual(
            targets.normal(f"{self.auth.as_uri()}#L42", self.root),
            targets.FileTarget(self.auth, 42),
        )
        self.assertEqual(
            targets.normal("src/auth.py:142,", self.root),
            targets.FileTarget(self.auth, 142),
        )
        self.assertEqual(
            targets.local_click("Check `src/auth.py:142` now", 10, self.root),
            [targets.FileTarget(self.auth, 142)],
        )
        self.assertEqual(
            targets.local_click(
                "See auth token logic",
                6,
                self.root,
                [("auth token", "src/auth.py#L88")],
            ),
            [targets.FileTarget(self.auth, 88)],
        )

    def test_literal_colon_file_and_directory(self):
        literal = self.root / "literal:42"
        literal.write_text("hello\n")
        self.assertEqual(targets.normal("literal:42", self.root), literal)
        self.assertEqual(opener.local_target(str(literal)), (literal, None))
        self.assertEqual(targets.normal("src:12", self.root), self.root / "src")

    def test_opener_local_target(self):
        self.assertEqual(opener.local_target(f"{self.auth}:142"), (self.auth, 142))
        self.assertEqual(opener.local_target(f"{self.auth}:142:5"), (self.auth, 142))
        self.assertEqual(
            opener.local_target(f"{self.auth.as_uri()}#L142-L150"), (self.auth, 142)
        )
        self.assertEqual(
            opener.local_target(f"{self.auth.as_uri()}:77"), (self.auth, 77)
        )
        self.assertEqual(opener.local_path(f"{self.auth}:142"), self.auth)
        with self.assertRaises(ValueError):
            opener.local_target(f"{self.auth}:0")

    def test_hints_detects_relative_and_absolute_line_refs(self):
        rows = [
            (f"Inspect `src/auth.py:142` at 12:30 and ({self.auth}:25:4).", []),
        ]
        found = list(hints.targets(rows, 120, "", {}, base=self.root))
        uris = [uri for _, _, uri, _ in found]
        self.assertEqual(
            uris,
            [f"{self.auth.as_uri()}#L142", f"{self.auth.as_uri()}#L25"],
        )
        self.assertTrue(hints.valid(uris[0]))
        self.assertEqual(hints.target_text(uris[0]), f"{self.auth}:142")

    def test_transcript_retains_markdown_line_numbers(self):
        expected = targets.FileTarget(self.auth, 142)
        for raw in ("src/auth.py#L142-L150", "src/auth.py:142:8",
                    str(self.auth) + "#L142", self.auth.as_uri() + "#L142"):
            with self.subTest(raw=raw):
                self.assertEqual(transcript.local(raw, self.root), expected)
        self.assertEqual(transcript.local("auth.py:142", self.auth.parent), expected)
        self.assertEqual(transcript.local("src/auth.py#section", self.root), self.auth)
        self.assertIsNone(transcript.local("https://example.org/auth.py#L142", self.root))
        self.assertIsNone(transcript.local("file://elsewhere/auth.py#L142", self.root))

    def test_last_line_excludes_terminal_newline_and_truncation_banner(self):
        for suffix in ("", "\n", "\n" + ("xyz " * 40000)):
            with self.subTest(length=len(suffix)):
                self.auth.write_text("first\nsecond" + suffix)
                view = side_view.Viewer(self.auth, self.root)
                view.width, view.height = 90, 10
                view.lines()
                view.goto_line(9999)
                self.assertEqual(view.focus_line, 3 if view.truncated else 2)
                self.assertEqual("9999" in view.notice, view.truncated)
                self.assertNotIn("…  o", side_view.plain(view.rows[view.focus_rows[0]]))

    def test_viewer_goto_line_with_wrapping_and_empty_lines(self):
        src = self.root / "wrapped.py"
        lines = []
        for i in range(1, 121):
            if i == 50:
                lines.append("target_line_50 = " + "x" * 60)
            elif i % 10 == 0:
                lines.append("")
            else:
                lines.append(f"value_{i} = {i}")
        src.write_text("\n".join(lines) + "\n")

        tabs = side_view.Tabs(self.root, {})
        self.assertTrue(tabs.add(src, line=50))
        v = tabs.current
        v.width, v.height = 30, 10
        v.lines()
        v.line_width = v.width
        v._apply_pending_line()

        self.assertEqual(v.focus_line, 50)
        self.assertGreaterEqual(len(v.focus_rows), 2)
        joined = "".join(side_view.plain(v.rows[r]) for r in v.focus_rows)
        self.assertIn("target_line_50", joined)
        self.assertLessEqual(v.top, v.focus_rows[0])
        self.assertLess(v.focus_rows[0], v.top + v.height)

        # Resizing updates focus_rows to track logical line 50 after reflow.
        v.width = 90
        v.lines()
        self.assertEqual(len(v.focus_rows), 1)
        self.assertIn("target_line_50", side_view.plain(v.rows[v.focus_rows[0]]))

        # Jumping to another line on an already-open tab updates scroll and highlight.
        self.assertTrue(tabs.add(src, line=95))
        self.assertEqual(v.focus_line, 95)
        self.assertIn("value_95", side_view.plain(v.rows[v.focus_rows[0]]))

    def test_viewer_markdown_and_clamped_line(self):
        v = side_view.Viewer(self.readme, self.root)
        v.width, v.height = 40, 8
        v.goto_line(41)
        v.lines()
        v.line_width = v.width
        v._apply_pending_line()
        self.assertEqual(v.focus_line, 41)
        self.assertTrue(v.focus_rows)
        self.assertIn("Paragraph number 20", side_view.plain(v.rows[v.focus_rows[0]]))

        v.goto_line(9999)
        self.assertEqual(v.focus_line, len(self.readme.read_text().splitlines()))


if __name__ == "__main__":
    unittest.main()
