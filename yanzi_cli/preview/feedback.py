"""Short, safe diagnostics shared by Side and the directory preview worker."""

import signal
import subprocess

from rich.cells import cell_len

from yanzi_cli.workspace.i18n import tr


class PreviewError(ValueError):
    """Only fixed reason codes cross the renderer boundary."""


def reason(exc):
    if isinstance(exc, PreviewError):
        return exc.args[0]
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "timeout"
    if isinstance(exc, subprocess.CalledProcessError):
        if exc.returncode == -signal.SIGXCPU:
            return "timeout"
        if exc.returncode == -signal.SIGXFSZ:
            return "output"
    if isinstance(exc, FileNotFoundError) and exc.filename in (
        "pdfinfo",
        "pdftoppm",
        "pdftotext",
    ):
        return "poppler"
    if isinstance(exc, PermissionError):
        return "access"
    return "failed"


LABELS = {
    "size": ("文件过大", "超限"),
    "pixels": ("图片超过 4800 万像素", "像素超限"),
    "timeout": ("渲染超时", "超时"),
    "output": ("渲染结果过大", "结果超限"),
    "qt": ("PySide6/Qt 组件异常", "Qt 异常"),
    "poppler": ("缺少 Poppler", "缺 Poppler"),
    "layout": ("HTML 排版失败", "排版失败"),
    "access": ("没有读取权限", "无法读取"),
    "changed": ("文件已变更", "文件已变更"),
    "static": ("静态预览（无 JS 交互）", "静态"),
    "failed": ("无法渲染", "失败"),
}


def message(code, width, *, desktop, keys=None, text=False, size=0):
    """Keep the action visible even on narrow splits. Never print stderr."""
    label, short = map(tr, LABELS.get(code, LABELS["failed"]))
    if code == "size":
        label += f" {size / (1 << 20):.1f} MiB"
    action, key = ("file.open", "o") if desktop else ("copy.path", "c")
    if keys is not None:
        key = next((k for k, a in keys["preview"].items() if a == action), "")
    verb = tr("复制路径")
    if desktop:
        verb = tr("浏览器打开" if code == "static" else "外部打开")
    hint = f"{key} {verb}" if key else ""
    compact = f"{key} " + tr("打开" if desktop else "路径") if key else ""
    mode = tr("已切正文") if text else ""
    for title, detail, suffix in (
        (label, mode, hint),
        (label, "", hint),
        (label, "", compact),
        (short, mode, compact),
        (short, "", compact),
        (short, "", key),
    ):
        msg = " · ".join(filter(None, (title, detail, suffix)))
        if cell_len(msg) <= width:
            return msg
    return short
