"""Prepare a quoted reference locally. No model calls or submission keys."""

import os
import re
import subprocess
import time
from contextlib import suppress

from yanzi_cli.preview.render import safe
from yanzi_cli.workspace import control, visual


def lines(v, first, last):
    if v.ext == ".pdf" or v.table_mode:
        return []
    return [
        n
        for n, (a, b) in v.source_rows.items()
        if a <= last and b > first and (not v.source_count or n <= v.source_count)
    ]


def prompt(v, en):
    if v.browsing:
        target = v.subject
        return (
            safe(("Please explain " if en else "请解释 ") + str(target))
            if target
            else ""
        )
    if v.monitor or v.web:
        return ""
    ref = ("✦ " + v.note) if v.note else str(v.src)
    excerpt = ""
    if v.visual:
        first, last = sorted((v.visual.row, v.visual.anchor[0]))
        source = lines(v, first, last)
        if source:
            ref += f":{source[0]}" + (f"–{source[-1]}" if len(source) > 1 else "")
        excerpt = v.visual.text().strip()
    elif v.text:
        if v.note:
            return ""
        source = lines(v, v.top, v.top + v.height - 1)
        if source:
            ref += f":{source[0]}–{source[-1]}"
    elif v.paged:
        ref += f" · page {v.page + 1}" if en else f" · 第 {v.page + 1} 页"
    elif v.region:
        ref += (
            " · image region (left, top, right, bottom) "
            if en
            else " · 图片区域（左、上、右、下）"
        ) + ", ".join(f"{n:.1%}" for n in v.region)
    return quoted(ref, excerpt, en, table=v.ext in (".csv", ".tsv"), region=v.region)


def quoted(ref, excerpt, en, *, table=False, region=False):
    excerpt = excerpt.strip()
    if len(excerpt) > 2048:
        excerpt = excerpt[:2048] + "…"
    if table:
        task = "Check these data for anomalies" if en else "请分析这些数据是否有异常"
    elif region:
        task = "Explain the marked area" if en else "请解释框选区域"
    elif excerpt and any(
        s in excerpt.lower() for s in ("error", "traceback", "exception", "报错")
    ):
        task = (
            "Diagnose this error and suggest a fix"
            if en
            else "请定位这段报错的原因并给出修复建议"
        )
    else:
        task = "Please explain" if en else "请解释"
    body = f"{task} {ref}"
    if excerpt:
        body += "\n" + "\n".join("> " + line for line in excerpt.splitlines())
    return safe(body).strip()


def feedback(v, message):
    if v is not None:
        v.notice = message
        v.dirty = True
    with suppress(OSError, subprocess.SubprocessError):
        control.toast(message)


def prepare(v, text, title):
    from yanzi_cli.workspace import history

    if control.fmt("#{window_active}#{@preview}#{@host}") != "11codex":
        return "copy"
    if not title or control.fmt("#{E:@native_side}") == "1":
        return "unavailable"
    if v is None:
        return history.edit_prompt(text, title)
    control.focus("focus.output")
    try:
        return history.edit_prompt(text, title)
    finally:
        if control.fmt("#{window_active}#{@preview}") == "11":
            v.tabs.channel.activate()


def deliver(v, text, title, en):
    """Share draft checks and manual paste fallback between Output and Side."""
    try:
        result = prepare(v, text, title)
    except (OSError, ValueError, subprocess.SubprocessError):
        result = "unavailable"

    if result == "filled":
        message = (
            "✓ Review · Enter to send" if en else "✓ 已填入提问 · 确认后按 Enter 发送"
        )
    else:
        copied = visual.copy(text)
        if copied == "复制失败":
            feedback(v, "Copy failed · retry" if en else "复制失败 · 请重试")
            return False
        prefix = {
            "draft": "Draft" if en else "已有草稿",
            "unavailable": "Check input" if en else "检查输入框",
        }.get(result, "")
        keys = v.tabs.channel.keys if v is not None else control.km.current()
        key = visual.binding(keys, "mode.insert")
        guide = "Paste" if en else "粘贴"
        if key and control.fmt("#{@preview}") == "1":
            guide = f"{key} → paste" if en else f"{key} 后粘贴"
        message = " · ".join(
            filter(None, (prefix, "Copied" if en else "已复制", guide))
        )
    feedback(v, message)
    return True


def ask(v):
    """Only consume the mark once the question has a destination."""
    en = os.getenv("YANZI_LANG") == "en"
    text = prompt(v, en)
    if not text:
        feedback(v, "Select text in Side first" if en else "请先在 Side 中选中文字")
        return
    if not deliver(v, text, control.fmt("#{pane_title}"), en):
        return
    if v.visual:
        visual.save_mark(v)
        v.reading_point = v.visual.row, v.visual.col
        v.visual = None
        v.focus_rows = ()
    if not v.browsing:
        v.recent_selection = None
        v.marking = False
        v.region = v.anchor = None


def buffer_names():
    return set(control.tm("list-buffers", "-F", "#{buffer_name}").splitlines())


def output_selection(title):
    """Request one fresh copy from the selected pane. Never use the clipboard head."""
    from yanzi_cli.workspace import navigation

    main = control.MAIN
    active = "#{window_active}#{pane_active}#{@preview}"
    native = control.fmt("#{pane_in_mode}") == "0"
    if native:
        check = active + "#{pane_in_mode}#{E:@transcript}#{E:@selecting}#{@host}"
        expected = "111011codex"
        key = "y"
    else:
        check = active + "#{pane_in_mode}#{selection_present}#{pane_mode}"
        expected = "11111copy-mode"
        key = "-X copy-selection-no-clear"
    if control.fmt(check) != expected:
        return ""
    # Native Codex may wrap the selection beyond the viewport. Only use the
    # painted fragment as a cross-check, never as the text of the question.
    sample = navigation.remember_selection() if native else None
    if native and not sample:
        return ""
    before = buffer_names()
    guard = "#{==:" + check + "," + expected + "}"
    if (
        control.tm(
            "if-shell",
            "-t",
            main,
            "-F",
            guard,
            f"send-keys -t {main} {key} ; display -p ok",
        )
        != "ok"
    ):
        return ""
    deadline = time.monotonic() + 0.55
    while True:
        fresh = buffer_names() - before
        if fresh or time.monotonic() >= deadline:
            break
        time.sleep(0.015)
    if len(fresh) != 1:
        return ""
    name = fresh.pop()
    if not re.fullmatch(r"buffer[0-9]+", name):
        return ""
    text = control.tm("save-buffer", "-b", name, "-")
    if (
        not text.strip()
        or control.fmt(active + "|#{pane_title}") != "111|" + title
        or (sample and sample not in text)
    ):
        return ""
    # Keep the selection available for gv. Clear only a still-active mark.
    if native:
        control.tm("if-shell", "-t", main, "-F", guard, f"send-keys -t {main} Escape")
        control.await_flag("#{!:#{E:@selecting}}")
    else:
        end = "cancel" if control.fmt("#{@host}") == "codex" else "clear-selection"
        control.tm("if-shell", "-t", main, "-F", guard, f"send-keys -t {main} -X {end}")
    return text


def ask_output():
    en = os.getenv("YANZI_LANG") == "en"
    title = control.fmt("#{pane_title}")
    try:
        text = output_selection(title)
    except (OSError, ValueError, subprocess.SubprocessError):
        text = ""
    if not text:
        feedback(
            None,
            "Retry selection · v / V" if en else "未取得选文 · 请用 v / V 重新选择",
        )
        return
    deliver(None, quoted("this output" if en else "这段输出", text, en), title, en)


def drag(v, button, x, y, up):
    """Convert terminal cells to fractions of the oriented original, even when zoomed."""
    if not v.surface or button not in (0, 32):
        return
    width, height, (left, top, w, h) = v.surface
    if not up and button == 0:
        v.anchor = (x, y) if 0 <= x < width and 0 <= y < height else None
        return
    if v.anchor is None:
        return
    a, b = v.anchor
    x, y = max(0, x), max(0, y)
    v.region = (
        left + w * min(a, x) / width,
        top + h * min(b, y) / height,
        left + w * min(1, (max(a, x) + 1) / width),
        top + h * min(1, (max(b, y) + 1) / height),
    )
    if up:
        v.anchor = None
        v.marking = False
        tabs = getattr(v, "tabs", None)
        key = visual.binding(tabs.channel.keys, "view.ask") if tabs else "e"
        v.notice = (
            f"Region · {key} Ask · Esc Clear"
            if os.getenv("YANZI_LANG") == "en"
            else f"已框选 · {key} 提问 · Esc 取消"
        )
    else:
        # Coalesce raster work during rapid motion, especially over SSH.
        v.motion.change(v.quality.prefs)
    v.dirty = True
