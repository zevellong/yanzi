"""Per-window Side navigation. History holds positions, never file contents."""

import os
import shutil
import subprocess
import tempfile
import zipfile
from collections import deque
from pathlib import Path
from typing import NamedTuple


class Position(NamedTuple):
    path: Path | object
    page: int
    top: int
    text: bool


def position(view):
    if view.monitor or view.browsing or not (isinstance(view.key, Path) or getattr(view, "note", None)):
        return None
    return Position(view.key, view.page, view.top, view.text)


def restore(view, pos):
    view.page, view.top, view.text = pos.page, pos.top, pos.text
    if view.text and view.rows:
        view.top = min(view.top, max(0, len(view.rows) - view.height))
    view.query = view.visual = view.match = None
    view.pending_line = view.focus_line = None
    view.focus_rows = ()
    view.search = view.notice = ""
    view.was_text = False
    view.dirty = True


def revisit(tabs, key):
    if isinstance(key, Path):
        return available(key) and tabs.add(key)
    # Opaque identities only work while the exact temporary card remains open.
    for i, view in enumerate(tabs.items):
        if view.key is key:
            tabs.select(i)
            return True
    return False


def available(path):
    try:
        return path.is_file() and not path.is_symlink() and os.access(path, os.R_OK)
    except OSError:
        return False


class Reading:
    def __init__(self):
        self.closed = deque(maxlen=24)
        self.recent = deque(maxlen=80)
        self.visited = []
        self.marks = {}
        self.previous = None
        self.back = deque(maxlen=80)
        self.forward = deque(maxlen=80)
        self.travelling = False

    position = staticmethod(position)

    def moved(self, start, view):
        if start and start != position(view):
            self.previous = start
            self.remember(start)

    def remember(self, source):
        if not self.travelling and source:
            if not self.back or self.back[-1] != source:
                self.back.append(source)
            self.forward.clear()

    def travel(self, tabs, forward):
        past, future = (self.forward, self.back) if forward else (self.back, self.forward)
        source = position(tabs.current)
        if not source:
            return False
        self.travelling = True
        try:
            while past:
                dest = past.pop()
                if dest != source and revisit(tabs, dest.path):
                    future.append(source)
                    self.previous = source
                    restore(tabs.current, dest)
                    return True
            return False
        finally:
            self.travelling = False

    def visit(self, path):
        if path in self.recent:
            self.recent.remove(path)
        self.recent.appendleft(path)

    def select(self, view):
        if self.visited and self.visited[0] is not view and position(view):
            self.remember(position(self.visited[0]))
        if view in self.visited:
            self.visited.remove(view)
        self.visited.insert(0, view)
        if (pos := position(view)) and isinstance(pos.path, Path):
            self.visit(pos.path)

    def close(self, view, index):
        if view in self.visited:
            self.visited.remove(view)
        if (pos := position(view)) and isinstance(pos.path, Path):
            self.closed.append((pos, index))

    def compare(self, tabs):
        other = next((v for v in self.visited if v is not tabs.current), None)
        if other is None:
            return False
        tabs.select(tabs.items.index(other))
        return True

    def reopen(self, tabs):
        while self.closed:
            pos, index = self.closed.pop()
            if not available(pos.path) or any(v.key == pos.path for v in tabs.items):
                continue
            if not tabs.add(pos.path):
                continue
            restored = tabs.current
            tabs.items.remove(restored)
            tabs.index = min(index, len(tabs.items))
            tabs.items.insert(tabs.index, restored)
            restore(restored, pos)
            return True
        return False

    def jump(self, tabs, key):
        dest = self.previous if key == chr(96) else self.marks.get(key)
        if not dest:
            return False
        source = position(tabs.current)
        if not revisit(tabs, dest.path):
            return False
        if source and source != dest:
            self.previous = source
            self.remember(source)
        restore(tabs.current, dest)
        return True

    def refresh_changed(self, tabs, *, explicit=False):
        """Refresh a cached text preview without interrupting a gesture or a search."""
        view = tabs.current
        if (not isinstance(view.key, Path) or not position(view) or not view.text or view.paged or view.hints
                or view.query is not None or getattr(tabs.channel, "text_press", None)
                or (view.visual and not (explicit and view.visual.dragged))):
            return
        try:
            current = view.key.stat(follow_symlinks=False)
        except OSError:
            return
        old = view.meta
        if (not os.path.samestat(old, current) or old.st_mtime_ns != current.st_mtime_ns
                or old.st_size != current.st_size):
            if not self.reload(tabs) and view.notice != "无法刷新文件":
                view.notice = "无法刷新文件"
                view.dirty = True

    def reload(self, tabs):
        old = tabs.current
        pos = position(old)
        if not pos or not isinstance(pos.path, Path) or not available(pos.path):
            return False
        # Rebuild in a fresh cache so PDF pages and HTML rasters cannot go stale.
        try:
            temp = tempfile.mkdtemp(dir=tabs.temp)
        except OSError:
            return False
        try:
            new = type(old)(pos.path, temp)
            new.tabs, new.ref = tabs, tabs.ref
            new.width, new.height = old.width, old.height
            restore(new, pos)
            if new.text:
                new.lines()
                new.line_width = new.width
        except (
            OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            zipfile.BadZipFile, ImportError, IndexError, AttributeError,
        ):
            shutil.rmtree(temp, ignore_errors=True)
            return False
        tabs.items[tabs.index] = new
        self.visited = [new if v is old else v for v in self.visited]
        shutil.rmtree(old.tmp, ignore_errors=True)
        return True

    def locations(self, tabs):
        opened = {v.src for v in tabs.items}
        destinations = list(enumerate(v.src for v in tabs.items))
        destinations.extend((None, path) for path in self.recent if path not in opened)
        return destinations
