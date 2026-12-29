"""No keyring, network or real model. Test the exact wrapper contract and pane behavior."""

import json
import os
import runpy
import subprocess as sp
import tempfile
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
util = runpy.run_path(str(Path(__file__).with_name("continuity.py")))


def test(host, args, expected):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, _ = util["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        fake = root / "home/.local/bin" / host[2:]
        fake.parent.mkdir(parents=True)
        fake.write_text("""#!/usr/bin/python3 -I
import json, os,sys
from pathlib import Path
Path("invocation").write_text(json.dumps(sys.argv[1:]))
if not os.environ.get('TMUX'):
    print("PIPE_OK")
    sys.exit()
print("Claude test")
print(Path.cwd()/"report.md")
print("CLD_READY",flush=True)
input()
""")
        fake.chmod(0o700)
        env["PATH"] = str(fake.parent) + ":" + env["PATH"]
        result = sp.run(
            [LAB / "yanzi", host, "-p", "ping"],
            cwd=d,
            env=env,
            capture_output=True,
            check=True,
            text=True,
        )
        assert result.stdout.strip() == "PIPE_OK"
        assert json.loads((root / "invocation").read_text()) == ["-p", "ping"]
        with util["Terminal"](root, env, [host, *args]) as t:
            s = t.wait(lambda s: "CLD_READY" in s)
            assert json.loads((root / "invocation").read_text()) == expected
            assert not (
                root / "home/app-server-control/app-server-control.sock"
            ).exists()
            os.write(t.fd, b"\x1b[17~")
            t.wait(lambda s: t.tm("display", "-p", "#{pane_in_mode}").strip() == "1", 3)
            if args == ["new"]:
                t.tm("set-buffer", "--", "stale")
                t.tm("send-keys", "-X", "history-top")
                os.write(t.fd, b"V")
                t.wait(lambda _: t.tm("display", "-p", "#{selection_present}").strip() == "1")
                os.write(t.fd, b"e")
                t.wait(lambda _: "> Claude test" in t.tm("show-buffer"))
                assert t.tm("display", "-p", "#{pane_in_mode}#{selection_present}").strip() == "10"
                assert "请解释" in t.tm("show-buffer")
            os.write(t.fd, b"f")
            t.wait(lambda _: b"yanzi f" in t.buf, 3)
            t.buf = b""
            os.write(t.fd, b"\x1b")
            t.wait(lambda _: b"CLD_READY" in t.buf, 3)
            os.write(t.fd, b"i")
            s = t.wait(
                lambda s: t.tm("display", "-p", "#{pane_in_mode}").strip() == "0", 3
            )
            y = next(i for i, l in enumerate(s.splitlines(), 1) if "report.md" in l)
            os.write(t.fd, f"\x1b[<0;4;{y}M\x1b[<0;4;{y}m".encode())
            t.wait(lambda _: "PROBE_OK" in t.tm("capture-pane", "-p", "-t", "%1"), 3)
            os.write(t.fd, b"i")
            t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == "%0", 3)
        print("PASS", host, expected, "argv, pipes, reading, Side and exit")


if __name__ == "__main__":
    test("--claude", ["--model", "model fixture"], ["--model", "model fixture"])
    test("--claude", ["new"], [])
    test("--agy", [], ["agentview"])
    test("--agy", ["new"], [])
    test("--agy", ["--conversation", "an id"], ["--conversation", "an id"])
