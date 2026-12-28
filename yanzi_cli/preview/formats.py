"""Bounded, read-only source and delimited text layouts for Side."""

import csv
import io
import re
from itertools import islice

from rich.cells import cell_len
from rich.text import Text

LEXERS = {
    ".diff": "diff",
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".jsx": "jsx",
    ".rs": "rust",
    ".go": "go",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "bash",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".jsonl": "json",
    ".sql": "sql",
    ".r": "r",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".java": "java",
    ".lua": "lua",
    ".css": "css",
    ".ini": "ini",
    ".xml": "xml",
    ".rb": "ruby",
}
DELIMITERS = {".csv": ",", ".tsv": "\t"}
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?")


def source(text, extension):
    lexer = LEXERS.get(extension)
    # Large/minified files stay selectable without running a lexer over them.
    if lexer and len(text) <= 64_000 and all(len(s) <= 4096 for s in text.split("\n")):
        from rich.syntax import Syntax

        try:
            colored = Syntax(
                text, lexer, theme="one-dark", background_color="default"
            ).highlight(text)
            # Pygments may normalize newlines. Never shift source coordinates.
            if colored.plain == text or colored.plain == text + "\n":
                # Rich's Pygments adapter can add the theme background
                # to individual spans even with background_color="default".
                colored.stylize("on default")
                return colored[: len(text)]
        except (LookupError, ValueError, RecursionError):
            pass
    return Text(text)


def table(text, extension, width):
    """Keep a readable prefix of columns and preserve complete numeric cells."""
    from rich import box
    from rich.table import Table

    try:
        reader = csv.reader(
            io.StringIO(text, newline=""), delimiter=DELIMITERS[extension], strict=True
        )
        records = [
            [cell.replace("\n", " ↵ ").expandtabs(2) for cell in row]
            for row in islice(reader, 501)
        ]
    except csv.Error:
        return None, ""
    if not records or not records[0] or width < 10:
        return None, ""
    total = max(map(len, records))
    if total < 2 or total > 256:
        return None, ""
    more = len(records) > 500
    records = records[:500]
    sizes, limits, numeric = [], [], []
    for i in range(min(total, 24)):
        values = [row[i] for row in records if len(row) > i]
        nums = [s.strip() for s in values if NUMBER.fullmatch(s.strip())]
        right = bool(nums) and len(nums) >= max(1, len(values) - 1)
        limit = max(1, min(width, max(map(cell_len, values))))
        minimum = min(limit, max(4, max(map(len, nums), default=0)) if right else 6)
        if sum(sizes) + len(sizes) + minimum > width:
            break
        sizes.append(minimum)
        limits.append(limit)
        numeric.append(right)
    if not sizes:
        return None, ""
    while sum(sizes) + len(sizes) - 1 < width:
        choices = [idx for idx, n in enumerate(sizes) if n < limits[idx]]
        if not choices:
            break
        sizes[min(choices, key=sizes.__getitem__)] += 1
    result = Table(
        box=box.SIMPLE_HEAD,
        padding=(0, 0),
        collapse_padding=True,
        pad_edge=False,
        show_edge=False,
        header_style="bold cyan",
        highlight=False,
    )
    for idx, size in enumerate(sizes):
        header = records[0][idx] if idx < len(records[0]) else ""
        result.add_column(
            Text(header),
            width=size,
            no_wrap=True,
            overflow="ellipsis",
            justify="right" if numeric[idx] else "left",
        )
    for row in records[1:]:
        result.add_row(*(Text(cell) for cell in row[: len(sizes)]))
    return result, f"{len(records)}{'+' if more else ''} × {len(sizes)}/{total}"
