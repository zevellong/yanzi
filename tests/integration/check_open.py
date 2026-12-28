"""Exercise o/O with private tmux, XDG opener and desktop portal. No real apps."""

import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"


def portal(log):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)

    class Recorder(dbus.service.Object):
        @dbus.service.method(
            "org.freedesktop.portal.OpenURI", in_signature="sha{sv}", out_signature="o"
        )
        def OpenFile(self, parent, handle, options):
            fd = handle.take()
            try:
                path = os.readlink(f"/proc/self/fd/{fd}")
                with log.open("a") as f:
                    print("choose" if options["ask"] else "unexpected", path, file=f)
            finally:
                os.close(fd)
            return "/fixture/request"

    name = dbus.service.BusName("org.freedesktop.portal.Desktop", dbus.SessionBus())
    service = Recorder(name, "/org/freedesktop/portal/desktop")
    print("ready", flush=True)
    GLib.MainLoop().run()
    service.remove_from_connection()


def exercise(root, log):
    parts = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
    env, sid = parts["fixture"](root)
    env.update(
        DBUS_SESSION_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"],
        DISPLAY=":987",
        PATH=f"{root}:/usr/bin:/bin",
        TMPDIR=str(root),
        TMUX_TMPDIR=str(root),
    )
    fake = root / "xdg-open"
    fake.write_text("""#!/bin/sh
printf 'default %s\\n' "$@" >> "$HOME/../log"
""")
    fake.chmod(0o700)
    doc = root / "中文 test ; 1.docx"
    doc.write_bytes(b"PK\x00")
    with parts["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:

        def key(data):
            os.write(t.fd, data)
            time.sleep(0.12)

        def records():
            return log.read_text().splitlines() if log.exists() else []

        def right():
            return t.tm("capture-pane", "-p", "-t", "%1")

        t.wait(lambda s: "ReportLabel" in s)
        key(b"Oo")
        t.wait(lambda s: "Oo" in s)
        key(b"\x1b[17~")
        t.wait(lambda s: "v mark" in s)
        expected = []
        for path in (
            root / "plot.png",
            root / "plot.pdf",
            root / "中文 说明.md",
            root / "page.html",
            doc,
        ):
            t.tm("set", "-w", "@side_uri", str(path))
            t.tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/open.py"')
            t.wait(lambda _, path=path: path.name in "".join(right().splitlines()[1:2]))
            assert records() == expected
            for char, mode in [(b"o", "default"), (b"O", "choose")]:
                key(char)
                expected.append(f"{mode} {path}")
                t.wait(lambda _: records() == expected, 3)
        key(b"/Oo")
        t.wait(lambda _: "/ Oo" in right())
        key(b"\x1b")
        time.sleep(0.25)
        assert records() == expected
        key(b"1")
        t.wait(lambda s: "v mark" in s and t.tm("display", "-p", "#{pane_id}").strip() == "%0")
        key(b"O")
        t.wait(lambda _: len(records()) > len(expected), 3)
        chosen = records()[-1]
        assert chosen.startswith("choose ")
        answer = Path(chosen.removeprefix("choose "))
        assert answer.parent == Path("/tmp") / f"yanzi-{os.getuid()}" / sid
        assert answer.suffix == ".md" and "ReportLabel" in answer.read_text()
        assert len(records()) == len(expected) + 1
        answer.unlink()
        answer.parent.rmdir()
    with parts["Terminal"](
        root, dict(env, SSH_TTY="/dev/pts/test"), ["--no-daemon", "resume", sid]
    ) as t:
        t.wait(lambda s: "ReportLabel" in s)
        key(b"\x1b[17~")
        t.wait(lambda s: "v mark" in s)
        t.tm("set", "-w", "@side_uri", str(doc))
        t.tm("run-shell", 'exec /usr/bin/python3 -I "$YANZI/open.py"')
        t.wait(lambda _: doc.name in right())
        key(b"oO")
        t.wait(lambda _: "当前终端不启动外部程序" in right())
        assert records() == [*expected, chosen]
    # Repeat through the PyGObject fallback without dbus-python.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            'import sys,runpy,pathlib;sys.modules["dbus"]=None;runpy.run_path(sys.argv[1])["desktop"](pathlib.Path(sys.argv[2]),ask=True)',
            LAB.parent / "preview/targets.py",
            doc,
        ],
        env=env,
        check=True,
        timeout=5,
    )
    assert records() == [*expected, chosen, f"choose {doc}"]
    print("PASS o/O, spaces, DOCX, Markdown export, dbus-python and GIO chooser")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        os.execvp(
            "dbus-run-session",
            ["dbus-run-session", "--", sys.executable, "-I", __file__, "--test"],
        )
    elif sys.argv[1] == "--portal":
        portal(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            log = root / "log"
            with subprocess.Popen(
                [sys.executable, "-I", __file__, "--portal", str(log)],
                stdout=subprocess.PIPE,
            ) as proc:
                try:
                    assert proc.stdout.readline() == b"ready\n"
                    exercise(root, log)
                finally:
                    proc.terminate()
