"""In-memory line editor for history. Only the native composer can submit."""

from rich.cells import cell_len


class Draft:
    def __init__(self, text=""):
        self.text = text
        self.pos = len(text)
        self.start = 0
        self.active = True

    def insert(self, value):
        value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        value = "".join(c for c in value if c.isprintable() or c == "\n")
        self.text = self.text[: self.pos] + value + self.text[self.pos :]
        self.pos += len(value)

    def handle(self, raw):
        if raw in (b"\x01", b"\x1b[H", b"\x1b[1~"):
            self.pos = 0
        elif raw in (b"\x05", b"\x1b[F", b"\x1b[4~"):
            self.pos = len(self.text)
        elif raw in (b"\x1b[D", b"\x1bOD", b"\x02"):
            self.pos = max(0, self.pos - 1)
        elif raw in (b"\x1b[C", b"\x1bOC", b"\x06"):
            self.pos = min(len(self.text), self.pos + 1)
        elif raw in (b"\x7f", b"\x08") and self.pos:
            self.text = self.text[: self.pos - 1] + self.text[self.pos :]
            self.pos -= 1
        elif raw in (b"\x1b[3~", b"\x04"):
            self.text = self.text[: self.pos] + self.text[self.pos + 1 :]
        elif raw == b"\x15":
            self.text, self.pos = self.text[self.pos :], 0
        elif raw == b"\x0b":
            self.text = self.text[: self.pos]
        elif raw == b"\n":
            self.insert("\n")
        elif (char := raw.decode(errors="ignore")).isprintable():
            self.insert(char)

    def line(self, width):
        # Keep the cursor visible, without cutting a wide character in half.
        room = max(1, width - 4)
        self.start = min(self.start, self.pos)
        if self.pos - self.start > room:
            self.start = self.pos - room
        value = self.text.replace("\n", "↵")
        col = cell_len(value[self.start : self.pos])
        while col >= room:
            col -= cell_len(value[self.start])
            self.start += 1
        return ("‹ " if self.start else "› ") + value[
            self.start : self.start + room
        ], col + 3

    def click(self, x):
        col = 3
        self.pos = self.start
        while self.pos < len(self.text) and col < x:
            col += cell_len(self.text[self.pos].replace("\n", "↵"))
            self.pos += 1
