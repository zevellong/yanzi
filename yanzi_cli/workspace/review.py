"""A bounded, on-demand ledger for one completed local Codex turn."""

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from yanzi_cli.workspace import answer, control
from yanzi_cli.workspace.i18n import translator


def items(home, sid):
    with closing(answer.readonly(home / "thread_history_1.sqlite")) as db:
        turn = db.execute(
            "SELECT turn_id, final_agent_item_id FROM thread_turns WHERE thread_id=? "
            "AND status='completed' ORDER BY rollout_ordinal DESC LIMIT 1",
            (sid,),
        ).fetchone()
        if not turn:
            return
        # A single patch may contain a huge embedded diff. Never load it unbounded.
        rows = db.execute(
            """SELECT CASE WHEN length(CAST(item_json AS BLOB)) <= 262144 THEN item_json END
               FROM thread_items WHERE thread_id=? AND turn_id=? AND
               (item_type='fileChange' OR (item_type='agentMessage' AND item_id=?))
               ORDER BY rollout_ordinal LIMIT 33""",
            (sid, *turn),
        )
        for (raw,) in rows:
            yield json.loads(raw) if raw else None


def summary(project, records, tr):
    labels = {
        "add": tr("新增", "Added"),
        "update": tr("修改", "Updated"),
        "delete": tr("删除", "Deleted"),
        "move": tr("移至", "Moved to"),
    }
    changes, mentions = [], []
    partial = False
    for i, record in enumerate(records):
        if i == 32:
            partial = True
            break
        if not isinstance(record, dict):
            partial = True
            continue
        if record.get("type") == "fileChange" and record.get("status") == "completed":
            for change in record.get("changes", []):
                if len(changes) >= 40:
                    partial = True
                    break
                kind = change["kind"]
                dest = kind.get("move_path")
                op = "move" if dest else kind["type"]
                if op in labels:
                    changes.append((op, dest or change["path"]))
        elif record.get("type") == "agentMessage":
            for match in answer.LINK.finditer(record.get("text") or ""):
                if len(mentions) >= 24:
                    partial = True
                    break
                if match["dest"]:
                    url = urlsplit(match["dest"].strip("<>"))
                    if url.scheme in ("", "file") and not url.netloc and url.path:
                        mentions.append(("link", unquote(url.path)))

    result = []
    for heading, entries in [
        (tr("已完成的文件操作", "Completed file operations"), changes),
        (tr("回答引用的文件", "Files linked in the reply"), mentions),
    ]:
        group = []
        for op, raw in dict.fromkeys(entries):
            if not isinstance(raw, str) or not raw.isprintable() or len(raw) > 512:
                partial = True
                continue
            try:
                path = (project / raw).resolve()
                relative = path.relative_to(project).as_posix()
                if not relative.isprintable() or len(relative) > 512:
                    continue
                exists = op != "delete" and path.is_file()
            except (ValueError, OSError, RuntimeError):
                continue
            if op == "link" and not exists:
                continue
            label = re.sub(r"([^\w ./-])", r"\\\1", relative)
            entry = f"[{label}]({quote(relative)})" if exists else label
            group.append(f"- {labels.get(op, '')} {entry}")
        if group:
            result.extend(["## " + heading, "", *group, ""])
    result.append(
        tr(
            "仅列最近完成一轮的记录。引用不代表改动，链接打开当前文件。",
            "Latest completed turn only. References do not imply edits. Links open current files.",
        )
        if result
        else tr(
            "没有可展示的记录。Shell 操作可能未记录。",
            "No entries to show. Shell edits may be missing.",
        )
    )
    if partial:
        result.append(
            tr(
                "部分记录因大小或数量限制省略。",
                "Some records were omitted due to size or count limits.",
            )
        )
    return "\n".join(result)


def show(tabs, thread):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    tr = translator(os.getenv("YANZI_LANG"))
    try:
        title = control.fmt("#{pane_title}")
        sid, cwd, mode, _ = answer.session(home, title)
        if sid != thread or mode != "paginated" or not Path(cwd).is_absolute():
            return False
        project = Path(cwd).resolve(strict=True)
        text = summary(project, items(home, sid), tr)
        if control.fmt("#{pane_title}") != title:
            return False
        tabs.note(project, tr("本轮审阅", "Turn review"), text, "md")
        return True
    except (
        answer.Unavailable,
        sqlite3.Error,
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        return False
