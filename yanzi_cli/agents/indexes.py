"""Read-only local indexes. Do not start an agent or inspect credentials."""

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


class Session(NamedTuple):
    sid: str
    title: str
    cwd: str
    updated: float
    paginated: bool = False


def clean(text):
    # User prompts and native titles are untrusted terminal content.
    text = re.sub(
        r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(text or "")
    )
    text = re.sub(r"\b(?:sk-|ghp_|github_pat_)[\w-]{12,}", "••••", text)
    return " ".join(text.split())[:300]


def readonly(file):
    return sqlite3.connect(file.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.2)


def codex():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    dbfile = home / "state_5.sqlite"
    if not dbfile.is_file():
        return
    with closing(readonly(dbfile)) as db:
        cols = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
        # Optional columns vary between CLI releases.
        title = "coalesce(nullif(name,''),title)" if "name" in cols else "title"
        stamp = (
            "coalesce(recency_at,updated_at)" if "recency_at" in cols else "updated_at"
        )
        where = ["archived=0"]
        if "source" in cols:
            where.append("source NOT LIKE '%subagent%'")
        if "thread_source" in cols:
            where.append(
                "coalesce(thread_source,'user') NOT IN ('subagent','tui_side_chat')"
            )
        if "attached_thread_parent_id" in cols:
            where.append("attached_thread_parent_id IS NULL")
        mode = "history_mode" if "history_mode" in cols else "NULL"
        query = (
            f"SELECT id,substr({title},1,400),cwd,{stamp},{mode} FROM threads WHERE "
            + " AND ".join(where)
        )
        for sid, title, cwd, stamp, history in db.execute(query):
            if ID.fullmatch(sid or ""):
                yield Session(
                    sid,
                    clean(title) or sid[:8],
                    cwd or "",
                    stamp or 0,
                    history == "paginated",
                )


def records(file, limit, tail=False):
    with file.open("rb") as stream:
        if tail:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - limit))
        for line in stream.read(limit).splitlines():
            if line.startswith(b"{"):
                try:
                    obj = json.loads(line)
                except (UnicodeError, ValueError):
                    continue
                if isinstance(obj, dict):
                    yield obj


def claude():
    home = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    history = home / "history.jsonl"
    index = {}
    if history.is_file():
        for row in records(history, 4 << 20, tail=True):
            sid = row.get("sessionId")
            if isinstance(sid, str) and row.get("project"):
                index.setdefault(sid, (row["project"], row.get("display")))
    # Never walk subagent, tool-output or file-history directories.
    for file in (home / "projects").glob("*/*.jsonl"):
        sid = file.stem
        if not ID.fullmatch(sid) or file.is_symlink() or not file.is_file():
            continue
        cwd, prompt = index.get(sid, ("", ""))
        title = auto = ""
        try:
            info = file.stat()
            if not info.st_size:
                continue
            # Only sample the edges of transcripts, which can be hundreds of MB.
            for tail in [False, True] if info.st_size > 65536 else [False]:
                for r in records(file, 65536, tail):
                    if r.get("isSidechain") or r.get("sessionId", sid) != sid:
                        continue
                    cwd = cwd or r.get("cwd")
                    title = r.get("customTitle") or title
                    auto = r.get("aiTitle") or auto
                    if not prompt and r.get("type") == "user" and not r.get("isMeta"):
                        msg = r.get("message")
                        body = msg.get("content") if isinstance(msg, dict) else ""
                        if isinstance(body, list):
                            body = next(
                                (
                                    b.get("text")
                                    for b in body
                                    if isinstance(b, dict) and b.get("type") == "text"
                                ),
                                "",
                            )
                        if isinstance(body, str) and not body.startswith("<"):
                            prompt = body
            if cwd or title or auto or prompt:
                yield Session(
                    sid,
                    clean(title or auto or prompt) or sid[:8],
                    cwd or "",
                    info.st_mtime,
                )
        except OSError:
            continue


def agy():
    home = Path.home() / ".gemini/antigravity-cli"
    folder = home / "conversations"
    dbfile = home / "conversation_summaries.db"
    meta = {}
    if dbfile.is_file():
        with closing(readonly(dbfile)) as db:
            for sid, title, preview, uris, stamp in db.execute(
                "SELECT conversation_id,title,substr(preview,1,400),workspace_uris,"
                "last_modified_time FROM conversation_summaries "
                "WHERE coalesce(parent_conversation_id,'')=''"
            ):
                cwd = ""
                try:
                    for uri in json.loads(uris or "[]"):
                        url = urlsplit(uri)
                        if url.scheme == "file" and url.netloc in ("", "localhost"):
                            cwd = unquote(url.path)
                            break
                except (ValueError, TypeError, AttributeError):
                    pass
                try:
                    updated = datetime.fromisoformat(stamp).timestamp()
                except (OSError, OverflowError, ValueError, TypeError):
                    updated = 0
                meta[sid] = (clean(title or preview), cwd, updated)
            children = {
                r[0]
                for r in db.execute(
                    "SELECT conversation_id FROM conversation_summaries WHERE parent_conversation_id<>''"
                )
            }
    else:
        children = set()
    # The summaries database retains stale entries after a conversation is removed.
    for file in folder.glob("*.db"):
        sid = file.stem
        if not ID.fullmatch(sid) or sid in children or not file.is_file():
            continue
        title, cwd, updated = meta.get(sid, ("", "", 0))
        yield Session(
            sid, title or sid[:8], cwd, updated if updated > 0 else file.stat().st_mtime
        )


def turn_states(rows):
    """Read one indexed turn per visible thread. No title or cwd matching."""
    ids = [row.sid for row in rows if row.paginated]
    if not ids:
        return {}
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    path = home / "thread_history_1.sqlite"
    states = {}
    try:
        with closing(readonly(path)) as db:
            db.execute("PRAGMA busy_timeout = 30")
            db.execute("BEGIN")
            for sid in ids:
                result = db.execute(
                    "SELECT status FROM thread_turns WHERE thread_id=? "
                    "ORDER BY rollout_ordinal DESC LIMIT 1",
                    (sid,),
                ).fetchone()
                if result:
                    states[sid] = result[0]
    except (OSError, sqlite3.Error):
        return {}
    return states
