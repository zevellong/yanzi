"""Recover Codex Markdown destinations when the native pager drops OSC 8."""

import os
import re
import sqlite3
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from urllib.parse import unquote, urlsplit

LAB = Path(__file__).resolve().parent
from yanzi_cli.preview import targets as paths
from yanzi_cli.workspace import answer


def label_lines(text):
    # Links shown as literal examples are not rendered anchors.
    fence = None
    for line in text.splitlines():
        mark = answer.FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line[mark.end():].strip():
                fence = None
        elif mark:
            fence = mark[1]
        else:
            if "](" not in line:
                continue
            pairs = []
            for match in answer.LINK.finditer(line):
                if not match["code"]:
                    pairs.extend(paths.labels(match[0]))
            if pairs:
                yield pairs


def destinations(title):
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    sid, cwd, mode, rollout = answer.session(home, title)
    base = Path(cwd)
    if not base.is_absolute():
        return {}, {}, None
    links, groups = {}, {}
    for text in answer.linked_messages(home, sid, mode, rollout):
        for pairs in label_lines(text):
            for label, target in pairs:
                # Keep ambiguous labels ambiguous even if one file was removed.
                links.setdefault(label, set()).add(target)
            if len(pairs) > 1:
                names, targets = zip(*pairs)
                if len(set(names)) == len(names):
                    groups.setdefault(names, set()).add(targets)
    return links, groups, base


def local(target, base):
    try:
        url = urlsplit(target)
        if url.scheme == "file":
            return paths.normal(target, base)
        if url.query or url.netloc:
            return None
        if url.scheme:
            # A bare auth.py:142 looks like a URI scheme to urlsplit.
            stem, line = paths.split_line_suffix(target)
            if line is None or ":" in stem:
                return None
        raw = unquote(target.partition("#")[0], errors="strict")
        if "://" in raw or raw.startswith(("file:", "//")):
            return None
        if paths.LINE_FRAGMENT.fullmatch(url.fragment):
            raw += "#" + url.fragment
        return paths.normal(raw, base)
    except (OSError, ValueError):
        return None


def fragments(rows, raw, escape):
    """Collect underlined runs in character offsets. Skip SGR colour operands."""
    underline = reverse = foreground = background = False
    for y, (line, _) in enumerate(rows):
        pos = start = 0
        runs = []
        for token in escape.finditer(raw[y]):
            size = token.start() - start
            # Codex replaces the cursor glyph with inverse video or a contrasting
            # colour pair. A reversed selection can also cover whole separators.
            cursor = size == 1 and (reverse or (foreground and background))
            if size and (underline or (cursor and line[pos:pos+1].strip())):
                if runs and runs[-1][1] == pos:
                    runs[-1] = (runs[-1][0], pos + size)
                else:
                    runs.append((pos, pos + size))
            pos += size
            start = token.end()
            if not token[0].endswith("m"):
                continue
            codes = iter(token[0][2:-1].split(";"))
            for code in codes:
                if code in ("38", "48", "58"):
                    foreground |= code == "38"
                    background |= code == "48"
                    for _ in range(3 if next(codes, "") == "2" else 1):
                        next(codes, None)
                elif code in ("", "0"):
                    underline = reverse = foreground = background = False
                elif code == "39":
                    foreground = False
                elif code == "49":
                    background = False
                elif code in ("4", "24") or code.startswith("4:"):
                    underline = code not in ("24", "4:0")
                elif code in ("7", "27"):
                    reverse = code == "7"  # native cursor replaces one underlined glyph
        cursor = len(line) - pos == 1 and (reverse or (foreground and background))
        if pos < len(line) and (underline or cursor):
            if runs and runs[-1][1] == pos:
                pos = runs.pop()[0]
            runs.append((pos, len(line)))
        for a, b in runs:
            if line[a:b].strip():
                yield y, a, min(len(line), b)


def restore(rows, raw, title, escape):
    """Augment only complete, visible, unambiguous link spans, never plain titles."""
    runs = list(fragments(rows, raw.split("\n"), escape))
    if not runs and not any(" (" in line for line, _ in rows):
        return
    try:
        links, groups, base = destinations(title)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, answer.Unavailable):
        return
    if not links:
        return

    def put(parts, target):
        for y, a, b in parts:
            if any(i < b and j > a for i, j, _ in rows[y][1]):
                return
        uri = str(target) if isinstance(target, paths.FileTarget) else target.as_uri()
        for y, a, b in parts:
            rows[y][1].append((a, b, uri))

    # Recover a repeated title only when the complete ordered row has one
    # destination tuple in this thread. Never prefer a newer or existing file.
    by_row = {}
    for y, a, b in runs:
        by_row.setdefault(y, []).append((a, b))
    for y, spans in by_row.items():
        if len(spans) < 2:
            continue
        names = tuple(rows[y][0][a:b] for a, b in spans)
        candidates = groups.get(names, ())
        if len(candidates) == 1:
            for (a, b), target in zip(spans, next(iter(candidates))):
                if path := local(target, base):
                    put([(y, a, b)], path)

    for i, (y, a, b) in enumerate(runs):
        # Wrapping can introduce indentation and eat the space between words.
        names = {rows[y][0][a:b]}
        parts = [(y, a, b)]
        matches = set()
        if names & links.keys():
            matches.update(links[next(iter(names))])
        for ny, na, nb in runs[i + 1:]:
            if ny != y + 1 or b != len(rows[y][0]) or rows[ny][0][:na].strip():
                break
            tail = rows[ny][0][na:nb]
            names = {n + space + tail for n in names for space in ("", " ")
                     if len(n) + len(tail) <= 280 and any(k.startswith(n + space + tail) for k in links)}
            if not names:
                break
            parts.append((ny, na, nb))
            y, b = ny, nb
            for name in names & links.keys():
                matches.update(links[name])
        if len(matches) == 1 and (target := local(next(iter(matches)), base)):
            put(parts, target)

    # Codex can display directory links as “title (relative/path)” with
    # neither OSC 8 nor underline. Require both pieces to match the Markdown.
    for line_no, (line, _) in enumerate(rows):
        for match in re.finditer(r" \(([^()]+)\)", line):
            prefix = line[:match.start()]
            for label, values in links.items():
                if not prefix.endswith(label) or len(values) != 1:
                    continue
                target = local(next(iter(values)), base)
                if isinstance(target, Path) and target.is_dir() and local(match[1], base) == target:
                    put([(line_no, len(prefix) - len(label), match.end())], target)
                break
