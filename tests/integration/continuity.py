"""Run real CLI in an isolated test HOME with a local response fixture."""

import fcntl
import json
import os
import pty
import runpy
import select
import struct
import subprocess as sp
import tempfile
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / "yanzi_cli/workspace"
fixture = runpy.run_path(str(Path(__file__).with_name("check.py")))["fixture"]


class Terminal:
    def __init__(self, root, env, args):
        self.root = root
        self.env = env
        self.sock = None
        self.buf = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(root)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 37, 150, 0, 0))
            os.execve(LAB / "yanzi", ["yanzi", *args], env)

    def tm(self, *args):
        if not self.sock:
            self.sock = next(self.root.glob("yanzi-*/mux"), None)
        if not self.sock:
            return ""
        return sp.run(
            ["tmux", "-S", self.sock, *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        ).stdout

    def read(self):
        while select.select([self.fd], [], [], 0.01)[0]:
            try:
                b = os.read(self.fd, 65536)
            except OSError:
                break
            if not b:
                break
            self.buf = (self.buf + b)[-8192:]
        return self.tm("capture-pane", "-t", "%0", "-p")

    def wait(self, condition, timeout=9):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            screen = self.read()
            if condition(screen):
                return screen
            time.sleep(0.1)
        raise TimeoutError((screen[-380:], self.buf[-410:]))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        os.close(self.fd)
        os.waitpid(self.pid, 0)
        if self.sock:
            assert not self.sock.parent.exists()


def daemon(env, *args):
    return sp.run(
        ["/usr/bin/codex", "app-server", "daemon", *args],
        env=env,
        capture_output=True,
        text=True,
        cwd=env["HOME"],
        timeout=35,
        check=False,
    ).stdout


def responder(text="AFTER_CLOSE_OK"):
    received = threading.Event()
    allow = threading.Event()
    done = threading.Event()

    class Reply(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if not self.path.endswith("/responses") or b"PING_YANZI" not in body:
                self.send_error(404)
                return
            received.set()
            if not allow.wait(15):
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            item = {
                "type": "message",
                "id": "msg_01",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {"type": "output_text", "text": text, "annotations": []}
                ],
            }
            for event in [
                {
                    "type": "response.created",
                    "response": {"id": "resp_01", "status": "in_progress"},
                },
                {"type": "response.output_item.done", "output_index": 0, "item": item},
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_01",
                        "status": "completed",
                        "output": [item],
                    },
                },
            ]:
                self.wfile.write(
                    (
                        "event: "
                        + event["type"]
                        + "\ndata: "
                        + json.dumps(event)
                        + "\n\n"
                    ).encode()
                )
            self.wfile.flush()
            done.set()

    return Reply, received, allow, done


def main():
    Reply, received, allow, done = responder()
    with (
        tempfile.TemporaryDirectory() as d,
        HTTPServer(("127.0.0.1", 0), Reply) as http,
    ):
        root = Path(d)
        env, sid = fixture(root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        preview = runpy.run_path(str(Path(__file__).with_name("check_answer.py")))
        log = preview["desktop"](root, env)
        config = root / "home/config.toml"
        config.write_text(
            config.read_text().replace("127.0.0.1:1/", f"127.0.0.1:{http.server_port}/")
        )
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        try:
            for expected in (False, True):
                settings = root / "home/.config/yanzi/settings.toml"
                settings.parent.mkdir(parents=True, exist_ok=True)
                settings.write_text(f"background = {str(expected).lower()}\n")
                if not expected:
                    with Terminal(root, env, ["--codex"]) as t:
                        t.wait(lambda s: "Link test" in s)
                        assert "--no-daemon resume --all" in t.tm(
                            "list-panes", "-F", "#{pane_start_command}"
                        )
                    assert not (
                        root / "home/app-server-control/app-server-control.sock"
                    ).exists()
                    print("PASS interrupt setting and embedded picker", flush=True)
            with Terminal(root, env, ["--codex"]) as t:
                worker.start()
                t.wait(lambda s: "Resume a previous session" in s and "Link test" in s)
                t.tm("send-keys", "-t", "%0", "Enter")
                assert "Command Center" not in t.wait(lambda s: "ReportLabel" in s)
                t.tm("send-keys", "-t", "%0", "PING_YANZI")
                time.sleep(0.38)
                t.tm("send-keys", "-t", "%0", "Enter")
                t.wait(lambda _: received.is_set())
                assert not done.is_set()
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda _: t.tm("display", "-p", "#{E:@transcript}").strip()=="1")
                os.write(t.fd, b"t")
                t.wait(lambda _: "目录" in t.tm("capture-pane", "-p", "-t", "%1"))
                viewer = int(t.tm("display", "-p", "-t", "%1", "#{pane_pid}"))
                os.write(t.fd, b"q")
                t.wait(lambda _: t.tm("display", "-p", "#{pane_id}").strip() == "%0")
            for _ in range(30):
                if not Path(f"/proc/{viewer}").exists():
                    break
                time.sleep(0.05)
            assert not Path(f"/proc/{viewer}").exists()
            print("PASS hidden Side exits while server request continues", flush=True)
            allow.set()
            assert done.wait(6)
            history = next((root / "home/sessions").rglob(f"*{sid}.jsonl"))
            for _ in range(80):
                if "AFTER_CLOSE_OK" in history.read_text():
                    break
                time.sleep(0.1)
            assert "AFTER_CLOSE_OK" in history.read_text(), history.read_text()[-460:]
            http.shutdown()
            worker.join()
            with Terminal(root, env, ["--codex", "--yolo"]) as t:
                t.wait(lambda s: "Resume a previous session" in s and "Link test" in s)
                t.tm("send-keys", "-t", "%0", "Enter")
                t.wait(lambda s: "AFTER_CLOSE_OK" in s)
                os.write(t.fd, b"\x1b[17~")
                t.wait(lambda _: t.tm("display", "-p", "#{E:@transcript}").strip()=="1")
                path = preview["check_open"](t, log, sid)
                assert path.read_text().strip() == "AFTER_CLOSE_OK"
                path.unlink()
                path.parent.rmdir()
                print(
                    "PASS shared server, matching title and current final Markdown",
                    flush=True,
                )
                print(
                    "PASS completed offline, reconnected from --yolo picker", flush=True
                )
        finally:
            allow.set()
            if worker.is_alive():
                http.shutdown()
            status = json.loads(daemon(env, "version") or "{}")
            if status.get("status") == "running" and Path(
                status["managedCodexPath"]
            ).is_relative_to(root / "home"):
                assert json.loads(daemon(env, "stop"))["status"] == "stopped"


if __name__ == "__main__":
    main()
