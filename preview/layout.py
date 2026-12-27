"""Render a local HTML page for Side on request. Static print layout only."""

import hashlib
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QMarginsF, QSize, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize
from PySide6.QtPdf import QPdfDocument

src = Path(sys.argv[1]).resolve(strict=True)
skip = max(0, int(sys.argv[2]))
cache = Path(os.environ["YANZI_CACHE"])
meta = src.stat()
key = hashlib.sha256(
    os.fsencode(src) + f"/{meta.st_size}/{meta.st_mtime_ns}".encode()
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
    layout = QPageLayout(
        QPageSize(QPageSize.PageSizeId.A4),
        QPageLayout.Orientation.Landscape,
        QMarginsF(6, 6, 6, 6),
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
    QTimer.singleShot(10000, lambda: app.exit(1))
    page.load(QUrl.fromLocalFile(str(src)))
    status = app.exec()
    if status or not pdf.is_file():
        raise SystemExit(1)


if not pdf.is_file():
    typeset()
doc = QPdfDocument(None)
if doc.load(str(pdf)) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
    raise SystemExit(1)
idx = min(skip, doc.pageCount() - 1)
picture = cache / f"{key}-{idx}.png"
if not picture.is_file():
    size = doc.pagePointSize(idx)
    width = 1840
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
