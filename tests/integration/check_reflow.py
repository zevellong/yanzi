"""Exercise a TSV link whose screen row shifts when the Output pane shrinks."""

import os
import runpy
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))


def check(preview, speed):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = parts["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d, SIDE_REMOTE="1")
        with (root / "home/config.toml").open("a") as cfg:
            cfg.write(f"mouse_scroll_speed = {speed}.0\n")
        (root / "list.tsv").write_text("name\tcount\nexample\t4\n")
        f = next(root.rglob("rollout*.jsonl"))
        before = r"\n".join(f"para{i:02d} " + "text " * 22 for i in range(13))
        after = r"\n".join(f"end{i:02d} " + "after " * 18 for i in range(7))
        f.write_text(
            f.read_text()
            .replace("- [ReportLabel]", before + r"\n\n- [ReportLabel]")
            .replace("report.md", "list.tsv")
            .replace("https://example.org/)", "https://example.org/)" + r"\n\n" + after)
        )
        with parts["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)
            os.write(t.fd, b"retained-draft")
            t.wait(lambda s: "retained-draft" in s)
            if preview:
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda s: "v mark" in s)

            def row():
                return next(
                    i
                    for i, l in enumerate(t.read().splitlines(), 1)
                    if "ReportLabel" in l
                )

            y = row()
            os.write(t.fd, f"\x1b[<0;6;{y}M\x1b[<0;6;{y}m".encode())
            t.wait(lambda _: "example" in t.tm("capturep", "-p", "-t", "%1"))
            time.sleep(0.35)
            current = row()
            assert abs(current - y) <= speed // 2, (preview, speed, y, current)
            if preview:
                os.write(t.fd, b"\x1b[17~")
            t.wait(lambda s: "retained-draft" in s)
            print("PASS", "Preview" if preview else "Insert", speed, y, current)


if __name__ == "__main__":
    locate = runpy.run_path(str(LAB / "hints.py"))["label_row"]
    assert locate(["表格一", "表格一"], "表格一") is None
    assert locate(["a", "表格", "  说明"], "表格说明") == 1
    for preview in [True, False]:
        for speed in [1, 5]:
            check(preview, speed)
