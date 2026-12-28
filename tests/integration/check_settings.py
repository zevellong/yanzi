"""V2 settings, key recording and live window checks, using only private fixtures."""

import json
import os
import re
import runpy
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path
from unittest.mock import patch

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
F6 = b"\x1b[17~"
SWAP = b"/view.fullscreen\r\rf\rx"
LEADER = (
    b"/leader.key\r\r;\r"
    b"/leader.bindings settings.open\r\rc\r"
    b"/leader.bindings hints.toggle\r\rb\r"
)


def fixture(root):
    env, sid = parts["fixture"](root)
    env.update(TMUX_TMPDIR=str(root), TMPDIR=str(root))
    return env, ["--no-daemon", "resume", sid]


def test_editor():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, _ = fixture(root)
        folder = root / "home/.config/yanzi"
        legacy = folder / "settings.json"
        config = folder / "settings.toml"
        keymap = folder / "keymap.toml"

        def edit(data, command="keys", width=80):
            return subprocess.run(
                [LAB / "yanzi", command],
                input=data,
                cwd=root,
                env=dict(env, COLUMNS=str(width)),
                capture_output=True,
                check=True,
                timeout=8,
            )

        with patch.dict(os.environ, env, clear=True):
            settings = runpy.run_path(str(LAB / "settings.py"))
            keys = settings["load_keys"]
            assert b"yanzi Keys" in edit(SWAP + b"q").stdout
            assert b"F6" in edit(b"q", "settings", 110).stdout
            assert not folder.exists() and not keys()["leader"]["key"]
            folder.mkdir(parents=True)
            old = {
                "language": "en",
                "hints": False,
                "background": False,
                "leader": ";",
                "terminal_browser": ["w3m", "-no-proxy"],
                "codex_speed": 3.5,
            }
            legacy.write_text(json.dumps(old))
            config.write_text("[unclosed")
            keymap.write_text('[preview]\nf = "not.an.action"\n')
            result = edit(b"q", "settings")
            assert b"ignoring settings.toml" in result.stderr
            assert b"ignoring keymap.toml" in result.stderr
            assert b"English" in result.stdout and b"3.5" in result.stdout
            assert (
                config.read_text() == "[unclosed"
                and "not.an.action" in keymap.read_text()
            )
            config.unlink()
            keymap.unlink()
            assert not keys()["leader"]["key"]
            assert b"Conflict" in edit(b"/view.fullscreen\r\rg\r\x1bq").stdout
            assert b"toggle or both" in edit(b"/mode.toggle\rdq").stdout
            assert not config.exists() and not keymap.exists()
            result = edit(b"/view.fullscreen\r\rf\rx/view.fullscreen\ra!\rs")
            assert b"x Swap" in result.stdout and b"o Overwrite" in result.stdout
            prefs = tomllib.loads(config.read_text())
            assert all(prefs[k] == v for k, v in old.items() if k != "leader")
            assert json.loads(legacy.read_text()) == old
            preview = keys()["preview"]
            assert preview["F"] == "link.hints"
            assert preview["!"] == preview["f"] == "view.fullscreen"
            assert not keys()["leader"]["key"]
            saved = keymap.read_bytes(), config.read_bytes()
            edit(b"/leader.key\r\rf\r\x1bq")
            assert saved == (keymap.read_bytes(), config.read_bytes())
            edit(b"/view.fullscreen\r\rF\ros")
            assert "link.hints" not in keys()["preview"].values()
            edit(b"Ry/mode.scheme\r\rys", "settings", 48)
            assert keys()["global"] == {"F2": "mode.insert", "F6": "mode.preview"}
            edit(b"/mode.preview\r\r\x1b[18~\rs")
            assert keys()["global"]["F7"] == "mode.preview"
            edit(b"/mode.preview\rr/preview.paged page.next\rd/side_width\r\r52\rs")
            assert keys()["global"]["F6"] == "mode.preview"
            assert "l" not in keys()["preview.paged"] and "l" in keys()["preview"]
            assert settings["load"]()["side_width"] == 52
            for expected in ("sage", "apricot", "classic", "mist"):
                edit(b"/theme\r\rs")
                assert settings["load"]()["theme"] == expected
            edit(b"/theme\r\rq")
            assert settings["load"]()["theme"] == "mist"
            result = edit(b"/diagnostics\r\r\x1b[32;2u\x1bq")
            assert b"Shift+Space" in result.stdout and b"1b 5b 33 32" in result.stdout
            # A failed write must leave both files intact and the editor open.
            config.unlink()
            config.mkdir()
            before = keymap.read_bytes()
            result = edit(b"Rysq")
            assert b"Not saved" in result.stdout and keymap.read_bytes() == before
            print(
                "PASS CLI: migration, fallback, conflicts, modes, scoped edits and rollback"
            )


def test_popup():
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
        root = Path(d)
        env, args = fixture(root)
        env2, args2 = fixture(Path(other))
        home = root / "home"
        config = home / "config.toml"
        config.write_text(config.read_text() + "\nmouse_scroll_speed=5.0\n")
        original = config.read_bytes()
        folder = home / ".config/yanzi"
        env2["XDG_CONFIG_HOME"] = str(folder.parent)
        src = next(home.rglob("*.jsonl"))
        src.write_text(
            src.read_text().replace(
                "- [ReportLabel]",
                r"\n".join(f"logrow{i}" for i in range(200)) + r"\n\n- [ReportLabel]",
            )
        )

        def key(data):
            os.write(t.fd, data)
            time.sleep(0.13)
            t.read()

        def option(name):
            return t.tm("display", "-p", "#{" + name + "}").strip()

        def effective(window):
            return json.loads((window.sock.parent / "effective.json").read_text())

        def action(name):
            t.buf = b""
            key(b"?")
            t.wait(
                lambda _: b"yanzi" in t.buf and ("1 常用".encode() in t.buf or b"1 Quick" in t.buf), 3
            )
            key(b"/" + name + b"\r")

        def popup(prefix=None):
            t.buf = b""
            if prefix:
                key(prefix + b"c")
            else:
                key(b"?")
                t.wait(lambda _: "1 常用".encode() in t.buf or b"1 Quick" in t.buf, 3)
                key(b"\r")
            t.wait(lambda _: b"yanzi Settings" in t.buf, 3)

        def wheel():
            def first():
                return int(re.search(r"logrow(\d+)", t.read())[1])

            before = first()
            key(b"\x1b[<64;20;9M")
            t.wait(lambda _: first() != before, 3)
            return before - first()

        terminal = parts["Terminal"]
        with terminal(Path(other), env2, args2) as untouched:
            untouched.wait(lambda s: "ReportLabel" in s)
            snapshot = effective(untouched)
            assert not snapshot["keys"]["leader"]["key"]
            folder.mkdir(parents=True, exist_ok=True)
            legacy = folder / "settings.json"
            legacy.write_text('{"leader":";"}')
            with terminal(root, env, args) as t:
                t.wait(lambda s: "ReportLabel" in s)
                def mode(pane, text, color, edge):
                    style = t.tm("display", "-p", "-t", pane, "#{E:@focus_style}")
                    assert color in style and "#[bold]" in style, style
                    assert edge in t.tm("display", "-p", "#{E:pane-active-border-style}")
                    line = t.tm("display", "-p", "#{E:status-format[0]}")
                    assert text in line, line

                mode("%0", "INSERT", "fg=colour221", "colour221")
                assert wheel() == 5
                assert not effective(t)["keys"]["leader"]["key"]
                key(b"draft;,")
                t.wait(lambda s: "draft;," in s)
                key(F6)
                t.wait(lambda _: option("@preview") == "1")
                mode("%0", "PREVIEW · OUTPUT", "bg=colour153", "colour81")
                key(b";")
                action(b"hints.toggle")
                t.wait(lambda _: option("status") == "off")
                popup()
                key(b"/language\r\r/view.fullscreen\r\r" + F6)
                t.wait(lambda s: not option("@preview") and "draft;," in s)
                assert list(folder.iterdir()) == [legacy]
                key(F6)
                t.wait(lambda _: option("@preview") == "1")
                popup()
                key(b"/language\r\r/codex_speed\r\r8\r" + SWAP + LEADER + b"s")
                t.wait(lambda _: "f Fullscreen" in option("@preview_keys"), 5)
                assert "F Link hints" in option("@preview_keys")
                assert "view.fullscreen" in t.tm("list-keys", "-T", "preview", "f")
                assert "hints.py" in t.tm("list-keys", "-T", "preview", "F")
                with patch.dict(
                    os.environ, dict(env, YANZI_SOCKET=str(t.sock)), clear=True
                ):
                    help_data = runpy.run_path(str(LAB / "control.py"))["help_rows"]()
                    rows = {e.action: e.keys for e in help_data["entries"] if not e.scope}
                assert rows["view.fullscreen"] == "f"
                assert rows["link.hints"] == "F"
                assert rows["settings.open"] == ";c"
                assert effective(t)["prefs"]["codex_speed"] == 8
                assert legacy.read_text() == '{"leader":";"}'
                assert effective(untouched) == snapshot
                print(
                    "PASS live swap, hints, help, popup return, draft and window isolation"
                )
                key(b";")
                t.wait(
                    lambda _: (
                        "yanzi-leader" in t.tm("display", "-p", "#{client_key_table}")
                    )
                )
                key(b"\x1b")
                t.wait(
                    lambda _: "preview" in t.tm("display", "-p", "#{client_key_table}")
                )
                assert option("status") == "off"
                key(b";b")
                t.wait(lambda _: option("status") == "on")
                key(b"t")
                t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == "%1")

                mode("%1", "PREVIEW · SIDE", "bg=colour153", "colour81")
                assert "fg=colour247" in t.tm("display", "-p", "-t", "%0", "#{E:@focus_style}")

                def side_style():
                    return t.tm("capture-pane", "-pe", "-t", "%1")

                t.wait(lambda _: "48;5;153" in side_style())
                popup(b";")
                key(b"/theme\r\rs")
                t.wait(
                    lambda _: (
                        "48;5;151" in side_style()
                        and "colour151" in option("@focus_style")
                    )
                )
                assert effective(t)["prefs"]["theme"] == "sage"
                key(b"1")
                t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == "%0")
                print("PASS live theme, browser highlight and focus bar")
                popup(b";")
                key(b"/leader.key\r\r,\rs")
                t.wait(lambda _: effective(t)["keys"]["leader"]["key"] == ",")
                key(b";")
                assert "yanzi-leader" not in t.tm("display", "-p", "#{client_key_table}")
                key(b",b")
                t.wait(lambda _: option("status") == "off")
                key(F6)
                t.wait(lambda _: not option("@preview"))
                key(b",c;b")
                t.wait(lambda s: "draft;,,c;b" in s)
                key(F6)
                t.wait(lambda _: option("@preview") == "1")
                popup(b",")
                key(b"/leader.key\r\rf\r")
                t.wait(lambda _: b"Conflict" in t.buf)
                key(b"\x1b")
                key(b"ds")
                t.wait(lambda _: not effective(t)["keys"]["leader"]["key"])
                assert effective(t)["keys"]["leader.bindings"]["c"] == "settings.open"
                assert effective(untouched) == snapshot
                print(
                    "PASS opt-in Leader, two suffixes, cancel, change, Insert and disable"
                )
        with terminal(root, env, args) as t:
            t.wait(lambda s: "ReportLabel" in s)
            assert "mouse_scroll_speed=8.0" in t.tm(
                "display", "-p", "#{pane_start_command}"
            )
            assert wheel() == 8
            assert config.read_bytes() == original
            print(
                "PASS persistent native scroll multiplier and untouched Codex profile"
            )


if __name__ == "__main__":
    test_editor()
    test_popup()
