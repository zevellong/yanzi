"""Offline print CSS, preview failures, and keyboard hints."""

import importlib.util
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.cells import cell_len

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yanzi_cli.preview import feedback, render, side_view


@pytest.mark.skipif(
    not importlib.util.find_spec("PySide6") or os.getuid() == 0,
    reason="QtWebEngine and its sandbox required",
)
def test_css_page_keeps_slide_footer_on_same_page(tmp_path):
    src = tmp_path / "slides.html"
    src.write_text("""<!doctype html>
        <style>
        @page { size: 1600px 900px; margin: 0; }
        body { margin: 0 }
        section { height:900px; width:1600px; break-after:page }
        header { height:850px }
        footer { height:50px; background:black; print-color-adjust:exact }
        </style>
        <div class="reveal">
        <section><header>First</header><footer>Footer 1</footer></section>
        <section><header>Second</header><footer>Footer 2</footer></section>
        </div>""")
    from PIL import Image

    v = side_view.Viewer(src, tmp_path)
    v.width, v.height = 55, 36
    for page in range(2):
        v.page = page
        with Image.open(v.picture()) as image:
            assert v.total == 2 and v.interactive_html
            assert image.width / image.height == pytest.approx(16 / 9, abs=0.02)
            assert max(image.getpixel((image.width // 2, image.height - 14))[:3]) < 60


def test_qt_isolation_is_limited_to_child(monkeypatch):
    for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QTWEBENGINE_DISABLE_SANDBOX"):
        monkeypatch.setenv(name, "inherited")
        assert name not in render.qt_environment()
        assert os.environ[name] == "inherited"
    assert render.qt_environment()["QT_QPA_PLATFORM"] == "offscreen"


@pytest.mark.parametrize(
    "code,issue",
    [
        (1, "layout"),
        (3, "qt"),
        (4, "timeout"),
        (-signal.SIGXCPU, "timeout"),
        (-signal.SIGXFSZ, "output"),
    ],
)
def test_layout_failures_do_not_leak_child_output(tmp_path, monkeypatch, code, issue):
    def fail(*args, **kwargs):
        return SimpleNamespace(returncode=code, stdout=b"private path\n")

    monkeypatch.setattr(render.subprocess, "run", fail)
    with pytest.raises(feedback.PreviewError) as exc:
        render.html_page(tmp_path / "x.html", tmp_path, 0)
    assert feedback.reason(exc.value) == issue
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("remote", (False, True))
def test_text_fallback_keeps_timeout_and_action(tmp_path, monkeypatch, remote):
    src = tmp_path / "file.html"
    src.write_text("<p>STATIC_OK</p>")
    v = side_view.Viewer(src, tmp_path)
    v.tabs = SimpleNamespace(header=lambda width: None, bar=False)
    monkeypatch.setenv("YANZI_LANG", "zh")
    monkeypatch.delenv("YANZI_CLIENT_WEB", raising=False)
    monkeypatch.setattr(side_view, "DESKTOP", True)
    monkeypatch.setattr(side_view, "REMOTE", remote)
    monkeypatch.setattr(side_view.os, "get_terminal_size", lambda: (50, 22))
    monkeypatch.setattr(side_view, "emit", lambda data: None)

    def timeout():
        raise subprocess.TimeoutExpired("private path", 16)

    monkeypatch.setattr(v, "render_image", timeout)
    v.compose()
    assert v.text and "STATIC_OK" in v.body
    assert "渲染超时" in v.notice and "已切正文" in v.notice
    assert ("c 复制路径" if remote else "o 外部打开") in v.notice
    assert "private" not in v.notice


@pytest.mark.parametrize("lang", ("zh", "en"))
def test_shortcuts_fit_and_follow_bindings(monkeypatch, lang):
    monkeypatch.setenv("YANZI_LANG", lang)
    for code in feedback.LABELS:
        for desktop in (True, False):
            keys = {"preview": {"X": "file.open", "Z": "copy.path"}}
            msg = feedback.message(code, 28, desktop=desktop, text=True, keys=keys)
            assert cell_len(msg) <= 28
            assert ("X" if desktop else "Z") in msg


def test_image_limit_rejected_before_decoding(monkeypatch):
    from PIL import Image

    from yanzi_cli.preview.graphics import open_image

    closed = []
    image = SimpleNamespace(width=8000, height=6001, close=lambda: closed.append(True))
    monkeypatch.setattr(Image, "open", lambda path: image)
    with pytest.raises(feedback.PreviewError) as exc:
        open_image("oversized.png")
    assert feedback.reason(exc.value) == "pixels" and closed
