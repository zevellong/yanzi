"""Exercise the stdio tool through a real private tmux, without an API client."""

import json
import os
import runpy
import subprocess
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    env, sid = fixture["fixture"](root)
    env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp)
    (root / "chart.py").write_text("".join(f"# Station {i}\n" for i in range(1, 151)))
    with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
        t.wait(lambda s: "ReportLabel" in s)
        os.write(t.fd, b"KEEP_DRAFT_MCP")
        t.wait(lambda s: "KEEP_DRAFT_MCP" in s)

        def request(name, args=None, pane="%0", extra=None, flags=()):
            context = {
                **env,
                **({"YANZI_SOCKET": str(t.sock), "TMUX_PANE": pane} if pane else {}),
                **(extra or {}),
            }
            request = {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": name, "arguments": args or {}},
            }
            result = subprocess.run(
                [fixture["LAB"] / "yanzi", "mcp", *flags],
                env=context,
                cwd=root,
                input=json.dumps(request) + "\n",
                capture_output=True,
                text=True,
                timeout=12,
                check=True,
            )
            return json.loads(json.loads(result.stdout)["result"]["content"][0]["text"])

        def focus():
            return t.tm("display", "-p", "#{pane_id}:#{@preview}").strip()

        def right():
            return t.tm("capturep", "-pt", "%1")

        assert request("yanzi_context") == dict(visible=False, tabs=[])
        assert request("yanzi_windows")["windows"][0]["agent"] == "codex"
        for path in (
            "https://example.org",
            "/etc/passwd",
            "file://other/plot.png",
            "plot.png\n",
        ):
            assert request("yanzi_preview", dict(path=path))["unavailable"]
        for args, reason in [
            (dict(path="missing.txt"), "not_found"),
            (dict(path="../private"), "outside_project"),
            (dict(path="plot.png", line=1), "invalid_arguments"),
        ]:
            failure = request("yanzi_preview", args)
            assert failure["reason"] == reason and args["path"] not in json.dumps(
                failure
            ), failure
        assert t.tm("display", "-p", "#{window_panes}").strip() == "1"
        result = request("yanzi_preview", dict(path="chart.py", line=117))
        assert result.get("accepted"), (result, t.read()[-150:], right())
        t.wait(lambda _: "117 # Station 117" in right())
        assert focus() == "%0:" and "KEEP_DRAFT_MCP" in t.read()
        ctx = request("yanzi_context")
        assert ctx["lines"][0] <= 117 <= ctx["lines"][1] and ctx["path"].endswith(
            "chart.py"
        ), ctx
        assert request("yanzi_context", pane="%1")["reason"] == "no_active_window"
        assert request("yanzi_context", pane=None, flags=["--project-fallback"])[
            "unavailable"
        ]
        assert request("yanzi_context", pane=None, extra={"CODEX_THREAD_ID": sid})[
            "visible"
        ]
        os.write(t.fd, b"\033[17~")
        t.wait(lambda _: focus() == "%0:1")
        os.write(t.fd, b"\t")
        t.wait(lambda _: focus() == "%1:1")
        os.write(t.fd, b"Vj")
        time.sleep(0.3)
        assert request("yanzi_preview", dict(path="plot.png"))["reason"] == "busy"
        assert focus() == "%1:1"
        assert "selection" not in request("yanzi_context")
        selected = request("yanzi_context", dict(include_selection=True))
        assert "Station" in selected["selection"], selected
        os.write(t.fd, b"i")
        t.wait(lambda _: focus() == "%0:")
        assert (
            request("yanzi_context", dict(include_selection=True))["selection"]
            == selected["selection"]
        )
        result = request(
            "yanzi_preview",
            dict(path="plot.pdf", page=1),
            pane=None,
            flags=["--project-fallback"],
        )
        assert result.get("accepted"), result
        t.wait(lambda _: "1/1" in right())
        assert request("yanzi_context")["page"] == 1
        assert focus() == "%0:" and "KEEP_DRAFT_MCP" in t.read()
        print(
            "PASS passive Side, draft and focus, scoped reads, selection, page and thread routing"
        )

        # Notes use project-relative links even though there is no backing file.
        note = {"title": "Review", "content": "Old summary"}
        assert request("yanzi_note", note)["accepted"]
        t.wait(lambda _: "Old summary" in right())
        note["content"] = "[Design](chart.py#L42)\n\nUpdated summary"
        assert request("yanzi_note", note)["accepted"]
        t.wait(lambda _: "Updated summary" in right())
        ctx = request("yanzi_context")
        assert ctx["notes"] == ["Review"] and "path" not in ctx
        assert not any("Review" in p.name for p in root.rglob("*"))
        assert "Old summary" not in right() and focus() == "%0:"
        os.write(t.fd, b"\033[17~")
        t.wait(lambda _: focus().endswith(":1"))
        if focus() == "%0:1":
            os.write(t.fd, b"\t")
        t.wait(lambda _: focus() == "%1:1")
        assert request("yanzi_note", note)["reason"] == "busy"
        t.buf = b""
        os.write(t.fd, b"f")
        t.wait(lambda _: b"yanzi f" in t.buf and b"48;5;220" in t.buf)
        os.write(t.fd, b"a")
        t.wait(lambda _: "42 # Station 42" in right())
        os.write(t.fd, b"^")
        t.wait(lambda _: "Updated summary" in right())
        x = int(t.tm("display", "-pt", "%1", "#{pane_left}")) + 3
        y = next(i for i, row in enumerate(right().splitlines(), 1) if "Design" in row)
        os.write(t.fd, f"\033[<0;{x};{y}M\033[<0;{x};{y}m".encode())
        t.wait(lambda _: "42 # Station 42" in right())
        t.buf = b""
        os.write(t.fd, b"T")
        t.wait(lambda _: "标签与最近访问".encode() in t.buf)
        os.write(t.fd, b"note\r")
        t.wait(lambda _: "Updated summary" in right())
        os.write(t.fd, b"x")
        t.wait(lambda _: "Review" not in right())
        assert not request("yanzi_context").get("notes")
        os.write(t.fd, b"3")
        t.wait(lambda _: "1/1" in right())
        os.write(t.fd, b"i")
        t.wait(lambda s: focus() == "%0:" and "KEEP_DRAFT_MCP" in s)
        print("PASS temporary card update, f, ^, click, T, close, draft and focus")

        # Same working directory and a different host. Even a guessed fallback
        # must fail closed, and only the active pane can access its own Side.
        api = runpy.run_path(str(fixture["LAB"] / "hub.py"))
        spec = runpy.run_path(str(fixture["LAB"] / "launch.py"))["Launch"](
            "agy", ["sleep", "90"]
        )
        wid, pane = t.tm(
            "new-window",
            "-dP",
            "-F",
            "#{window_id} #{pane_id}",
            "-c",
            tmp,
            "--",
            *spec.command,
        ).split()
        mux = t.sock.parent
        try:
            api["register"](mux, spec, wid, pane)
            assert request(
                "yanzi_preview",
                {"path": "chart.py"},
                pane=None,
                flags=["--project-fallback"],
            )["unavailable"]
            first, second = api["windows"](mux)
            api["activate"](mux, second)
            assert request("yanzi_context")["unavailable"]
            assert request("yanzi_context", pane=pane)["tabs"] == []
            assert request("yanzi_preview", {"path": "chart.py", "line": 5}, pane=pane)[
                "accepted"
            ]
            assert request("yanzi_context", pane=pane)["tabs"] == [
                str(root / "chart.py")
            ]

            def send_note(index, content):
                return request(
                    "yanzi_note",
                    {
                        "title": f"Card {index}",
                        "format": "txt",
                        "content": content,
                    },
                    pane=pane,
                )

            assert send_note(0, ("文" * 21 + "\n") * 1024)["accepted"]
            assert send_note(0, "x" * 65537)["reason"] == "invalid_arguments"
            for number in range(1, 8):
                assert send_note(number, "sample")["accepted"]
            assert send_note(8, "extra")["reason"] == "note_limit"
            assert send_note(0, "replaced")["accepted"]
            assert len(request("yanzi_context", pane=pane)["notes"]) == 8
            api["activate"](mux, first)
            assert "notes" not in request("yanzi_context")
            assert request("yanzi_context", pane=pane)["unavailable"]
            t.wait(lambda _: "1/1" in right())
            assert request("yanzi_context")["page"] == 1
            print(
                "PASS Codex and stand-in agy use independent Side tabs in the same directory"
            )
        finally:
            t.tm("kill-window", "-t", wid)


def live_switch():
    """One stdio server, same pane, independent verified Codex threads."""
    reply, received, allow, done = fixture["responder"]()
    with (
        tempfile.TemporaryDirectory() as tmp,
        HTTPServer(("127.0.0.1", 0), reply) as http,
    ):
        root = Path(tmp)
        env, sid = fixture["fixture"](root)
        env.update(TMPDIR=tmp, TMUX_TMPDIR=tmp)
        cfg = root / "home/config.toml"
        cfg.write_text(
            cfg.read_text().replace("127.0.0.1:1/", f"127.0.0.1:{http.server_port}/")
        )
        for name in ("one.txt", "two.txt"):
            (root / name).write_text("local " + name)
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda s: "ReportLabel" in s)

            def title():
                return t.tm("display", "-pt", "%0", "#{pane_title}").strip()

            def submit(command):
                os.write(t.fd, command.encode())
                time.sleep(0.3)
                os.write(t.fd, b"\r")

            env.update(YANZI_SOCKET=str(t.sock), TMUX_PANE="%0")
            with subprocess.Popen(
                [fixture["LAB"] / "yanzi", "mcp"],
                cwd=root,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as server:

                def call(name, **arguments):
                    params = dict(name=name, arguments=arguments)
                    print(
                        json.dumps(
                            dict(
                                jsonrpc="2.0", id=9, method="tools/call", params=params
                            )
                        ),
                        file=server.stdin,
                        flush=True,
                    )
                    return json.loads(
                        json.loads(server.stdout.readline())["result"]["content"][0][
                            "text"
                        ]
                    )

                worker.start()
                try:
                    first = title()
                    assert call("yanzi_preview", path="one.txt")["accepted"]
                    assert call("yanzi_context")["tabs"] == [str(root / "one.txt")]
                    assert call("yanzi_note", title="private", content="draft")[
                        "accepted"
                    ]
                    submit("/new")
                    t.wait(lambda _: title() != first and "-" in title())
                    pending = call("yanzi_context", include_selection=True)
                    assert (
                        pending.get("reason") == "no_active_window"
                        or pending.get("tabs") == []
                    ), pending
                    submit("PING_YANZI")
                    assert received.wait(8)
                    ctx = call("yanzi_context", include_selection=True)
                    assert (
                        ctx.get("tabs") == []
                        and "selection" not in ctx
                        and "notes" not in ctx
                    ), ctx
                    assert call("yanzi_preview", path="two.txt")["accepted"]
                    assert call("yanzi_context")["tabs"] == [str(root / "two.txt")]
                    allow.set()
                    assert done.wait(5)
                    t.wait(lambda _: "PING_YANZI" in t.read())
                    submit("/resume " + sid)
                    t.wait(lambda _: title() == first)
                    assert call("yanzi_context")["tabs"] == [str(root / "one.txt")]
                    assert call("yanzi_context")["note"] == "private"
                    assert t.tm("display", "-p", "#{pane_id}").strip() == "%0"
                    print(
                        "PASS same MCP process follows /new and /resume without leaking tabs"
                    )
                finally:
                    server.stdin.close()
                    allow.set()
                    http.shutdown()
                    worker.join(2)


live_switch()
