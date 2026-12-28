"""Shared 256-colour accents. Leave document colours and terminal backgrounds alone."""

from typing import NamedTuple


class Theme(NamedTuple):
    zh: str
    en: str
    fg: int
    bg: int
    accent: int
    muted: int

    @property
    def active(self):
        return f"1;38;5;{self.fg};48;5;{self.bg}"

    @property
    def selected(self):
        return f"\033[{self.active}m"

    @property
    def label(self):
        return f"\033[38;5;{self.accent}m"

    @property
    def dim(self):
        return f"\033[38;5;{self.muted}m"


THEMES = {
    "mist": Theme("雾蓝", "Mist", 234, 153, 153, 110),
    "sage": Theme("鼠尾草绿", "Sage", 234, 151, 151, 108),
    "apricot": Theme("暖杏", "Apricot", 234, 223, 222, 180),
    "classic": Theme("经典深蓝", "Classic blue", 231, 24, 116, 109),
}
DEFAULT = "mist"


def theme(prefs):
    return THEMES.get(prefs.get("theme"), THEMES[DEFAULT])
