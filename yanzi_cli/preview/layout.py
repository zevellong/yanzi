"""Render a local HTML page for Side on request. Static print layout only."""

import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path

# The parent interprets these statuses without exposing Qt logs in a pane.
QT_ERROR, LAYOUT_TIMEOUT = 3, 4
try:
    from PySide6.QtCore import QMarginsF, QSize, QSizeF, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize
    from PySide6.QtPdf import QPdfDocument
except (ImportError, OSError):
    raise SystemExit(QT_ERROR) from None

src = Path(sys.argv[1]).resolve(strict=True)
skip = max(0, int(sys.argv[2]))
cache = Path(os.environ["YANZI_CACHE"])
meta = src.stat()
# Bounded sniffing only affects the static-view hint and older Qt's fallback.
with src.open("rb") as stream:
    sample = stream.read(1 << 20).lower()
interactive = any(
    token in sample
    for token in (
        b'class="reveal"',
        b"class='reveal'",
        b"reveal.js",
        b"reveal.initialize",
        b"plotly",
        b"echarts",
    )
)
# Quantize aspect ratios to bound the print cache during a divider drag.
aspect = (
    max(0.5, min(2.0, round(float(sys.argv[3]) * 4) / 4)) if len(sys.argv) > 3 else 1.5
)
key = hashlib.sha256(
    os.fsencode(src)
    + f"/css-margins/{meta.st_size}/{meta.st_mtime_ns}/{aspect}".encode()
).hexdigest()
pdf = cache / (key + ".pdf")
app = QGuiApplication(["yanzi-layout"])


def typeset():
    from PySide6.QtWebEngineCore import (
        QWebEnginePage,
        QWebEngineSettings,
        QWebEngineUrlRequestInfo,
        QWebEngineUrlRequestInterceptor,
    )

    kinds = QWebEngineUrlRequestInfo.ResourceType

    class LocalOnly(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, request):
            url = request.requestUrl()
            kind = request.resourceType()
            if kind == kinds.ResourceTypeMainFrame and url == QUrl.fromLocalFile(
                str(src)
            ):
                return
            if kind in {
                kinds.ResourceTypeImage,
                kinds.ResourceTypeStylesheet,
                kinds.ResourceTypeFontResource,
            }:
                if url.scheme() == "data":
                    return
                if url.isLocalFile() and not url.host():
                    try:
                        asset = Path(url.toLocalFile()).resolve(strict=True)
                        if asset.is_relative_to(src.parent) and asset.is_file():
                            return
                    except (ValueError, RuntimeError, OSError):
                        pass
            request.block(True)

    page = QWebEnginePage()
    guard = LocalOnly()
    page.setUrlRequestInterceptor(guard)
    attrs = QWebEngineSettings.WebAttribute
    for feature in (
        attrs.JavascriptEnabled,
        attrs.LocalContentCanAccessRemoteUrls,
        attrs.DnsPrefetchEnabled,
        attrs.PluginsEnabled,
        attrs.LocalStorageEnabled,
    ):
        page.settings().setAttribute(feature, False)
    # Fixed-size slides commonly set @page to the exact slide dimensions.
    # Adding our document margin pushes the footer onto a separate page.
    margin = 6
    if hasattr(attrs, "PreferCSSMarginsForPrinting"):
        page.settings().setAttribute(attrs.PreferCSSMarginsForPrinting, True)
    elif re.search(
        rb"@page[^{}]{0,100}\{[^{}]{0,1024}\bmargin\s*:\s*0(?:px|mm|pt)?\s*[;}]", sample
    ):
        margin = 0
    layout = QPageLayout(
        QPageSize(
            QSizeF(200 * min(1, aspect), 200 / max(1, aspect)),
            QPageSize.Unit.Millimeter,
            "Side",
        ),
        QPageLayout.Orientation.Portrait,
        QMarginsF(margin, margin, margin, margin),
        QPageLayout.Unit.Millimeter,
    )

    def ready(ok):
        if ok:
            page.printToPdf(save, layout)
        else:
            app.exit(1)

    def save(data):
        if not data:
            app.exit(1)
            return
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
            tmp.write(bytes(data))
        os.replace(tmp.name, pdf)
        app.quit()

    page.loadFinished.connect(ready)
    QTimer.singleShot(10000, lambda: app.exit(LAYOUT_TIMEOUT))
    page.load(QUrl.fromLocalFile(str(src)))
    status = app.exec()
    if status or not pdf.is_file():
        raise SystemExit(status or 1)


if not pdf.is_file():
    try:
        typeset()
    except ImportError:
        raise SystemExit(QT_ERROR) from None
doc = QPdfDocument(None)
if doc.load(str(pdf)) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
    raise SystemExit(1)
idx = min(skip, doc.pageCount() - 1)
picture = cache / f"{key}-{idx}.png"
if not picture.is_file():
    size = doc.pagePointSize(idx)
    width = min(1840, round(2160 * size.width() / size.height()))
    image = doc.render(idx, QSize(width, round(width * size.height() / size.width())))
    if os.getenv("YANZI_REMOTE") == "1" and image.hasAlphaChannel():
        from PySide6.QtGui import QImage, QPainter

        paper = QImage(image.size(), QImage.Format.Format_RGB32)
        paper.fill(0xFFFFFFFF)
        painter = QPainter(paper)
        painter.drawImage(0, 0, image)
        painter.end()
        image = paper
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
        if not image.save(tmp.name, "PNG"):
            raise SystemExit(1)
    os.replace(tmp.name, picture)
print(doc.pageCount())
print(picture)
if interactive:
    print("static")
