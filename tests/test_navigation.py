"""Answer jumps operate on the native transcript, including clipped screens."""

import pytest

from yanzi_cli.workspace import navigation as nav


@pytest.mark.parametrize("cursor", [2, None])
def test_clipped_answer_after_scroll(monkeypatch, cursor):
    tail = nav.View(["› B", "  c", "  d", "  e", "  f", "  g"], cursor, [])
    head = nav.View(["› B", "• working", "• final", "  b", "  c", "  d"], 1, [])
    assert jump(monkeypatch, -1, tail, head) == "• final"


@pytest.mark.parametrize("cursor", [6, 7])
def test_visible_answer_skips_progress(monkeypatch, cursor):
    frame = nav.View(
        [
            "› A",
            "• tools A",
            "• final A",
            "› B",
            "• tools B",
            "• working B",
            "• final B",
            "  more B",
        ],
        cursor,
        [],
    )
    assert jump(monkeypatch, -1, frame) == "• final A"
    assert jump(monkeypatch, 1, frame._replace(row=2)) == "• final B"


def jump(monkeypatch, direction, *frames):
    monkeypatch.setattr(nav, "fmt", lambda _: "offline")
    monkeypatch.setattr(nav, "view", lambda: frames[0])
    monkeypatch.setattr(nav, "pages", lambda *args, **kwargs: iter(frames))
    monkeypatch.setattr(nav, "align", lambda title, where, frame, row: frame.lines[row])
    monkeypatch.setattr(nav, "tm", lambda *args: pytest.fail(str(args)))
    return nav.navigate(direction, sections=False)


@pytest.mark.parametrize(
    "above, height, expected",
    [
        (["  previous", "› question"], 24, 1),
        (["  previous", "› question", "  continuation"], 24, 2),
        (["› older", "› question", "  continuation", ""], 20, 3),
        (["› question", "  continuation", ""], 24, 2),
        (["› pinned", "", ""], 24, 1),
        (["  previous", "› question", "", ""], 19, 1),
        (["  previous", "› question", "  continuation", ""], 19, 2),
        (["› long"] + ["  log"] * 12, 30, 2),
        (["  previous", "› question", "• progress", ""], 30, 2),
    ],
)
def test_answer_context_window(above, height, expected):
    assert nav.answer_context(above + ["• answer"], len(above), height) == expected


@pytest.mark.parametrize(
    "height, pinned, context", [(30, True, 2), (24, False, 3), (5, True, 2)]
)
@pytest.mark.parametrize("spacer", [[], [""]])
def test_answer_context(monkeypatch, height, pinned, context, spacer):
    lines = [f"  line {n}" for n in range(height)]
    if pinned:
        lines[0] = "› pinned"
    row = height - 2
    if not pinned:
        lines[row - 3] = "› question"
    lines[row] = "• final"
    before = nav.View(lines + spacer, 1, [])
    after = lines[row - context :] + ["  more"] * (row - context)
    if pinned:
        after[0] = lines[0]
    moves = []

    def move(title, distance):
        moves.append(distance)
        return True

    monkeypatch.setattr(nav, "move", move)
    monkeypatch.setattr(nav.time, "sleep", lambda _: None)
    monkeypatch.setattr(nav, "view", lambda: nav.View(after + spacer, height - 1, []))
    assert nav.align("offline", "answer", before, row)
    assert moves == [row - before.row + height - 1 - context, context - (height - 1)]
