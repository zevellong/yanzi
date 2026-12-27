"""Directory browsing and passive HTML reading for the preview pane."""

import http.client
import os
import re
import time
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit


class FileTree:
    def __init__(self, path):
        self.root = path if path.is_dir() else path.parent
        self.expanded = {self.root}
        self.dot = path.name.startswith(".")
        self.top = self.index = 0
        self.refresh(path)

    def refresh(self, keep=None):
        self.rows = []
        self.warning = ""

        def visit(path, depth):
            if depth > 48 or len(self.rows) >= 5000:
                self.warning = "已到显示上限，按 Enter 进入子目录"
                return
            directory = not path.is_symlink() and path.is_dir()
            self.rows.append((path, depth, directory))
            if directory and path in self.expanded:
                try:
                    children = []
                    with os.scandir(path) as entries:
                        for entry in entries:
                            if not self.dot and entry.name.startswith("."):
                                continue
                            children.append(
                                (
                                    not entry.is_dir(follow_symlinks=False),
                                    entry.name.casefold(),
                                    entry.name,
                                )
                            )
                            if len(children) >= 5000:
                                break
                    for _, _, name in sorted(children):
                        visit(path / name, depth + 1)
                        if len(self.rows) >= 5000:
                            break
                except OSError:
                    self.warning = "无法读取该目录"

        visit(self.root, 0)
        self.index = next((i for i, r in enumerate(self.rows) if r[0] == keep), 0)

    @property
    def current(self):
        return self.rows[self.index][0]

    def move(self, amount):
        self.index = max(0, min(self.index + amount, len(self.rows) - 1))

    def adjust(self, height):
        self.top = max(
            0,
            min(
                max(self.top, self.index - height + 1),
                self.index,
                len(self.rows) - height,
            ),
        )

    def text(self, i):
        path, depth, directory = self.rows[i]
        prefix = "  " * depth
        if directory:
            mark = "▾ " if path in self.expanded else "▸ "
            return prefix + mark + (path.name + "/" if path.name else "/")
        return prefix + ("↗ " if path.is_symlink() else "  ") + path.name

    def action(self, key):
        p, _, directory = self.rows[self.index]
        if key == "dot":
            self.dot = not self.dot
        elif key == "parent" or (
            key == "collapse" and p == self.root and p not in self.expanded
        ):
            p = self.root
            self.root = self.root.parent
            self.expanded = {self.root}
        elif key == "collapse":
            if p in self.expanded:
                self.expanded.remove(p)
            else:
                p = p.parent
        elif key == "toggle" and directory:
            self.expanded.symmetric_difference_update({p})
        elif key == "enter" and directory:
            self.root = p
            self.expanded = {p}
            self.top = 0
        elif key == "expand" and directory:
            if p in self.expanded:
                if (
                    self.index + 1 < len(self.rows)
                    and self.rows[self.index + 1][1] > self.rows[self.index][1]
                ):
                    self.index += 1
                return
            self.expanded.add(p)
        elif key != "reload":
            return p
        self.refresh(p)


class Reader(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.parts = []
        self.links = []
        self.skip = 0
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "template", "svg"):
            self.skip += 1
        if self.skip:
            return
        if tag in (
            "li",
            "p",
            "div",
            "section",
            "br",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "tr",
            "title",
            "pre",
            "hr",
        ):
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")
        if tag in ("th", "td"):
            self.parts.append("   ")
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.anchor = (urljoin(self.base, href), len(self.parts))

    def handle_endtag(self, tag):
        if tag in ("style", "script", "template", "svg"):
            self.skip = max(0, self.skip - 1)
        if self.skip:
            return
        if tag == "a" and self.anchor:
            url, i = self.anchor
            text = "".join(self.parts[i:]).strip()
            if text and urlsplit(url).scheme in (
                ("http", "https", "file")
                if self.base.startswith("file:")
                else ("http", "https")
            ):
                self.links.append((text, url))
            self.anchor = None
        if tag in ("li", "p", "div", "section", "title", "tr", "h1", "h2", "h3", "pre"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))

    def result(self):
        return "\n".join(
            s.strip() for s in "".join(self.parts).splitlines() if s.strip()
        )[:400000]


def read_html(text, base):
    page = Reader(base)
    page.feed(text)
    return page.result(), page.links


def webpage(url):
    # Only fetch the requested document. No subresources, JS, cookies or credentials.
    start = time.monotonic()
    for _ in range(4):
        u = urlsplit(url)
        if (
            not u.hostname
            or u.scheme not in ("http", "https")
            or u.username
            or u.password
        ):
            break
        cls = (
            http.client.HTTPSConnection
            if u.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = cls(u.hostname, u.port, timeout=3)
        try:
            uri = quote(u.path or "/", safe="/%:;=@+,$-&~!()*'") + (
                ("?" + quote(u.query, safe="&=/%:?+;,$@'()*")) if u.query else ""
            )
            conn.request(
                "GET",
                uri,
                headers={
                    "User-Agent": "yanzi",
                    "Accept": "text/html,text/plain,application/json",
                },
            )
            reply = conn.getresponse()
            if reply.status in (301, 302, 303, 307, 308) and reply.getheader(
                "Location"
            ):
                if time.monotonic() - start > 5:
                    break
                url = urljoin(url, reply.getheader("Location"))
                continue
            if reply.status >= 400:
                return f"HTTP {reply.status}  ·  按 o 在浏览器打开", []
            typ = reply.headers.get_content_type()
            if typ not in (
                "text/html",
                "text/plain",
                "application/xhtml+xml",
                "application/json",
            ):
                return f"{typ}  ·  按 o 在浏览器打开", []
            body = reply.read(4 * 1024 * 1024)
            text = body.decode(
                reply.headers.get_content_charset() or "utf-8", "replace"
            )
            if "html" in typ:
                return read_html(text, url)
            return text[:400000], []
        finally:
            conn.close()
    raise ValueError("redirect limit")
