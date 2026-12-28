import os
import runpy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

picker = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "yanzi_cli/workspace/picker_status.py")
)
HEADER = " Resume a previous session\n\n Filter\n\n Type to search\n\n"
SID = "00112233-4455-6677-8899-001122334455"


class Status(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.meta = sqlite3.connect(self.home / "state_5.sqlite")
        self.history = sqlite3.connect(self.home / "thread_history_1.sqlite")
        self.addCleanup(self.meta.close)
        self.addCleanup(self.history.close)
        lang = patch.dict(os.environ, YANZI_LANG="zh")
        lang.start()
        self.addCleanup(lang.stop)
        with self.meta as db:
            db.execute(
                "create table threads(id,name,title,preview,first_user_message,history_mode,thread_source)"
            )
            db.execute(
                "insert into threads values(?, '研究任务','提问','提问','提问','paginated','user')",
                (SID,),
            )
            db.execute(
                "insert into threads values('side', '研究任务','提问','提问','提问','paginated','tui_side_chat')"
            )
        with self.history as db:
            db.execute("create table thread_turns(thread_id,status,rollout_ordinal)")
            db.execute("insert into thread_turns values(?,'completed',1)", (SID,))

    def render(self, selected):
        return picker["detail"](self.home, HEADER + selected)

    def test_latest_state_and_name(self):
        self.assertEqual(self.render("  › 2d ago      提问"), "✓ 已完成  研究任务")
        for index, (key, label) in enumerate(picker["labels"].STATUS.items(), 2):
            with self.history as db:
                db.execute("insert into thread_turns values(?,?,?)", (SID, key, index))
            self.assertIn(label, self.render("  › 研究任务"))
        with patch.dict(os.environ, YANZI_LANG="en"):
            self.assertIn("Input", self.render("  › 研究任务"))

    def test_collisions_and_identity(self):
        with self.meta as db:
            db.execute(
                "insert into threads values('other','研究任务','','','','paginated','user')"
            )
        self.assertIn("Ctrl+E", self.render("  › 研究任务"))
        self.assertEqual(
            self.render("  ⌄ 研究任务\n    │ Session:    " + SID), "✓ 已完成  研究任务"
        )
        self.assertEqual(self.render("    研究任务"), "")
        self.assertEqual(picker["detail"](self.home, "› draft"), "")

    def test_local_fallback_and_controls(self):
        with self.meta as db:
            db.execute(
                "update threads set name=null,first_user_message='整理结果。后半句' where id=?",
                (SID,),
            )
        self.assertEqual(self.render("  › now         提问"), "✓ 已完成  整理结果")
        self.assertIsNone(
            self.meta.execute("select name from threads where id=?", (SID,)).fetchone()[
                0
            ]
        )
        with self.meta as db:
            db.execute(
                "update threads set name=?,history_mode='legacy' where id=?",
                ("A\x1b#(echo example)\nB", SID),
            )
        result = self.render("  › 提问")
        self.assertIn("未知", result)
        self.assertNotRegex(result, r"[#\n\x1b]")
