"""Source and table layouts use the same coordinates as links and selections."""

import sys
from pathlib import Path

import pytest
from rich.cells import cell_len

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.preview.side_view import Viewer, plain
from yanzi_cli.preview.targets import FileTarget
from yanzi_cli.workspace.visual import Selection


def test_gutter_excluded_from_copy_and_hint_offsets(tmp_path):
    path = tmp_path / "demo.py"
    path.write_text("def read():\n    return 42\n# demo.py:1\n")
    view = Viewer(path, tmp_path)
    view.width, view.height = 44, 10
    view.goto_line(2)
    view.lines()
    view._apply_pending_line()
    assert "\033[" in view.rows[0]
    assert view.line_labels == {0: 1, 1: 2, 2: 3}
    assert Selection(view.rows, 0, True).text() == "def read():"
    y, x, target, title = next(view.visible_links())
    assert (y, x, target, title) == (
        5,
        3 + view.gutter,
        FileTarget(path, 1),
        "demo.py:1",
    )
    assert view.focus_line == 2


@pytest.mark.parametrize(
    "ext", ["py", "ts", "js", "go", "rs", "sh", "toml", "yaml", "sql", "json"]
)
def test_source_display_never_changes_content(tmp_path, ext):
    path = tmp_path / ("module." + ext)
    path.write_text('name = "蓝色"\n')
    view = Viewer(path, tmp_path)
    view.width, view.height = 44, 10
    view.lines()
    assert plain(view.rows[0]) == 'name = "蓝色"'


def test_numeric_cells_and_raw_toggle(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text(
        'region,first,second,rate,comment\n"North, China",4280.5,3120.2,4.2,Peak winter wind\n'
    )
    view = Viewer(path, tmp_path)
    view.width, view.height = 33, 12
    view.lines()
    assert view.table_mode and view.table_size
    assert len(view.rows) == 3
    assert all(n in plain(view.rows[-1]) for n in ("4280.5", "3120.2", "4.2"))
    assert all(cell_len(plain(row)) <= view.width - 3 for row in view.rows)
    view.toggle_table()
    view.lines()
    assert not view.table_mode and "region,first" in plain(view.rows[0])
    view.toggle_table()
    view.lines()
    assert view.table_mode
    view.goto_line(2)
    assert not view.table_mode and view.focus_line == 2


def test_cropped_tsv_cell_keeps_its_original_link(tmp_path):
    code = tmp_path / "demo.py"
    code.write_text("pass\n")
    path = tmp_path / "results.tsv"
    path.write_text(f"id\tfile\tn\nA\t{code}:1\t3.5\n")
    view = Viewer(path, tmp_path)
    view.width, view.height = 40, 10
    view.lines()
    assert "…" in plain(view.rows[-1])
    assert next(view.visible_links())[2] == FileTarget(code, 1)


def test_default_gutter_follows_width_and_source(tmp_path):
    path = tmp_path / "demo.json"
    path.write_text('{"name": 1}\n')
    view = Viewer(path, tmp_path)
    for width in (36, 35, 44):
        view.width, view.height = width, 10
        view.lines()
        assert bool(view.gutter) == (width >= 36)
        if view.gutter:
            assert view.line_labels == {0: 1}
            assert plain(view.rows[0]) == '{"name": 1}'


def test_narrow_table_toolbar_has_no_phantom_buttons():
    from types import SimpleNamespace as NS

    from yanzi_cli.workspace.visual import toolbar

    view = NS(
        visual=None,
        query=None,
        monitor=None,
        notice="",
        paged=False,
        text=True,
        table_size="4 × 3/6",
        browsing=False,
        tabs=NS(channel=NS(fullscreen=lambda: False)),
    )
    for width in (15, 18, 23, 26, 30, 50):
        view.width = width
        actual = toolbar(view, "1–5/5  ·  4 × 3/6   ")
        assert cell_len(actual) <= width - 2
        assert "3/6" in actual
        assert len(view.controls) == actual.count("[")
