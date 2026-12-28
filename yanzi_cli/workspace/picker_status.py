"""One read-only status line for the selected row of native Codex resume."""

import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from yanzi_cli.workspace import i18n as labels
from yanzi_cli.workspace.scope import MAIN

ICONS = {
    "completed": "✓",
    "failed": "×",
    "interrupted": "■",
    "inProgress": "●",
    "waitingOnApproval": "?",
    "waitingOnUserInput": "?",
}


def clean(text):
    # This is tmux status output. Disallow format directives and control bytes.
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", text or "")
    return " ".join(text.replace("#", "＃").split())


def selection(screen):
    lines = screen.splitlines()
    if not lines or lines[0].strip() != "Resume a previous session":
        return None
    for i, line in enumerate(lines[5:], 5):
        if not line.startswith(("  › ", "  ⌄ ")):
            continue
        sid = None
        if line.startswith("  ⌄ ") and i + 1 < len(lines):
            m = re.fullmatch(r"\s*│ Session:\s+([0-9a-f-]{36})\s*", lines[i + 1])
            if m:
                sid = m[1]
        row = re.sub(r"^(?:\d+\w+ ago|just now|now)\s{2,}", "", line[4:])
        if not sid and not row.strip():
            return None
        return sid, clean(row)
    return None


def readonly(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.05)


def identify(home, sid, row):
    # Compact mode shows only a label. Never infer identity from recency or
    # the row index, especially when native sorting and filtering change.
    with closing(readonly(home / "state_5.sqlite")) as db:
        rows = db.execute(
            """
            SELECT id, name, substr(title,1,512), substr(preview,1,512),
                   substr(first_user_message,1,512), history_mode
            FROM threads WHERE id=? OR (? IS NULL AND coalesce(thread_source,'user')='user')
        """,
            (sid, sid),
        )
        matches = []
        for thread, name, title, preview, prompt, mode in rows:
            names = [clean(t) for t in (name, title, preview, prompt)]
            if not sid and not any(
                t
                and (
                    row == t
                    or (row.endswith("…") and len(row) > 5 and t.startswith(row[:-1]))
                )
                for t in names
            ):
                continue
            if matches:
                return None
            # Retain explicit or native auto titles. The fallback is a local
            # display label only; no rename API and no model calls.
            concise = (
                names[0]
                or re.split(
                    r"[。！？!?]|\.\s", names[3] or names[1] or names[2], maxsplit=1
                )[0]
            )
            matches.append((thread, concise or row, mode))
        return matches[0] if matches else None


def detail(home, screen):
    selected = selection(screen)
    if not selected:
        return ""
    item = identify(home, *selected)
    if not item:
        return (
            "Ctrl+E Details" if os.getenv("YANZI_LANG") == "en" else "Ctrl+E 展开确认"
        )
    thread, title, mode = item
    status = None
    if mode == "paginated" and (home / "thread_history_1.sqlite").is_file():
        with closing(readonly(home / "thread_history_1.sqlite")) as db:
            last = db.execute(
                """SELECT status FROM thread_turns WHERE thread_id=?
                  ORDER BY rollout_ordinal DESC LIMIT 1""",
                (thread,),
            ).fetchone()
            if last:
                status = last[0]
    state = labels.tr(labels.STATUS.get(status, "未知"))
    label = title[:40] + ("…" if len(title) > 40 else "")
    return f"{ICONS.get(status, '·')} {state}  {label}"


if __name__ == "__main__":
    try:
        captured = subprocess.check_output(
            ["tmux", "-S", os.environ["YANZI_SOCKET"], "capturep", "-p", "-t", MAIN],
            text=True,
            timeout=0.4,
            stderr=subprocess.DEVNULL,
        )
        print(
            detail(
                Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve(),
                captured,
            )
        )
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, KeyError):
        print()
