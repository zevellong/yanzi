"""Exercise the help popup without an interactive terminal."""

import re
from copy import deepcopy

import pytest
from rich.cells import cell_len

from yanzi_cli.workspace import control, keymap, settings, shortcuts, themes


def popup(monkeypatch, *, side=False, lang="zh", host="codex", keys=None, counts=False):
    monkeypatch.setattr(keymap, "current", lambda: keys or keymap.DEFAULTS)
    monkeypatch.setattr(settings, "load", lambda: {"count_prefix": counts})
    codex = int(host == "codex")
    monkeypatch.setattr(
        control, "fmt", lambda _: f"{host}|{codex}|{codex}|{int(not side)}"
    )
    return shortcuts.Help(**control.help_rows(), lang=lang, theme=themes.theme({}))


def screen(menu, *events, width=78, height=20):
    for raw in events:
        menu.handle(raw)
    text = re.sub(r"\x1b\[[;0-9]*[mH]", "", menu.render(width, height))
    assert len(text.splitlines()) == height
    assert all(cell_len(line) == width - 1 for line in text.splitlines())
    return text


@pytest.mark.parametrize("side", [False, True])
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_pages_and_scroll(monkeypatch, side, lang):
    menu = popup(monkeypatch, side=side, lang=lang)
    quick = screen(menu)
    assert "settings.open" not in quick and "F6" in quick
    assert ("管理 Agent 窗口" if lang == "zh" else "Manage agent windows") in quick
    assert menu.handle(b"\r") == "settings.open"
    assert ("copy.path" if side else "history.open") in {e.action for e in menu.items}
    full = screen(menu, b"\t")
    assert len(menu.items) > 70 and "Ctrl+u" in full
    screen(menu, b" ")
    assert menu.top >= menu.size - 2
    assert screen(menu, b"\x1b[32;2u") == full
    screen(menu, b"\x1b[6~")
    assert screen(menu, b"\x1b[5~") == full
    screen(menu, b"G")
    assert menu.pos == len(menu.items) - 1
    assert screen(menu, b"g") == full
    assert screen(menu, b"\x1b[D") == quick
    assert menu.handle(b"?") == ""


def test_search_and_context(monkeypatch):
    keys = deepcopy(keymap.DEFAULTS)
    keys["preview"].update({"f": "view.fullscreen", "F": "link.hints"})
    keys["leader"]["key"] = ";"
    keys["leader.bindings"]["c"] = "settings.open"
    menu = popup(monkeypatch, keys=keys, counts=True)
    assert ";c" in screen(menu)
    screen(menu, b"2", b"G")
    assert all(e.keys != "1" for e in menu.items)
    saved = menu.top, menu.pos
    screen(menu, b"/", b"F")
    assert menu.handle(b"\r") == "link.hints"
    screen(menu, b"\x1b")
    assert (menu.top, menu.pos) == saved
    screen(menu, b"/", b"settings.open")
    assert menu.handle(b"\r") == "settings.open"
    screen(menu, b"\x1b", b"/", "复制路径".encode())
    assert menu.handle(b"\r") is None
    assert "无匹配结果" in screen(menu, b"zzzzzz")
    assert menu.handle(b"\r") is None
    screen(menu, b"\x1b")
    assert menu.handle(b"\x1b") == ""


@pytest.mark.parametrize("width", [14, 23, 34, 47, 80])
def test_mouse_and_narrow_layout(monkeypatch, width):
    menu = popup(monkeypatch, host="claude", lang="en")
    screen(menu, width=width, height=9)
    assert "history.open" not in {e.action for e in menu.items}
    x = menu.tabs[1].start
    screen(menu, f"\x1b[<0;{x};1M".encode(), width=width, height=9)
    assert menu.page == 1
    screen(menu, b"\x1b[<65;4;3M", width=width, height=9)
    assert menu.top > 0
    screen(menu, b"\x1b[<64;4;3M", width=width, height=9)
    assert menu.top == 0
    screen(menu, b"1", width=width, height=9)
    assert menu.handle(b"\x1b[<0;4;2M") is None  # section heading
    assert menu.handle(b"\x1b[<0;4;3M") == "settings.open"


@pytest.mark.parametrize("side", [False, True])
def test_quick_columns(monkeypatch, side):
    menu = popup(monkeypatch, side=side)
    quick = screen(menu)
    assert 20 <= len(menu.items) <= 24 and menu.split
    assert quick.count("—") == 2 and quick.count("↵") == 1
    keys = {e.display_keys(True) for e in menu.items}
    assert set("HL^xqp+-McoO" if side else "[]{}#afAvV") <= keys
    assert len(menu.hits) == len(set(menu.positions))
    assert sum(map(len, menu.hits.values())) == len(menu.items)
    # Every mouse target agrees with Enter, including the right column.
    for y, hits in menu.hits.items():
        for cols, i in hits:
            assert (
                menu.handle(f"\x1b[<0;{cols.start};{y}M".encode())
                == menu.items[i].action
            )
            assert menu.handle(b"\r") == menu.items[i].action
    assert menu.handle(b"\x1b[<0;39;3M") is None
    assert menu.handle(b"\x1b[<0;39;2M") is None
    screen(menu, b"g", b"\x1b[<65;70;3M")
    assert menu.pos == menu.split + 3
    screen(menu, b"\x1b[<64;6;3M")
    assert menu.pos == 0
    screen(menu, b"g", b"l")
    assert menu.pos == menu.split and menu.page == 0
    screen(menu, b"j", b"\x1b[D")
    assert menu.pos == 1 and menu.page == 0
    screen(menu, b"\x1b[C", b"h")
    assert menu.pos == 1
    screen(menu, b"2")
    assert not menu.split and menu.page == 1
    screen(menu, b"1")
    assert menu.split and menu.page == 0
    screen(menu, b"l", b"/")
    assert not menu.split
    screen(menu, b"\x1b")
    assert menu.pos == menu.split


def test_resize_keeps_action_and_single_column_arrows(monkeypatch):
    menu = popup(monkeypatch)
    screen(menu)
    screen(menu, b"l", b"j")
    action = menu.items[menu.pos].action
    screen(menu, width=46, height=10)
    assert not menu.split and menu.top > 0
    assert menu.handle(b"\r") == action
    screen(menu)
    assert menu.split and menu.top == 0 and menu.handle(b"\r") == action
    screen(menu, width=46)
    screen(menu, b"\x1b[C", width=46)
    assert menu.page == 1
    screen(menu, b"\x1b[D", width=46)
    assert menu.page == 0


@pytest.mark.parametrize(
    "ext, text, allowed",
    [
        (".pdf", False, set("p+-McoO")),
        (".png", False, set("+-coO")),
        (".md", True, set("vVcoO")),
        (".csv", True, set("pvVcoO")),
    ],
)
def test_live_side_options(monkeypatch, ext, text, allowed):
    from types import SimpleNamespace

    popup(monkeypatch, side=True)
    view = SimpleNamespace(
        text=text, ext=ext, paged=ext == ".pdf", monitor=None, note=None
    )
    tabs = SimpleNamespace(browser=SimpleNamespace(active=False), current=view)
    menu = shortcuts.Help(**control.help_rows(tabs), lang="zh", theme=themes.theme({}))
    screen(menu)
    keys = {e.display_keys(True) for e in menu.items}
    assert keys & set("p+-McoOvV") == allowed
    assert all(e.enabled for e in menu.items)
