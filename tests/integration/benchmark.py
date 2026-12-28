"""Local CLI timings. Uses synthetic messages, not the user's agent session."""

import os
import runpy
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

fixture = runpy.run_path(str(Path(__file__).with_name("continuity.py")))


def measure(label, operation):
    samples = []
    for _ in range(12):
        start = time.perf_counter()
        operation()
        samples.append((time.perf_counter() - start) * 1000)
    print(f"{label:20} {statistics.median(samples[2:]):7.1f} ms")


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env, sid = fixture["fixture"](root)
        env.update(TMUX_TMPDIR=d, TMPDIR=d)
        measure(
            "--version",
            lambda: subprocess.run(
                [sys.executable, "-IB", fixture["LAB"] / "yanzi", "--version"],
                env=env,
                cwd=root,
                check=True,
                stdout=subprocess.DEVNULL,
            ),
        )
        with fixture["Terminal"](root, env, ["--no-daemon", "resume", sid]) as t:
            t.wait(lambda screen: "ReportLabel" in screen)

            def key(data, preview):
                os.write(t.fd, data)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if t.tm("display", "-p", "#{@preview}").strip() == preview:
                        return
                    t.read()
                raise TimeoutError("mode switch")

            def round_trip():
                key(b"\x1b[17~", "1")
                key(b"i", "")

            measure("F6 + i round trip", round_trip)


if __name__ == "__main__":
    main()
