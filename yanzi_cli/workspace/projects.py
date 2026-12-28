"""Project directory index. The bookmark file stores data only, never CLI options."""

import fcntl
import json
import os
import re
import tempfile
import time
import tomllib
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from yanzi_cli.agents import AGENTS, indexes


@dataclass(frozen=True)
class Bookmark:
    path: str
    name: str = ""
    agent: str = ""


@dataclass
class Project:
    bookmark: Bookmark
    saved: bool = False
    entries: list[tuple[str, indexes.Session]] = field(default_factory=list)

    @property
    def path(self):
        return self.bookmark.path

    @property
    def name(self):
        return self.bookmark.name or Path(self.path).name or "/"

    def agent(self, default):
        return self.bookmark.agent or (self.entries[0][0] if self.entries else default)


def state_dir():
    return Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "yanzi"


class Scratch(str):
    """Only a freshly created temporary directory gets a cleanup record."""


def scratch():
    root = state_dir() / "scratch"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return Scratch(
        tempfile.mkdtemp(prefix=time.strftime("%Y-%m-%d-"), dir=root.resolve())
    )


def track(workspace, cwd):
    if isinstance(cwd, Scratch):
        folder = Path(cwd)
        meta = folder.stat()
        (workspace / ("scratch-" + folder.name)).write_text(
            f"{meta.st_dev}:{meta.st_ino}"
        )


def cleanup(workspace):
    # A detached workspace still owns its scratch folders. Only remove empty
    # originals once all its windows have closed, never files or replacements.
    for marker in workspace.glob("scratch-*"):
        name = marker.name.removeprefix("scratch-")
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9_]{8}", name):
            continue
        with suppress(OSError, UnicodeError):
            directory = state_dir() / "scratch" / name
            meta = directory.lstat()
            if marker.read_text() == f"{meta.st_dev}:{meta.st_ino}":
                directory.rmdir()


def temporary(path):
    if not isinstance(path, str) or "/scratch/" not in path:
        return False
    base = state_dir() / "scratch"
    return Path(path).is_relative_to(base) or Path(path).is_relative_to(base.resolve())


def config():
    return (
        Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "yanzi/projects.toml"
    )


def load():
    try:
        with config().open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return []
    if data.keys() - {"projects"} or not isinstance(data.get("projects", []), list):
        raise ValueError("projects.toml")
    records = {}
    for row in data.get("projects", []):
        if not isinstance(row, dict) or row.keys() - {"path", "name", "agent"}:
            raise ValueError("projects.toml")
        if not all(
            isinstance(v, str) and (not v or v.isprintable()) for v in row.values()
        ):
            raise ValueError("projects.toml")
        bookmark = Bookmark(
            os.path.normpath(os.path.expanduser(row.get("path", ""))),
            row.get("name", ""),
            row.get("agent", ""),
        )
        if (
            not os.path.isabs(bookmark.path)
            or temporary(bookmark.path)
            or bookmark.path in records
            or (bookmark.agent and bookmark.agent not in AGENTS)
        ):
            raise ValueError("projects.toml")
        records[bookmark.path] = bookmark
    return list(records.values())


def save(bookmark, *, remove=False):
    """Read after acquiring the lock so two open launchers keep each other's edits."""
    from yanzi_cli.workspace.settings import atomic

    if (
        not os.path.isabs(bookmark.path)
        or not bookmark.path.isprintable()
        or temporary(bookmark.path)
    ):
        raise ValueError("Invalid bookmark")
    path = config()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pins = {b.path: b for b in load()}
        if remove:
            pins.pop(bookmark.path, None)
        else:
            pins.setdefault(bookmark.path, bookmark)
        lines = []
        for pin in pins.values():
            lines.append("[[projects]]")
            for key in ("path", "name", "agent"):
                if value := getattr(pin, key):
                    lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
            lines.append("")
        atomic(path, "\n".join(lines))
    return list(pins.values())


def aggregate(index, pins):
    """Merge exact absolute directories without walking or statting project trees."""
    by_path = {b.path: Project(b, True) for b in pins}
    for host, rows in index.items():
        for item in rows:
            if (
                not isinstance(item.cwd, str)
                or not os.path.isabs(item.cwd)
                or not item.cwd.isprintable()
                or temporary(item.cwd)
            ):
                continue
            path = os.path.normpath(item.cwd)
            if path not in by_path:
                by_path[path] = Project(Bookmark(path))
            by_path[path].entries.append((host, item))
    for p in by_path.values():
        p.entries.sort(key=lambda pair: pair[1].updated, reverse=True)
    # Stable ordering preserves the user's numbered bookmarks.
    return sorted(
        by_path.values(),
        key=lambda p: (0, 0) if p.saved else (1, -p.entries[0][1].updated),
    )
