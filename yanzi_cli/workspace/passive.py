"""Small Side requests from the local MCP client. Never dispatch keys or open apps."""

import json
import time
from contextlib import suppress
from pathlib import Path
from subprocess import SubprocessError

from yanzi_cli import mcp
from yanzi_cli.workspace import hub, scope


def capture(view):
    mark = view.visual
    if mark and not mark.dragged:
        return (
            time.monotonic(),
            id(view.rows),
            mark.anchor,
            mark.row,
            mark.col,
            mark.linewise,
        )
    return None


def selected_text(view):
    if view.visual:
        return None if view.visual.dragged else view.visual.text()[:2049]
    recent = getattr(view, "recent_selection", None)
    if not recent:
        return None
    stamp, rows, anchor, row, col, whole = recent
    if (
        time.monotonic() - stamp > 90
        or rows != id(view.rows)
        or max(anchor[0], row) >= len(view.rows)
    ):
        view.recent_selection = None
        return None
    from yanzi_cli.workspace.visual import Selection

    mark = Selection(view.rows, row, whole)
    mark.anchor, mark.col = anchor, col
    return mark.text()[:2049]


def context(side, tabs, project, selection):
    def local(v):
        return (
            isinstance(v.key, Path)
            and v.key.is_relative_to(project)
            and str(v.key).isprintable()
        )

    names = [str(v.key) for v in tabs.items if local(v)]
    visible = (
        tabs.available
        and not side.hidden
        and not side.suspended
        and not side.active_agent
    )
    result = {
        "visible": bool(visible),
        "tabs": [n[:512] for n in names[-6:]],
        "count": len(names),
    }
    notes = [v.note for v in tabs.items if v.note and v.link_base == project]
    if notes:
        result["notes"] = notes
    if not visible or tabs.browser.active:
        return result
    v = tabs.current
    if v.note and v.link_base == project:
        result["note"] = v.note
    elif local(v):
        result["path"] = str(v.key)
    else:
        return result
    if v.text:
        result["view"] = "table" if v.table_mode else "text"
        if v.rows:
            end = min(len(v.rows), v.top + v.height)
            result["rows"] = [v.top + 1, end]
            if not v.table_mode and v.source_rows:
                lines = [
                    n
                    for n, (start, stop) in v.source_rows.items()
                    if start < end
                    and stop > v.top
                    and (not v.source_count or n <= v.source_count)
                ]
                if lines:
                    result["lines"] = [lines[0], lines[-1]]
        if selection:
            selected = selected_text(v)
            if selected is not None:
                result["selection"] = selected[:2048]
                result["truncated"] = len(selected) > 2048
    else:
        result["view"] = "layout" if v.paged else "image"
        if v.paged:
            result.update(page=v.page + 1, pages=v.total)
    return result


def apply(side, tabs, request):
    name, args, directory, sid = request
    if name not in (mcp.PREVIEW, mcp.NOTE, mcp.CONTEXT):
        raise ValueError
    mcp.validate(name, args)
    root = scope.state().parent
    w = next(
        (
            w
            for w in hub.windows(root, True)
            if w.main == scope.MAIN and w.active and not w.dead
        ),
        None,
    )
    if not w or w.sid != sid:
        raise mcp.ToolError("no_active_window")
    flags = hub.tm(
        root,
        "display",
        "-pt",
        w.main,
        "#{pane_active}|#{@fullscreen}|#{E:@native_side}|#{pane_current_path}",
    )
    active, zoom, chat, cwd = flags.split("|", 3)
    project = Path(cwd).resolve(strict=True)
    if str(project) != directory:
        raise mcp.ToolError("no_active_window")
    if side.suspended or side.active_agent or chat == "1":
        raise mcp.ToolError("busy")
    if w.local and w.host == "codex":
        # The MCP call may beat the periodic thread notification. Switch books
        # only after verifying the live pane and the requested thread.
        if not w.live_thread:
            raise mcp.ToolError("no_active_window")
        if side.thread != sid:
            tabs = side.sync_thread(tabs, passive=True)
            if side.thread != sid:
                raise mcp.ToolError("no_active_window")
    if name == mcp.CONTEXT:
        return context(side, tabs, project, args.get("include_selection"))
    if active != "1" or zoom == "1" or tabs.browser.active:
        raise mcp.ToolError("busy")
    if tabs.available and (
        tabs.current.query is not None or tabs.current.visual or tabs.current.monitor
    ):
        raise mcp.ToolError("busy")
    if name == mcp.NOTE:
        title = args["title"]
        if not any(v.note == title for v in tabs.items):
            books = [tabs, *(book[0] for book in side.books.values())]
            if sum(bool(v.note) for book in books for v in book.items) >= 8:
                raise mcp.ToolError("note_limit")
        tabs.note(project, title, args["content"], args.get("format", "md"))
        result = {"accepted": True, "note": title}
    else:
        path = mcp.target(project, args)
        if not tabs.add(path, line=args.get("line")):
            raise ValueError
        result = {"accepted": True, "path": str(path)}
    v = tabs.current
    if "view" in args:
        v.text = True
        if v.table_mode != (args["view"] == "table"):
            v.toggle_table()
    if "page" in args:
        v.text = False
        v.page = args["page"] - 1
    if side.hidden:
        hub.tm(
            root,
            "set",
            "-wu",
            "-t",
            w.main,
            "@side_hidden",
            ";",
            "if-shell",
            "-t",
            w.main,
            "-F",
            "#{window_zoomed_flag}",
            f"resize-pane -Z -t {w.main}",
        )
        side.hidden = False
    v.dirty = True
    return result


def receive(side, tabs, data, peer):
    if (
        not isinstance(peer, str)
        or Path(peer).parent.parent != scope.state()
        or Path(peer).name != "r"
    ):
        return
    try:
        result = apply(side, tabs, json.loads(data))
        encoded = json.dumps(result, ensure_ascii=False).encode()
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        SubprocessError,
        RecursionError,
        RuntimeError,
    ) as exc:
        encoded = json.dumps(mcp.unavailable(exc)).encode()
        if not (side.next_tabs or tabs).available:
            with suppress(OSError, SubprocessError):
                side.hide(empty=True)
    with suppress(OSError):
        side.inbox.sendto(encoded, peer)
