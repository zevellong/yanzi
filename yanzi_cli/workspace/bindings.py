"""Compile only validated key names and built-in actions to private tmux tables."""

import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

LAB = Path(__file__).resolve().parent
from yanzi_cli.workspace import keymap as km

COPY = {
    "j": "cursor-down",
    "k": "cursor-up",
    "l": "cursor-right",
    "h": "cursor-left",
    "u": "halfpage-up",
    "d": "halfpage-down",
    "gg": "history-top",
    "G": "history-bottom",
    "0": "start-of-line",
    "$": "end-of-line",
    "w": "next-word",
    "b": "previous-word",
    "v": "begin-selection",
    "V": "select-line",
    "y": "copy-selection",
    "Y": "copy-line",
    "o": "other-end",
    "n": "search-again",
    "N": "search-reverse",
    "Escape": "clear-selection",
}


def quote(name):
    return "'" + name.replace("'", "'\\''") + "'"


def bind(table, key, cmd):
    key = {"Backspace": "BSpace", "Shift+Tab": "BTab"}.get(
        key, key.replace("Ctrl+", "C-").replace("Shift+", "S-")
    )
    return f"bind -T {table} {quote(key)} {{ {cmd} }}\n"


def cond(test, yes, no=""):
    return f"if-shell -F '{test}' {{ {yes} }}" + (f" {{ {no} }}" if no else "")


def invoke(action):
    if action == "link.hints":
        return """run-shell -b 'exec "$YANZI_PYTHON" -I "$YANZI/hints.py" --popup' """
    if action == "hints.toggle":
        return "set -g status"
    return f"""run-shell 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" {action}' """


def cancel_binding():
    # An idle Preview is the bottom of the cancellation stack. Never fall
    # through to the host's Escape, even when its screen isn't recognised.
    unzoom = cond(
        "#{==:#{@preview}#{@fullscreen}#{window_zoomed_flag},111}",
        invoke("view.fullscreen"),
    )
    return cond(
        "#{@viewer}", "send-keys Escape",
        cond("#{E:@finding}", invoke("cancel.finding"),
             cond("#{E:@selecting}", invoke("cancel.selecting"), unzoom)),
    )


def output(action, copy):
    if action in (None, "selection.anchor"):
        return ""
    # Normal o opens the answer; only selection.swap is a native pager o.
    if action == "file.open":
        return invoke(action)
    if action == "view.ask":
        return cond("#{selection_present}" if copy else "#{E:@selecting}",
                    invoke(action), "display-message -d 1600 '#{@ask_hint}'")
    key = km.CANONICAL.get(action)
    if action == "cancel":
        return "send-keys -X clear-selection" if copy else cancel_binding()
    if key in COPY or key == "/":
        if copy:
            return "send-keys -X " + COPY[key] if key in COPY else invoke("search.open")
        if action in ("copy.text", "copy.line"):
            return cond("#{E:@selecting}", invoke("remember") + " ; send-keys " + quote(key)
                        + " ; run-shell -d 0.02 ; " + cond("#{E:@selecting}", "send-keys Escape"),
                        cond("#{E:@transcript}", "send-keys " + quote(key) + " ; run-shell -d 0.06 ; " + cond("#{E:@selecting}", "send-keys Escape")))
        if action == "move.last":
            # Native G alone only reaches the end of the old snapshot.
            return cond("#{E:@transcript}", cond("#{E:@selecting}", "send-keys G",
                        invoke(action)))
        token = {"gg": "g", "d": "C-d", "u": "C-u"}.get(key, key)
        press = "set -wu @FOLLOW ; "
        if token in ("v", "V"):
            press += "setenv -gu YANZI_OUT_LAST ; setenv -gu YANZI_MOUSE_MARK ; "
        return cond(
            "#{E:@transcript}",
            press + "send-keys " + quote(token)
            + (" ; run-shell -d 0.075" if token in ("/", "v", "V") else ""),
        )
    return invoke(action)


def count_table(keys):
    for digit in "0123456789":
        yield bind("yanzi-count", digit, "setenv -ghF YANZI_REPEAT '#{?#{e|<|:#{YANZI_REPEAT},10},#{YANZI_REPEAT}"
                   + digit + ",99}' ; switch-client -T yanzi-count")
    for key, action in keys["preview"].items():
        if action in km.REPEATABLE and not key.isdigit() and key not in km.SEQUENCES:
            cmd = invoke("repeat." + action)
            yield bind("yanzi-count", key, cmd)
            for alias, target in km.reading_aliases(keys["preview"]):
                if target == key:
                    yield bind("yanzi-count", alias, cmd)
    yield bind("yanzi-count", "Any", "setenv -gu YANZI_REPEAT")


def host_action(action):
    return cond("#{==:#{@host},codex}", output(action, False), output(action, True))


def tables(keys, host, counts=False):
    km.validate(keys)
    preview = keys["preview"]
    leader = keys["leader"]["key"]
    for key, action in keys["global"].items():
        yield bind("root", key, invoke(action))
    for table in ("preview", "copy-mode-vi", "yanzi-leader", "yanzi-gg", "yanzi-y", "yanzi-z", "yanzi-count"):
        yield f"unbind -aq -T {table}\n"
        for key, action in keys["global"].items():
            yield bind(table, key, invoke(action))
    for key, action in keys["leader.bindings"].items():
        yield bind("yanzi-leader", key, host_action(action))
    yield bind("yanzi-leader", "Any", 'display-message -d 1 " "')
    yield from count_table(keys)
    prefixes = {"g": "yanzi-gg", "y": "yanzi-y", "z": "yanzi-z"}
    sequences = [seq for seq in preview if seq in km.SEQUENCES]
    for first, second in sequences:
        cmd = host_action(preview[first + second])
        yield bind(prefixes[first], second, cmd)
        if first == "z" and preview[first + second].startswith("align."):
            for char, target in km.READING_BRACKETS.items():
                if target == second:
                    yield bind(prefixes[first], char, cmd)
    for table in prefixes.values():
        yield bind(table, "Any", 'display-message -d 1 " "')
    aliases = dict(km.reading_aliases(preview))
    for table in ("preview", "copy-mode-vi"):
        copy = table == "copy-mode-vi"
        names = set(preview) | set(keys["visual"]) | {"Escape", "Any"}
        names.difference_update(sequences)
        if not copy:
            # Adjacent Esc bytes can arrive as Alt+Esc. Keep both out of
            # Find's catch-all binding, which forwards text to the host.
            for cancel in ("Escape", "M-Escape"):
                yield bind(table, cancel, cancel_binding())
            names.discard("Escape")
            names.add("Shift+Space")
        if not copy:
            names.update("123456789")
        starts = {seq[0] for seq in sequences}
        names.update(starts)
        if leader:
            names.add(leader)
        for key in sorted(names):
            action = preview.get(key)
            if key == "Escape":
                action = "cancel"
            cmd = output(action, copy)
            if key == leader:
                cmd = (
                    "switch-client -T yanzi-leader ; display-message -d 0 'Leader · Esc'"
                )
            if key in starts:
                cmd = "switch-client -T " + prefixes[key]
            visual = keys["visual"].get(key, action)
            if visual not in km.ALLOWED["visual"] and visual not in (
                "cancel",
                "mode.insert",
                "search.open",
                "help.actions",
            ):
                visual = None
            if copy:
                # This temporary view belongs to a mouse selection. Return to
                # the same native transcript immediately after copying.
                native = {
                    "cancel": "send-keys -X cancel",
                    "copy.text": "send-keys -X copy-selection-and-cancel",
                    "copy.line": "send-keys -X selection-mode line ; send-keys -X copy-selection-and-cancel",
                    "selection.start": "send-keys -X selection-mode char",
                    "selection.line": "send-keys -X selection-mode line",
                }.get(visual, output(visual, True)) or 'display-message -d 1 " "'
            if visual != action or key == leader:
                cmd = cond(
                    "#{selection_present}" if copy else "#{E:@selecting}",
                    output(visual, copy) or 'display-message -d 1 " "',
                    cmd,
                )
            if copy:
                cmd = cond("#{==:#{@host},codex}",native,cmd)
            if not copy:
                if key in "123456789" and key != leader:
                    test = "#{E:@transcript}" if counts else "#{E:@selecting}"
                    cmd = cond(test, f"setenv -gh YANZI_REPEAT {key} ; switch-client -T yanzi-count", cmd)
                # Side handles local transient states before applying its own maps.
                if key == "Shift+Space":
                    # tmux otherwise sends a plain space to a raw-mode viewer.
                    cmd = cond("#{@viewer}", r'send-keys -l "\033[32;2u"',
                               cond("#{E:@finding}", "send-keys", cmd) if cmd else "send-keys")
                else:
                    cmd = cond("#{||:#{@viewer},#{E:@finding}}", "send-keys", cmd)
            if cmd:
                yield bind(table, key, cmd)
                if not copy and key in "[]{}" and key != leader:
                    for char, target in aliases.items():
                        if target == key:
                            yield bind(table, char, cmd)


def generate(p, keys, host, agents, sidebar, old=(), *, lab=LAB):
    en = p["lang"] == "en"

    def label(action, short=""):
        key = next((k for k, a in keys["preview"].items() if a == action), "")
        if not key:
            return ""
        return key + " " + (short or km.ACTIONS[action][2 if en else 1])

    enter = " / ".join(k for k, a in keys["global"].items() if a != "mode.insert")
    back = " / ".join(k for k, a in keys["global"].items() if a != "mode.preview")
    labels = "   ".join(
        filter(
            None,
            [
                back + " Insert",
                *(
                    label(a)
                    for a in (
                        "view.fullscreen",
                        "link.hints",
                        "history.open",
                        "workspace.manage",
                        "focus.switch",
                        "browser.toggle",
                        "help.actions",
                        "workspace.quit",
                    )
                ),
            ],
        )
    )
    generic = labels.replace(label("history.open") + "   ", "") if label("history.open") else labels
    def short_keys(history):
        parts = (
            label("link.hints", "Links" if en else "链接"),
            label("history.open", "Turns" if en else "历史") if history else "",
            label("workspace.manage", "Windows" if en else "窗口"),
            label("help.actions"),
        )
        return "  ".join(filter(None, parts))

    copy_keys = " / ".join(k for k, a in keys["visual"].items() if a == "copy.text")
    ask = label("view.ask", "Ask" if en else "提问")
    visual_label = ask + f"   {copy_keys} " + ("Copy   Esc Clear" if en else "复制   Esc 清除")
    from yanzi_cli.workspace.themes import theme
    palette = theme(p)
    result = (
        (lab / "keys.conf")
        .read_text()
        .replace("@BG@", str(palette.bg))
        .replace("@FG@", str(palette.fg))
    )
    result += (
        f"set -g @output_compact {quote(short_keys(True))}\n"
        f"set -g @generic_compact {quote(short_keys(False))}\n"
        f"set -g @generic_keys {quote(generic)}\n"
        f"set -g @preview_keys {quote(labels)}\nset -g @insert_keys '{enter} Preview'\n"
    )
    result += f"set -g @visual_keys {quote(visual_label)}\n"
    ask_hint = "Select output first · v / V" if en else "请先选中输出 · v / V"
    result += f"set -g @ask_hint {quote(ask_hint)}\n"
    inactive = "Side · Click to focus" if en else "Side · 点击聚焦"
    result += f"set -g @inactive_side {quote(inactive)}\n"
    result += f"set-environment -g YANZI_LANG {p['lang']}\n"
    result += "".join(f"unbind -qn {k}\n" for k in old if k in km.FUNCTION_KEYS)
    return result + "".join(tables(keys, host, p.get("count_prefix"))) + mouse_tables(lab)


def mouse_tables(lab=LAB):
    press, release = (
        (lab / "tmux.conf").read_text().split("# BEGIN click")[1].split("# END click")
    )
    mouse = ""
    for mod in ("", "C-"):
        for n, event in enumerate(("MouseDown", "SecondClick", "TripleClick"), 1):
            mouse += press.replace("@PRESS@", mod + event + "1Pane").replace("@COUNT@", str(n))
        mouse += release.replace("@RELEASE@", mod + "MouseUp1Pane")
    for event in (
        "MouseDown3",
        "SecondClick3",
        "TripleClick3",
        "MouseUp3",
        "MouseDrag3",
        "MouseDragEnd3",
    ):
        mouse += f"bind -n {event}Pane if-shell -t = -F '#{{mouse_any_flag}}' {{ send-keys -M -t = }}\n"
    # Insert and Visual defer the press to distinguish links from drags.
    # Replay it on the first motion. Switching to tmux copy-mode mid-drag
    # interrupts mouse tracking in Tabby, losing subsequent motion and up.
    mouse += r"""bind -n MouseDrag1Pane {
    if-shell -F '#{YANZI_NATIVE_PRESS}' { set -wu @FOLLOW }
    setenv -gu YANZI_NATIVE_PRESS
    if-shell -F '#{?YANZI_OUT_PRESS,1,0}' {
        if-shell -t .0 -F '#{||:#{YANZI_OUT_INSERT},#{E:@selecting}}' {
            select-pane -Z -t .0
            run-shell -C 'send-keys -t .0 -l "\033[<#{YANZI_OUT_PRESS}M"'
        } {
            if-shell -t .0 -F '#{||:#{E:@transcript},#{pane_in_mode}}' {
                select-pane -Z -t .0
                copy-mode -HM -t .0
            }
        }
        setenv -gu YANZI_OUT_PRESS
        setenv -gu YANZI_OUT_INSERT
        setenv -gu YANZI_OUT_LAST
    }
    if-shell -t = -F '#{&&:#{mouse_any_flag},#{!:#{pane_in_mode}}}' { send-keys -M -t = }
}
bind -n MouseDragEnd1Pane if-shell -t = -F '#{&&:#{mouse_any_flag},#{!:#{pane_in_mode}}}' { send-keys -M -t = }
bind -n WheelUpPane {
    if-shell -t = -F '#{==:#{pane_id},#{@main_pane}}' { set -wu @FOLLOW }
    if-shell -t = -F '#{&&:#{@reading},#{pane_in_mode}}' {
        send-keys -X -t = cancel
        send-keys -M -t =
    } {
        if-shell -t = -F '#{||:#{alternate_on},#{pane_in_mode},#{mouse_any_flag}}' { send-keys -M -t = } { copy-mode -e -t = }
    }
}
bind -n WheelDownPane if-shell -t = -F '#{&&:#{@reading},#{pane_in_mode}}' {
    send-keys -X -t = cancel
    send-keys -M -t =
} {
    send-keys -M -t =
}
bind -n MouseDown1Status run-shell 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" mode.toggle'
bind -n MouseDrag1Border resize-pane -M
"""
    # A running tmux server can predate the launcher's interpreter variable.
    # Supply it when reloading bindings, preserving any existing virtualenv.
    interpreter = (
        "%if #{!:#{YANZI_PYTHON}}\n"
        f"set-environment -g YANZI_PYTHON {quote(sys.executable)}\n"
        "%endif\n"
    )
    result = interpreter + mouse + "".join(
        mouse.replace("bind -n ", f"bind -T {table} ")
        for table in ("preview", "copy-mode-vi")
    )
    return result + r"""
bind -T copy-mode-vi MouseDragEnd1Pane {
    if-shell -t = -F '#{@reading}' {
        # Recompute the linear range at button-up. A terminal can skip the
        # last motion sample, especially when the client is connected by SSH.
        send-keys -X -t = rectangle-off
        if-shell -t = -F '#{==:#{selection_present},0}' {
            send-keys -X -t = cancel
            if-shell -F '#{@reading}' {
                run-shell 'exec "$YANZI_PYTHON" -I "$YANZI/control.py" input-hit #{mouse_y} #{mouse_x}'
            }
        } {
            send-keys -X -t = copy-selection-no-clear
        }
    }
}
"""
